"""Copy TeamAgent SQLite stores to fresh, independent MySQL schemas."""
import argparse
import hashlib
import json
from pathlib import Path
import pickle
import sqlite3
import sys
from pymysql.cursors import SSCursor

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from shared import mysql_backend as mysql


def checksum(rows):
    total, count = 0, 0
    for row in rows:
        digest = hashlib.sha256(pickle.dumps(tuple(row), protocol=4)).digest()
        total = (total + int.from_bytes(digest, 'big')) % (1 << 256)
        count += 1
    return count, format(total, '064x')


def copy_store(source, target_root, refresh=False):
    target_exists = mysql.exists(source, target_root)
    if target_exists and not refresh:
        raise ValueError(f'Target schema already exists for {source.relative_to(target_root)}')
    sqlite = sqlite3.connect(source.as_uri()+'?mode=ro', uri=True)
    conn = mysql.Connection(source, target_root)
    row_counts = {}
    try:
        if sqlite.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
            raise ValueError(f'SQLite integrity check failed for {source.name}')
        tables = sqlite.execute("SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
        indexes = sqlite.execute("SELECT tbl_name,sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL").fetchall()
        definitions = {table: [row[1] for row in sqlite.execute(f'PRAGMA table_info({mysql.quote(table)})')]
                       for table, _ in tables}
        if target_exists:
            current = {}
            for name, col in conn._raw("SELECT TABLE_NAME,COLUMN_NAME FROM information_schema.columns WHERE TABLE_SCHEMA=%s "
                                       "AND TABLE_NAME!='_teamagent_defaults' ORDER BY ORDINAL_POSITION", (conn.name,)):
                if name != 'pending' or col != 'queue_seq':
                    current.setdefault(name, []).append(col)
            if current != definitions:
                name = conn.name
                conn.close()
                mysql.drop_archives([name])
                conn = mysql.Connection(source, target_root)
                target_exists = False
        for table, ddl in tables:
            if target_exists:
                continue
            indexed = set()
            for table_name, index in indexes:
                if table_name == table:
                    match = mysql.INDEX.fullmatch(index)
                    if match is None:
                        raise ValueError(f'Unsupported index definition on {table}')
                    indexed.update(col.strip() for col in match[4].split(','))
            conn.create_table(ddl, indexed)
        # Initial definitions can contain SQLite syntax. All rows are inserted with
        # explicit columns and verified before making the destination authoritative.
        conn.begin()
        for table, _ in tables:
            source_columns = definitions[table]
            columns = ','.join(map(mysql.quote, source_columns))
            fields = ','.join('%s' for _ in source_columns)
            query = f'SELECT {columns} FROM {mysql.quote(table)}'
            if target_exists:
                expected = checksum(sqlite.execute(query))
                with conn.raw.cursor(SSCursor) as result:
                    result.execute(query)
                    actual = checksum(result)
                if expected == actual and table != 'pending':
                    row_counts[table] = actual[0]
                    continue
                conn._raw(f'DELETE FROM {mysql.quote(table)}')
            original = sqlite.execute(query + (' ORDER BY rowid' if table == 'pending' else ''))
            expected_total = 0
            expected_count = 0
            while batch := original.fetchmany(100):
                count, digest = checksum(batch)
                expected_count += count
                expected_total = (expected_total + int(digest, 16)) % (1 << 256)
                conn._raw(f'INSERT INTO {mysql.quote(table)} ({columns}) VALUES ({fields})', batch, many=True)
            with conn.raw.cursor(SSCursor) as result:
                result.execute(query)
                actual = checksum(result)
            if actual != (expected_count, format(expected_total, '064x')):
                raise ValueError(f'MySQL rows differ in {source.name}/{table}: {expected_count} → {actual[0]}')
            row_counts[table] = expected_count
        conn.commit()
        for table, index in indexes:
            conn.create_index(index)
        if sqlite.execute("SELECT 1 FROM sqlite_master WHERE name='sqlite_sequence'").fetchone():
            for table, seq in sqlite.execute('SELECT name,seq FROM sqlite_sequence'):
                conn._raw(f'ALTER TABLE {mysql.quote(table)} AUTO_INCREMENT={int(seq)+1}')
    except BaseException:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()
        sqlite.close()
    return row_counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('storage', type=Path, help='Parent containing hub and relay storage directories')
    parser.add_argument('--manifest', type=Path)
    parser.add_argument('--refresh-from', type=Path, help='Refresh a staged destination from this baseline manifest during cutover')
    args = parser.parse_args()
    if not mysql.enabled():
        parser.error('MySQL connection environment is required')
    root = args.storage.resolve()
    baseline = json.loads(args.refresh_from.read_text(encoding='utf-8')) if args.refresh_from else {}
    schemas = {}
    for service in ('hub', 'relay'):
        for source in sorted((root / service).rglob('*.sqlite3')):
            relative = source.relative_to(root).as_posix()
            schemas[relative] = copy_store(source, root / service, refresh=relative in baseline)
            if len(schemas) % 10 == 0:
                print(f'Verified {len(schemas)} stores', flush=True)
    if not schemas or 'hub/hub.sqlite3' not in schemas or 'relay/billing-outbox.sqlite3' not in schemas:
        raise RuntimeError('Source layout is incomplete')
    removed = []
    for relative in baseline.keys() - schemas.keys():
        removed.append(mysql.schema_name(root / relative, root / Path(relative).parts[0]))
    if removed:
        mysql.drop_archives(removed)
    if args.manifest:
        args.manifest.write_text(json.dumps(schemas, indent=2), encoding='utf-8')
        args.manifest.chmod(0o600)
    print(f'Verified {len(schemas)} MySQL schemas')


if __name__ == '__main__':
    main()
