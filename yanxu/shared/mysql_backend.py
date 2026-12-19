"""Single-database MySQL storage backend for TeamAgent (replaces SQLite).

All team, project, account, site-stats and relay outbox logical stores live inside
one fixed MySQL database (default: ``teamagent``, user: ``TeamAgent``) using
isolated table prefixes ``<ns>__<table>``.
"""
from datetime import date
from decimal import Decimal
import hashlib
import os
from pathlib import Path
import re
import sqlite3
import threading
import time

DEFAULT_DATABASE = 'teamagent'
DEFAULT_USER = 'TeamAgent'
DEFAULT_HOST = '127.0.0.1'
DEFAULT_PORT = 3306
DEFAULT_SOCKET = '/tmp/mysql.sock'

DatabaseError = sqlite3.Error
IntegrityError = sqlite3.IntegrityError
OperationalError = sqlite3.OperationalError

_schema_lock = threading.RLock()
_installed_scripts = set()
_defaults_table_ready = False
_pool = threading.local()

SHARED_TABLES = {'members', 'usage', 'presence', 'agent_nodes', 'runner_nodes', 'runner_node_keys', 'runner_heartbeats', 'runner_directives', 'member_calendars', 'calendar_imports', 'mcp_tokens'}


def sqlite_mode():
    """研序本地验收模式：YANXU_SQLITE=1 时使用零配置 SQLite 文件库；生产仍走 MySQL。"""
    return (os.environ.get('YANXU_SQLITE') or os.environ.get('TEAMAGENT_SQLITE') or '').strip().lower() in ('1', 'true', 'yes', 'on')


def enabled():
    """生产存储为 MySQL；本地验收可用 YANXU_SQLITE=1 走 SQLite。"""
    if sqlite_mode():
        return False
    return True


def database_name():
    name = (os.environ.get('TEAMAGENT_MYSQL_DATABASE') or DEFAULT_DATABASE).strip()
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}', name):
        raise ValueError(f'Invalid TeamAgent MySQL database name: {name}')
    return name


def _conn_params():
    user = os.environ.get('TEAMAGENT_MYSQL_USER') or DEFAULT_USER
    password = os.environ.get('TEAMAGENT_MYSQL_PASSWORD')
    if password is None:
        password = os.environ.get('TEAMAGENT_MYSQL_DEFAULT_PASSWORD', '')
    host = os.environ.get('TEAMAGENT_MYSQL_HOST', '').strip()
    port = int(os.environ.get('TEAMAGENT_MYSQL_PORT') or DEFAULT_PORT)
    sock = os.environ.get('TEAMAGENT_MYSQL_SOCKET', DEFAULT_SOCKET).strip()
    if host:
        endpoint = {'host': host, 'port': port}
    elif os.name != 'nt' and sock and os.path.exists(sock):
        endpoint = {'unix_socket': sock}
    else:
        endpoint = {'host': DEFAULT_HOST, 'port': port}
    return endpoint, user, password


def quote(identifier):
    if not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', identifier):
        raise ValueError(f'Invalid SQL identifier: {identifier}')
    return '`' + identifier + '`'


def schema_name(path, root):
    """Return a deterministic short namespace prefix (<=17 chars) for a logical store path."""
    prefix = os.environ.get('TEAMAGENT_MYSQL_NS_PREFIX', 's')
    if not re.fullmatch(r'[a-z][a-z0-9_]{0,12}', prefix):
        raise ValueError('Invalid TeamAgent MySQL namespace prefix')
    root_res = Path(root).resolve()
    rel = Path(path).resolve().relative_to(root_res).as_posix()
    key = f'{root_res.as_posix()}::{rel}' if os.environ.get('TEAMAGENT_MYSQL_ISOLATE_ROOT') == '1' else rel
    return prefix + hashlib.sha256(key.encode()).hexdigest()[:16]


def physical_table(ns, table):
    if '__' in table or table.startswith('_teamagent_'):
        return table
    return f'{ns}__{table}'


def raw_connect(database=None):
    import pymysql
    from pymysql.constants import CLIENT
    endpoint, user, password = _conn_params()
    db = database if database is not None else database_name()
    return pymysql.connect(
        **endpoint,
        user=user,
        password=password,
        database=db,
        charset='utf8mb4',
        binary_prefix=True,
        autocommit=True,
        connect_timeout=5,
        read_timeout=35,
        write_timeout=35,
        client_flag=CLIENT.FOUND_ROWS,
        init_command="SET SESSION sql_mode='STRICT_ALL_TABLES,NO_AUTO_VALUE_ON_ZERO', time_zone='+00:00'",
    )


def _acquire_raw():
    """Borrow the thread-local pooled MySQL connection if idle, else open a fresh one."""
    db = database_name()
    slot = getattr(_pool, 'slot', None)
    now = time.monotonic()
    if slot and not slot['busy'] and slot['db'] == db:
        conn = slot['conn']
        try:
            if now - slot['used'] > 30:
                conn.ping(reconnect=True)
            slot['busy'] = True
            slot['used'] = now
            return conn, True
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            _pool.slot = None
    try:
        conn = raw_connect(db)
    except Exception as exc:
        raise OperationalError(str(exc)) from exc
    if getattr(_pool, 'slot', None) is None:
        _pool.slot = {'conn': conn, 'db': db, 'busy': True, 'used': now}
        return conn, True
    return conn, False


def _release_raw(conn, pooled, clean=True):
    if pooled:
        slot = getattr(_pool, 'slot', None)
        if slot and slot['conn'] is conn:
            if clean:
                slot['busy'] = False
                slot['used'] = time.monotonic()
                return
            _pool.slot = None
    try:
        conn.close()
    except Exception:
        pass


_EXISTS_CACHE = {}
_EXISTS_LOCK = threading.Lock()
_EXISTS_TTL = 15.0


def exists(path, root):
    if sqlite_mode():
        return os.path.isfile(path)
    ns = schema_name(path, root)
    db = database_name()
    key = (db, ns)
    now = time.time()
    with _EXISTS_LOCK:
        cached = _EXISTS_CACHE.get(key)
        if cached and now - cached[1] < _EXISTS_TTL and cached[0]:
            return True
    try:
        conn, pooled = _acquire_raw()
        clean = True
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    'SELECT 1 FROM information_schema.tables WHERE table_schema=%s AND table_name LIKE %s LIMIT 1',
                    (db, ns + '__%'),
                )
                found = cursor.fetchone() is not None
        except Exception:
            clean = False
            raise
        finally:
            _release_raw(conn, pooled, clean=clean)
        if found:
            with _EXISTS_LOCK:
                _EXISTS_CACHE[key] = (True, now)
        return found
    except Exception as exc:
        raise OperationalError(str(exc)) from exc


def drop_archives(names):
    """Drop all tables belonging to archived namespace prefixes inside the fixed database."""
    with _EXISTS_LOCK:
        _EXISTS_CACHE.clear()
    prefix = os.environ.get('TEAMAGENT_MYSQL_NS_PREFIX', 's')
    db = database_name()
    pat = re.compile(r'^(?:' + re.escape(prefix) + r'[a-f0-9]{16}|teamagent_[a-f0-9]{40})$')
    with raw_connect(db) as conn, conn.cursor() as cursor:
        for name in names:
            if not pat.fullmatch(name):
                raise ValueError(f'Invalid archived namespace: {name}')
            cursor.execute(
                'SELECT table_name FROM information_schema.tables WHERE table_schema=%s AND table_name LIKE %s',
                (db, name + '__%'),
            )
            for (tbl,) in cursor.fetchall():
                cursor.execute('DROP TABLE IF EXISTS ' + quote(tbl))
            cursor.execute(
                'SELECT 1 FROM information_schema.tables WHERE table_schema=%s AND table_name=%s',
                (db, '_teamagent_defaults'),
            )
            if cursor.fetchone():
                cursor.execute('DELETE FROM _teamagent_defaults WHERE ns=%s', (name,))


# Keep literals intact while translating the repository SQL forms.
TOKENS = re.compile(
    r"""'(?:''|[^'])*'|"(?:""|[^"])*"|`[A-Za-z_][A-Za-z_0-9]*`|[A-Za-z_]\w*\.[A-Za-z_]\w*|[A-Za-z_]\w*|\?|\(""",
    re.X,
)
QUOTED_WORDS = {'key', 'read', 'usage', 'schema', 'rank', 'groups', 'check', 'condition', 'open'}
CREATE = re.compile(r'CREATE TABLE(?: IF NOT EXISTS)?\s+(\w+)\s*\((.*)\)\s*$', re.I | re.S)
INDEX = re.compile(r'CREATE\s+(UNIQUE\s+)?INDEX(?: IF NOT EXISTS)?\s+(\w+)\s+ON\s+(\w+)\s*\(([^)]+)\)(?:\s+WHERE\s+.*)?$', re.I | re.S)
ALTER = re.compile(r'ALTER TABLE\s+(\w+)\s+ADD COLUMN\s+(.*)', re.I | re.S)
INSERT = re.compile(r'^(?:INSERT(?: OR (?:IGNORE|REPLACE))?|REPLACE)\s+INTO\s+(\w+)(?:\s*\(([^)]*)\))?\s*VALUES\s*\(', re.I)
DML = re.compile(r'^(?:INSERT(?: OR (?:IGNORE|REPLACE))? INTO|REPLACE INTO|UPDATE|DELETE FROM)\s+(\w+)', re.I)
UPSERT = re.compile(r'\s+ON CONFLICT\([^)]*\)\s+DO UPDATE SET\s+', re.I)
DEFAULT = re.compile(r"\s+DEFAULT\s+('(?:''|[^'])*'|NULL|[+-]?[\d.]+)", re.I)
EXTRA_INDEXED = {('usage', 'request_id')}
_TABLE_LEADERS = {'FROM', 'JOIN', 'INTO', 'UPDATE'}
_SQL_SKIP_AFTER_LEADER = {'SET', 'SELECT', 'VALUES', 'WHERE', 'DUAL', 'INFORMATION_SCHEMA'}


def _parts(definition):
    depth = 0
    start = 0
    for match in re.finditer(r"""'(?:''|[^'])*'|[(),]""", definition):
        token = match[0]
        if token == '(':
            depth += 1
        elif token == ')':
            depth -= 1
        elif token == ',' and not depth:
            yield definition[start:match.start()].strip()
            start = match.end()
    yield definition[start:].strip()


def _qualify_and_translate(sql, params, ns, shared_ns=None):
    """Rewrite logical table names to ``<ns>__<table>`` (or ``<shared_ns>__<table>``)
    and translate SQLite placeholders/reserved identifiers to MySQL syntax."""
    previous = ''
    prev2 = ''

    def target_table(name):
        if '__' in name or name.startswith('_teamagent_'):
            return quote(name)
        if shared_ns and name.lower() in SHARED_TABLES:
            return quote(f'{shared_ns}__{name}')
        return quote(f'{ns}__{name}')

    def token(match):
        nonlocal previous, prev2
        word = match[0]
        before, before2 = previous, prev2
        upper = word.upper()
        prev2, previous = previous, upper

        if word[0] in ("'", '"', '`') or word == '(':
            return word
        if word == '?' and params:
            return '%s'
        if '.' in word:
            left, _, right = word.partition('.')
            if left.lower() == 'team_identity':
                target_ns = shared_ns or ns
                return quote(f'{target_ns}__{right}')
            return word
        if before in _TABLE_LEADERS and upper not in _SQL_SKIP_AFTER_LEADER:
            # Exclude "DO UPDATE SET" and "ON DUPLICATE KEY UPDATE col=..."
            if not (before == 'UPDATE' and before2 in ('DO', 'KEY')):
                return target_table(word)
        if word.lower() in QUOTED_WORDS and not (word.lower() == 'key' and before in ('PRIMARY', 'UNIQUE', 'FOREIGN', 'DUPLICATE', 'ADD')):
            return quote(word)
        return word

    src = sql.replace('%', '%%') if params else sql
    return TOKENS.sub(token, src)


def _translate_plain(sql, params=()):
    """Translate reserved words / placeholders without table prefixing (for DDL fragments)."""
    previous = ''

    def token(match):
        nonlocal previous
        word = match[0]
        before, previous = previous, word.upper()
        if word[0] in ("'", '"', '`') or word == '(':
            return word
        if word == '?' and params:
            return '%s'
        if word.lower() in QUOTED_WORDS and not (word.lower() == 'key' and before in ('PRIMARY', 'UNIQUE', 'FOREIGN', 'DUPLICATE', 'ADD')):
            return quote(word)
        return word

    return TOKENS.sub(token, sql.replace('%', '%%') if params else sql)


def _definition(table, definition, indexed):
    col, kind, rest = re.fullmatch(r'(\w+)\s+(INTEGER|REAL|TEXT|BLOB)(.*)', definition, re.I | re.S).groups()
    default = None
    match = DEFAULT.search(rest)
    kind = kind.upper()
    if kind == 'TEXT':
        if col in indexed or re.search(r'\b(UNIQUE|PRIMARY KEY)\b', rest, re.I) or (table, col) in EXTRA_INDEXED:
            kind = 'VARCHAR(255)'
        else:
            kind = 'LONGTEXT'
            if match:
                literal = match[1]
                if literal.startswith("'"):
                    default = literal
                rest = rest[:match.start()] + rest[match.end():]
    elif kind == 'INTEGER':
        kind = 'BIGINT'
        if re.search(r'\bPRIMARY KEY\b', rest, re.I):
            rest = re.sub(r'\s+AUTOINCREMENT', '', rest, flags=re.I) + ' AUTO_INCREMENT'
    elif kind == 'REAL':
        kind = 'DOUBLE'
    elif kind == 'BLOB':
        kind = 'LONGBLOB'
    return f'{col} {kind}{rest}', col, default


def translate_table(sql, extra_indexed=(), ns=None):
    table, definitions = CREATE.fullmatch(sql.strip()).groups()
    fields = list(_parts(definitions))
    indexed = set(extra_indexed)
    for field in fields:
        if re.match(r'(PRIMARY KEY|UNIQUE)\s*\(', field, re.I):
            indexed.update(x.strip() for x in field.partition('(')[2].rstrip(')').split(','))
    translated, defaults = [], {}
    for field in fields:
        if re.match(r'(PRIMARY KEY|UNIQUE)\s*\(', field, re.I):
            translated.append(field)
        else:
            spec, col, default = _definition(table, field, indexed)
            translated.append(spec)
            if default is not None:
                defaults[col] = default
    if table == 'pending':
        translated.append('queue_seq BIGINT NOT NULL AUTO_INCREMENT UNIQUE')
    phys = physical_table(ns, table) if ns else table
    ddl = 'CREATE TABLE IF NOT EXISTS ' + quote(phys) + ' (' + ', '.join(translated) + ') ENGINE=InnoDB ROW_FORMAT=DYNAMIC'
    return table, _translate_plain(ddl), defaults


class Row:
    """Support the positional and named lookups used by the repository."""
    def __init__(self, names, values):
        self.names = names
        self.values = tuple(
            int(v) if isinstance(v, Decimal) and v == int(v)
            else float(v) if isinstance(v, Decimal)
            else v.isoformat() if isinstance(v, date) else v
            for v in values
        )
        self.index = {name: i for i, name in reversed(list(enumerate(names)))}

    def keys(self):
        return self.names

    def __getitem__(self, item):
        return self.values[self.index[item] if isinstance(item, str) else item]

    def __iter__(self):
        return iter(self.values)


class Result:
    def __init__(self, rows=(), rowcount=-1, lastrowid=None):
        self.rows = iter(rows)
        self.rowcount, self.lastrowid = rowcount, lastrowid

    def __iter__(self):
        return self.rows

    def fetchone(self):
        return next(self.rows, None)

    def fetchall(self):
        return list(self.rows)


class SQLiteConnection:
    """Local acceptance backend: SQLite file with the same interface as the MySQL Connection."""

    def __init__(self, path, root):
        self.path = str(path)
        parent = os.path.dirname(self.path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self.raw = sqlite3.connect(self.path, timeout=30, isolation_level=None, check_same_thread=False)
        self.raw.execute('PRAGMA journal_mode=WAL')
        self.raw.execute('PRAGMA busy_timeout=30000')
        self.raw.execute('PRAGMA synchronous=NORMAL')
        self.name = self.path
        self.shared = None
        self.locks = []
        self.in_transaction = False
        self.defaults = {}
        self.table_info = {}

    @staticmethod
    def _sql(sql):
        sql = sql.strip()
        sql = re.sub(r'\s+FOR\s+UPDATE\b', '', sql, flags=re.I)
        sql = re.sub(r'^INSERT\s+IGNORE\b', 'INSERT OR IGNORE', sql, flags=re.I)
        return sql

    def _raw(self, sql, args=None, many=False):
        cur = self.raw.cursor()
        try:
            stmt = self._sql(sql)
            if stmt.upper() in ('COMMIT', 'ROLLBACK') and not self.raw.in_transaction:
                return Result()
            if many:
                cur.executemany(stmt, args or [])
            else:
                cur.execute(stmt, tuple(args or ()))
            names = tuple(d[0] for d in (cur.description or ()))
            rows = [Row(names, tuple(r)) for r in cur.fetchall()] if names else []
            return Result(rows, cur.rowcount, cur.lastrowid)
        except sqlite3.IntegrityError as exc:
            raise IntegrityError(str(exc)) from exc
        except sqlite3.Error as exc:
            raise OperationalError(str(exc)) from exc
        finally:
            cur.close()

    def execute(self, sql, params=()):
        return self._raw(sql, params)

    def executemany(self, sql, params):
        return self._raw(sql, params, many=True)

    def executescript(self, script):
        self.raw.executescript(script)

    def begin(self):
        if self.in_transaction:
            raise OperationalError('transaction is already active')
        self.raw.execute('BEGIN IMMEDIATE')
        self.in_transaction = True

    def commit(self):
        try:
            if self.raw.in_transaction:
                self.raw.execute('COMMIT')
        finally:
            self.in_transaction = False

    def rollback(self):
        try:
            if self.raw.in_transaction:
                self.raw.execute('ROLLBACK')
        finally:
            self.in_transaction = False

    def close(self):
        self.raw.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def ensure_defaults_table(self):
        return None

    def save_defaults(self, table, defaults):
        return None

    def create_table(self, sql, indexed=()):
        self._raw(sql)

    def create_index(self, sql):
        try:
            self._raw(sql)
        except OperationalError as exc:
            if 'already exists' not in str(exc).lower():
                raise


class Connection:
    def __new__(cls, path, root):
        if sqlite_mode():
            return SQLiteConnection(path, root)
        return super().__new__(cls)

    def __init__(self, path, root):
        import pymysql
        self.driver = pymysql
        self.database = database_name()
        self.name = schema_name(path, root)
        self.shared = None
        self.locks = []
        self.in_transaction = False
        self.defaults = {}
        self.table_info = {}
        self.raw, self._pooled = _acquire_raw()

    def _raw(self, sql, args=None, many=False):
        try:
            with self.raw.cursor() as cursor:
                (cursor.executemany if many else cursor.execute)(sql, args)
                names = tuple(field[0] for field in cursor.description or ())
                rows = [Row(names, row) for row in cursor.fetchall()] if names else []
                return Result(rows, cursor.rowcount, cursor.lastrowid)
        except self.driver.err.IntegrityError as exc:
            raise IntegrityError(str(exc)) from exc
        except self.driver.MySQLError as exc:
            raise OperationalError(str(exc)) from exc

    def _lock(self, ns):
        lock_name = f'{self.database}:{ns}'
        if self._raw('SELECT GET_LOCK(%s,30)', (lock_name,)).fetchone()[0] != 1:
            raise OperationalError('MySQL transaction lock timed out')
        self.locks.append(lock_name)

    def _unlock(self):
        while self.locks:
            self._raw('SELECT RELEASE_LOCK(%s)', (self.locks.pop(),))

    def begin(self):
        if self.in_transaction:
            raise OperationalError('transaction is already active')
        try:
            for ns in sorted({self.name, self.shared} - {None}):
                self._lock(ns)
            self._raw('START TRANSACTION')
        except BaseException:
            self._unlock()
            raise
        self.in_transaction = True

    def _finish(self, sql):
        try:
            self._raw(sql)
        finally:
            if self.in_transaction:
                self.in_transaction = False
                self._unlock()

    def commit(self):
        self._finish('COMMIT')

    def rollback(self):
        self._finish('ROLLBACK')

    def close(self):
        clean = not self.in_transaction and not self.locks
        _release_raw(self.raw, getattr(self, '_pooled', False), clean=clean)

    def ensure_defaults_table(self):
        global _defaults_table_ready
        if _defaults_table_ready:
            return
        self._raw(
            '''CREATE TABLE IF NOT EXISTS _teamagent_defaults (
                ns VARCHAR(32) NOT NULL,
                table_name VARCHAR(64) NOT NULL,
                column_name VARCHAR(64) NOT NULL,
                literal VARCHAR(255) NOT NULL,
                PRIMARY KEY(ns, table_name, column_name)
            ) ENGINE=InnoDB'''
        )
        _defaults_table_ready = True

    def save_defaults(self, table, defaults):
        if defaults:
            self.ensure_defaults_table()
            self._raw(
                'REPLACE INTO _teamagent_defaults(ns,table_name,column_name,literal) VALUES(%s,%s,%s,%s)',
                [(self.name, table, col, value) for col, value in defaults.items()],
                many=True,
            )
            self.defaults.pop((self.name, table), None)

    def create_table(self, sql, indexed=()):
        table, ddl, defaults = translate_table(sql, indexed, ns=self.name)
        self._raw(ddl)
        self.save_defaults(table, defaults)

    def create_index(self, sql):
        unique, name, table, cols = INDEX.fullmatch(sql.strip()).groups()
        phys = physical_table(self.name, table)
        if not self._raw('SHOW INDEX FROM ' + quote(phys) + ' WHERE Key_name=%s', (name,)).fetchone():
            self._raw(f'CREATE {"UNIQUE " if unique else ""}INDEX {quote(name)} ON {quote(phys)} ({_translate_plain(cols)})')

    def executescript(self, script):
        fingerprint = (self.database, self.name, script)
        with _schema_lock:
            if fingerprint in _installed_scripts:
                return
            self._install_script(script)
            _installed_scripts.add(fingerprint)

    def _install_script(self, script):
        script = re.sub(r'(?m)^\s*--.*$', '', script)   # 整行 SQL 注释不参与翻译（注释里可能有分号）
        statements = [part.strip() for part in script.split(';') if part.strip()]
        prefix = self.name + '__'
        tables = {
            r[0][len(prefix):]
            for r in self._raw(
                'SELECT TABLE_NAME FROM information_schema.tables WHERE TABLE_SCHEMA=%s AND TABLE_NAME LIKE %s',
                (self.database, prefix + '%'),
            )
        }
        existing_indexes = {
            (r[0][len(prefix):], r[1])
            for r in self._raw(
                'SELECT DISTINCT TABLE_NAME, INDEX_NAME FROM information_schema.statistics '
                'WHERE TABLE_SCHEMA=%s AND TABLE_NAME LIKE %s',
                (self.database, prefix + '%'),
            )
        }
        indexes = {}
        for statement in statements:
            if match := INDEX.fullmatch(statement):
                indexes.setdefault(match[3], set()).update(x.strip() for x in match[4].split(','))
        for statement in statements:
            if match := CREATE.fullmatch(statement):
                if match[1] not in tables:
                    self.create_table(statement, indexes.get(match[1], ()))
                    tables.add(match[1])
            elif match := INDEX.fullmatch(statement):
                if (match[3], match[2]) not in existing_indexes:
                    self.create_index(statement)
                    existing_indexes.add((match[3], match[2]))
            else:
                self.execute(statement)

    def _insert_defaults(self, sql):
        match = INSERT.match(sql)
        if not match or match[2] is None:
            return sql
        table = match[1]
        ns = self.shared if self.shared and table in SHARED_TABLES else self.name
        key = (ns, table)
        if key not in self.defaults:
            try:
                rows = self._raw(
                    'SELECT column_name,literal FROM _teamagent_defaults WHERE ns=%s AND table_name=%s',
                    (ns, table),
                ).fetchall()
            except OperationalError as exc:
                if '1146' not in str(exc):
                    raise
                rows = []
            self.defaults[key] = {
                row[0]: row[1] for row in rows
                if re.fullmatch(r"'(?:''|[^'])*'", row[1])
            }
        columns = {col.strip() for col in match[2].split(',')}
        missing = {col: value for col, value in self.defaults[key].items() if col not in columns}
        if not missing:
            return sql
        a, b = match.span(2)
        return sql[:a] + ','.join(missing) + ',' + sql[a:match.end()] + ','.join(missing.values()) + ',' + sql[match.end():]

    def _query(self, sql, params):
        sql = self._insert_defaults(sql.strip())
        sql = re.sub(r'^INSERT OR IGNORE', 'INSERT IGNORE', sql, flags=re.I)
        sql = re.sub(r'^INSERT OR REPLACE', 'REPLACE', sql, flags=re.I)
        if UPSERT.search(sql):
            sql = UPSERT.sub(' ON DUPLICATE KEY UPDATE ', sql)
            sql = re.sub(r'\bexcluded\.(\w+)', r'VALUES(\1)', sql, flags=re.I)
        sql = sql.replace(' IS ?', ' <=> ?')
        sql = re.sub(r'\b(MAX)\((auto_draft|COALESCE\(review_required,0\)),\?\)', r'GREATEST(\2,?)', sql)
        sql = sql.replace("date(ts, 'unixepoch', '+8 hours')", "DATE(DATE_ADD(FROM_UNIXTIME(ts), INTERVAL 8 HOUR))")
        sql = sql.replace('ORDER BY rowid ASC', 'ORDER BY queue_seq ASC')
        return _qualify_and_translate(sql, params, self.name, self.shared)

    def execute(self, sql, params=()):
        sql = sql.strip()
        upper = sql.upper()
        if upper in ('BEGIN', 'BEGIN IMMEDIATE', 'COMMIT', 'ROLLBACK'):
            {'BEGIN': self.begin, 'BEGIN IMMEDIATE': self.begin, 'COMMIT': self.commit, 'ROLLBACK': self.rollback}[upper]()
            return Result()
        if match := re.fullmatch(r'PRAGMA table_info\((\w+)\)', sql, re.I):
            table = match[1]
            phys = physical_table(self.name, table)
            if table not in self.table_info:
                self.table_info[table] = self._raw(
                    'SELECT ORDINAL_POSITION, COLUMN_NAME, COLUMN_TYPE FROM information_schema.columns '
                    'WHERE table_schema=%s AND table_name=%s ORDER BY ORDINAL_POSITION',
                    (self.database, phys),
                ).fetchall()
            return Result(self.table_info[table])
        if upper.startswith('PRAGMA '):
            return Result()
        if CREATE.fullmatch(sql):
            self.create_table(sql)
            return Result()
        if INDEX.fullmatch(sql):
            self.create_index(sql)
            return Result()
        if match := ALTER.fullmatch(sql):
            table, field = match.groups()
            phys = physical_table(self.name, table)
            spec, col, default = _definition(table, field, ())
            if default is not None and ' NOT NULL' in spec.upper():
                self._raw(_translate_plain(f'ALTER TABLE {quote(phys)} ADD COLUMN ' + re.sub(r' NOT NULL', '', spec, flags=re.I)))
            else:
                self._raw(_translate_plain(f'ALTER TABLE {quote(phys)} ADD COLUMN ' + spec))
            if default is not None:
                self._raw(_translate_plain(f'UPDATE {quote(phys)} SET {quote(col)}={default} WHERE {quote(col)} IS NULL'))
                if ' NOT NULL' in spec.upper():
                    self._raw(_translate_plain(f'ALTER TABLE {quote(phys)} MODIFY COLUMN ' + spec))
                self.save_defaults(table, {col: default})
            self.table_info.pop(table, None)
            return Result()
        return self._statement(sql, params)

    def executemany(self, sql, params):
        return self._statement(sql, params, many=True)

    def _statement(self, sql, params, many=False):
        dml = DML.match(sql)
        if dml and not self.in_transaction:
            ns = self.shared if self.shared and dml[1].lower() in SHARED_TABLES else self.name
            self._lock(ns)
        try:
            return self._raw(self._query(sql, params), params or None, many=many)
        finally:
            if not self.in_transaction:
                self._unlock()
