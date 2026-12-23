"""Account sessions and team membership. Existing tokens retain their original database."""
import hashlib
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import threading
import time
from contextlib import contextmanager
from functools import wraps
from urllib.parse import urlsplit

from flask import Blueprint, g, request
from werkzeug.security import check_password_hash, generate_password_hash

import store
from shared import mysql_backend
from auth import _token, fail, member_required, new_token, ok

bp = Blueprint('accounts', __name__)
COOKIE = 'hub_account'
# The original token-only team. Account login, registration, invitations and linking never reveal or reach it;
# it is entered only with a member token. Teams created by accounts also accept their member tokens.
TOKEN_ONLY = 'legacy'
SCHEMA = '''
CREATE TABLE IF NOT EXISTS accounts(id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE, name TEXT, password TEXT, created REAL);
CREATE TABLE IF NOT EXISTS sessions(hash TEXT PRIMARY KEY, account INTEGER, expires REAL);
CREATE INDEX IF NOT EXISTS ix_sessions_account ON sessions(account,expires);
CREATE TABLE IF NOT EXISTS account_signin_blocks(account INTEGER PRIMARY KEY, blocked_at REAL, blocked_by INTEGER);
CREATE TABLE IF NOT EXISTS account_mcp_tokens(account INTEGER PRIMARY KEY, digest TEXT NOT NULL UNIQUE,
 default_team TEXT NOT NULL, created_at REAL NOT NULL, scopes TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS teams(id TEXT PRIMARY KEY, created REAL);
INSERT OR IGNORE INTO teams VALUES('legacy',0);
CREATE TABLE IF NOT EXISTS memberships(team TEXT, account INTEGER, member INTEGER,
 PRIMARY KEY(team,account), UNIQUE(team,member));
CREATE INDEX IF NOT EXISTS ix_memberships_account ON memberships(account);
CREATE TABLE IF NOT EXISTS invitations(id INTEGER PRIMARY KEY, team TEXT, hash TEXT UNIQUE,
 label TEXT, expires REAL, created REAL, used_by INTEGER, revoked INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS attempts(key TEXT PRIMARY KEY, count INTEGER, expires REAL);
CREATE TABLE IF NOT EXISTS trial_claims(account INTEGER PRIMARY KEY, team TEXT UNIQUE, ip TEXT, amount REAL, ts REAL, expires REAL);
-- 个人 AI 钱包：赠送额度账本、待补发名单、TokenPay 授权（Key 只在模型服务，这里只存状态）
CREATE TABLE IF NOT EXISTS cli_logins(device TEXT PRIMARY KEY, user_code TEXT, host TEXT, expires REAL, team TEXT, member INTEGER);
CREATE TABLE IF NOT EXISTS spare_teams(id TEXT PRIMARY KEY, created REAL);
CREATE TABLE IF NOT EXISTS credit_ledger(request_id TEXT PRIMARY KEY, account INTEGER NOT NULL, team TEXT, amount REAL, state TEXT, created REAL, expires REAL);
CREATE INDEX IF NOT EXISTS ix_credit_ledger_account ON credit_ledger(account);
CREATE TABLE IF NOT EXISTS credit_pending(account INTEGER PRIMARY KEY, ip TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS tokenpay_pending(account INTEGER PRIMARY KEY, nonce TEXT, data TEXT, expires REAL);
CREATE TABLE IF NOT EXISTS tokenpay_accounts(account INTEGER PRIMARY KEY, data TEXT, connected_at REAL, reconcile_day TEXT);
CREATE TABLE IF NOT EXISTS team_creations(id INTEGER PRIMARY KEY AUTOINCREMENT, account INTEGER, ts REAL);
CREATE TABLE IF NOT EXISTS site_admins(account INTEGER PRIMARY KEY, created REAL, added_by INTEGER);
CREATE TABLE IF NOT EXISTS legal_consents(id INTEGER PRIMARY KEY AUTOINCREMENT, account INTEGER NOT NULL, version TEXT NOT NULL,
 ts REAL NOT NULL, source TEXT NOT NULL DEFAULT 'register');
CREATE INDEX IF NOT EXISTS ix_legal_consents_account ON legal_consents(account,id);
CREATE TABLE IF NOT EXISTS account_emails(account INTEGER PRIMARY KEY, email TEXT NOT NULL, verified REAL);
CREATE TABLE IF NOT EXISTS email_codes(id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT NOT NULL, account INTEGER NOT NULL,
 code_hash TEXT NOT NULL, expires REAL NOT NULL, ts REAL NOT NULL);
-- 第 19 步：组织层
CREATE TABLE IF NOT EXISTS orgs(id TEXT PRIMARY KEY, name TEXT NOT NULL, owner_account INTEGER NOT NULL, created REAL);
CREATE TABLE IF NOT EXISTS org_admins(org TEXT NOT NULL, account INTEGER NOT NULL, created REAL, PRIMARY KEY(org, account));
CREATE TABLE IF NOT EXISTS org_teams(team TEXT PRIMARY KEY, org TEXT NOT NULL, joined REAL, approved_by INTEGER);
CREATE TABLE IF NOT EXISTS org_invites(id INTEGER PRIMARY KEY AUTOINCREMENT, org TEXT NOT NULL, team TEXT NOT NULL, state TEXT NOT NULL,
  invited_by INTEGER, created REAL, decided REAL, decided_by INTEGER);
CREATE TABLE IF NOT EXISTS org_tokens(digest TEXT PRIMARY KEY, org TEXT NOT NULL, account INTEGER NOT NULL, created REAL, expires REAL);
CREATE TABLE IF NOT EXISTS org_notifications(id INTEGER PRIMARY KEY AUTOINCREMENT, org TEXT NOT NULL, account INTEGER NOT NULL,
  team TEXT DEFAULT '', signal_id INTEGER, kind TEXT NOT NULL, severity TEXT DEFAULT 'info', title TEXT DEFAULT '', summary TEXT DEFAULT '',
  link TEXT DEFAULT '', created_at REAL, is_read INTEGER DEFAULT 0, dedupe TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS org_briefs(id INTEGER PRIMARY KEY AUTOINCREMENT, org TEXT NOT NULL, period TEXT NOT NULL UNIQUE, kind TEXT NOT NULL,
  data TEXT DEFAULT '{}', summary TEXT DEFAULT '', created_at REAL);
CREATE TABLE IF NOT EXISTS org_settings(org TEXT PRIMARY KEY, conf TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS org_memories(id INTEGER PRIMARY KEY AUTOINCREMENT, org TEXT NOT NULL, team TEXT, title TEXT, body TEXT,
  tags TEXT DEFAULT '[]', sources TEXT DEFAULT '[]', state TEXT NOT NULL, refs INTEGER DEFAULT 0, last_ref REAL, last_useful REAL,
  proposed_by TEXT, approved_by TEXT, created REAL, updated REAL, dedupe TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS org_policies(org TEXT PRIMARY KEY, policy TEXT, team_budgets TEXT, updated REAL);
CREATE TABLE IF NOT EXISTS policy_audit(id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT, org TEXT, team TEXT, actor TEXT, detail TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS org_report_exports(id INTEGER PRIMARY KEY AUTOINCREMENT, org TEXT, account TEXT, format TEXT, kind TEXT, ts REAL);
-- 第 20 步：目标与 AI 参谋
CREATE TABLE IF NOT EXISTS goals(id INTEGER PRIMARY KEY AUTOINCREMENT, org TEXT NOT NULL, name TEXT NOT NULL, measure TEXT DEFAULT '',
  deadline_ts REAL, owner_team TEXT DEFAULT '', budget_cny REAL DEFAULT 0, state TEXT DEFAULT 'active', created_by INTEGER, created REAL,
  last_progress REAL DEFAULT 0, progress_changed REAL);
CREATE TABLE IF NOT EXISTS goal_milestones(id INTEGER PRIMARY KEY AUTOINCREMENT, goal INTEGER NOT NULL, title TEXT NOT NULL, due_ts REAL,
  done_ts REAL, position INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS goal_projects(team TEXT NOT NULL, project TEXT NOT NULL, goal INTEGER NOT NULL, linked REAL, PRIMARY KEY(team, project));
CREATE TABLE IF NOT EXISTS goal_drafts(id INTEGER PRIMARY KEY AUTOINCREMENT, goal INTEGER NOT NULL, data TEXT DEFAULT '{}', source TEXT DEFAULT '',
  state TEXT DEFAULT 'draft', created REAL, confirmed REAL);
CREATE TABLE IF NOT EXISTS goal_requests(id INTEGER PRIMARY KEY AUTOINCREMENT, org TEXT NOT NULL, goal INTEGER NOT NULL, team TEXT NOT NULL,
  kind TEXT NOT NULL, payload TEXT DEFAULT '{}', state TEXT NOT NULL, requested_by INTEGER, created REAL, decided REAL, decided_by INTEGER,
  result TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS goal_signals(id INTEGER PRIMARY KEY AUTOINCREMENT, goal INTEGER NOT NULL, type TEXT NOT NULL, severity TEXT NOT NULL,
  evidence TEXT DEFAULT '{}', dedupe TEXT NOT NULL UNIQUE, state TEXT DEFAULT 'open', created REAL, updated REAL, resolved REAL);
CREATE TABLE IF NOT EXISTS goal_plans(id INTEGER PRIMARY KEY AUTOINCREMENT, goal INTEGER NOT NULL, day TEXT NOT NULL, auto INTEGER DEFAULT 1,
  signal_ids TEXT DEFAULT '[]', options TEXT DEFAULT '[]', text TEXT DEFAULT '', source TEXT DEFAULT '', created REAL);
'''
_init_lock = threading.Lock()
_initialized_dbs = set()


def _ensure_registry_schema(path, c):
    key = os.path.abspath(path)
    if key in _initialized_dbs:
        return
    with _init_lock:
        if key in _initialized_dbs:
            return
        c.executescript(SCHEMA)
        have = {r[1] for r in c.execute('PRAGMA table_info(account_mcp_tokens)')}
        if 'scopes' not in have:
            try:
                c.execute("ALTER TABLE account_mcp_tokens ADD COLUMN scopes TEXT NOT NULL DEFAULT ''")
            except Exception:
                pass
        if 'member' not in {r[1] for r in c.execute('PRAGMA table_info(invitations)')}:   # 邀请可以对应一位预设成员
            try:
                c.execute('ALTER TABLE invitations ADD COLUMN member INTEGER')
            except Exception:
                pass
        # 第 04 段：邀请记录发出人，落地页显示「XX 邀请你加入」；老邀请为空时显示团队所有者
        inv_cols = {r[1] for r in c.execute('PRAGMA table_info(invitations)')}
        if 'created_by' not in inv_cols:
            try:
                c.execute('ALTER TABLE invitations ADD COLUMN created_by INTEGER')
            except Exception:
                pass
        try:
            c.execute('CREATE UNIQUE INDEX IF NOT EXISTS ux_trial_claims_team ON trial_claims(team)')
        except Exception:
            pass
        c.execute('DELETE FROM site_admins WHERE account NOT IN (SELECT id FROM accounts)')
        _initialized_dbs.add(key)


@contextmanager
def registry(write=False):
    path = os.path.join(store.STORAGE, 'accounts.sqlite3')
    c = store.connect_file(path)
    try:
        c.execute('PRAGMA busy_timeout=30000')
        _ensure_registry_schema(path, c)
        if write:
            c.execute('BEGIN IMMEDIATE')
        yield c
        if write:
            c.execute('COMMIT')
    except BaseException:
        if c.in_transaction:
            c.execute('ROLLBACK')
        raise
    finally:
        c.close()


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def data():
    d = request.get_json(silent=True)
    return d if isinstance(d, dict) else {}


def text(d, key, limit=80):
    v = str(d.get(key) or '').strip()
    if not v or len(v) > limit:
        raise ValueError(f'{key} 长度须为 1–{limit} 个字符')
    return v


def _trusted_proxy():
    ip = request.remote_addr or ''
    try:
        return not ip or ipaddress.ip_address(ip).is_private or ipaddress.ip_address(ip).is_loopback
    except ValueError:
        return False


def _client_ip():
    ip = request.remote_addr or ''
    if _trusted_proxy():
        fwd = request.headers.get('X-Real-IP') or (request.headers.get('X-Forwarded-For') or '').split(',')[0]
        ip = fwd.strip() or ip
    return ip


def _is_secure():
    if request.is_secure:
        return True
    if _trusted_proxy():
        proto = (request.headers.get('X-Forwarded-Proto') or '').split(',')[0].strip().lower()
        return proto == 'https'
    return False


def limited(action, maximum=30):
    key = action + ':' + digest(_client_ip())
    now = time.time()
    with registry(True) as c:
        c.execute('DELETE FROM attempts WHERE expires<?', (now,))
        r = c.execute('SELECT count FROM attempts WHERE key=?', (key,)).fetchone()
        if r and r['count'] >= maximum:
            return True
        c.execute('INSERT INTO attempts VALUES(?,1,?) ON CONFLICT(key) DO UPDATE SET count=count+1', (key, now + 900))
    return False


def current_account(*, include_site_admin=False):
    token = request.cookies.get(COOKIE, '')
    if not token:
        return None
    with registry() as c:
        a = c.execute('SELECT a.id,a.username,a.name FROM accounts a JOIN sessions s ON s.account=a.id '
                      'WHERE s.hash=? AND s.expires>?', (digest(token), time.time())).fetchone()
        if not a:
            return None
        account = dict(a)
        if include_site_admin:
            account['site_admin'] = bool(c.execute('SELECT 1 FROM site_admins WHERE account=?', (a['id'],)).fetchone())
    return account


def account_required(fn):
    @wraps(fn)
    def wrapped(*args, **kw):
        a = current_account()
        if not a:
            return fail('请先登录账号', 401)
        g.account = a
        return fn(*args, **kw)
    wrapped.requires_account_session = True
    return wrapped


def _cookie_domain():
    host = (request.host or '').split(':', 1)[0].strip().lower()
    if host == 'teamagents.top' or host.endswith('.teamagents.top'):
        return '.teamagents.top'
    return None


def _clear_cookie(response):
    response.delete_cookie(COOKIE, path='/')
    dom = _cookie_domain()
    if dom:
        response.delete_cookie(COOKIE, path='/', domain=dom)


def session_response(a):
    token = secrets.token_urlsafe(32)
    with registry(True) as c:
        if c.execute('SELECT 1 FROM account_signin_blocks WHERE account=?', (a['id'],)).fetchone():
            return fail('此账号已暂停登录，请联系网站管理员', 403)
        c.execute('DELETE FROM sessions WHERE expires<?', (time.time(),))
        c.execute('INSERT INTO sessions VALUES(?,?,?)', (digest(token), a['id'], time.time() + 30 * 86400))
    import legal
    response = ok(account={k: a[k] for k in ('id', 'username', 'name')}, legal=legal.state(a['id']))
    response.set_cookie(COOKIE, token, max_age=30 * 86400, httponly=True, samesite='Lax', secure=_is_secure(), domain=_cookie_domain())
    response.headers['Cache-Control'] = 'no-store'
    return response


def _csrf_blocked():
    """阻止跨站或同 IP 跨端口的 Cookie 状态修改请求。"""
    if request.method not in ('POST', 'PUT', 'PATCH', 'DELETE'):
        return False
    if not request.path.startswith(('/api/accounts/', '/api/platform/', '/api/orgs', '/api/tokenpay/', '/api/tokendance/')):
        return False
    if request.headers.get('Sec-Fetch-Site', '').lower() == 'cross-site':
        return True
    origin = (request.headers.get('Origin') or '').strip()
    if origin:
        try:
            o = urlsplit(origin)
            h = urlsplit(request.host_url)
            if (o.scheme.lower(), o.netloc.lower()) != (h.scheme.lower(), h.netloc.lower()):
                return True
        except ValueError:
            return True
    return False


def install(app):
    @app.before_request
    def route_team():
        store._memo.set({})
        # No caller-supplied team header or integer ID may select another team's data.
        g.team_context = store._team.set('legacy')
        if request.path == '/mcp':
            return
        if _csrf_blocked():
            return fail('跨来源请求已被拒绝', 403)
        if request.path.startswith(('/api/accounts/', '/api/team')) and (request.content_length or 0) > 65536:
            return fail('请求内容过大', 413)
        token = _token()
        if request.path.startswith('/internal/'):  # 中转回调: 按成员的 rk_<团队>_… 密钥或团队标识路由, 再由 relay_required 校验中转密钥
            body = request.get_json(silent=True) or {}
            m = re.fullmatch(r'rk_([a-f0-9]{32})_[a-f0-9]{32}', str(body.get('relay_key') or ''))
            tid = m[1] if m else str(body.get('team') or '')
            if tid and tid != TOKEN_ONLY:
                if not re.fullmatch(r'[a-f0-9]{32}', tid) or not team_alive(tid):
                    return fail('团队已解散或不存在', 410)
                store._team.set(tid)
            return
        if re.fullmatch(r'og_[a-f0-9]{32}_[a-f0-9]{32}', token):   # 第 19 步：组织令牌只能读取组织接口，不能调用任何团队接口
            import orgs as org
            if org.token_blocked(request.path):
                return fail('组织角色只能在组织驾驶舱只读查看，不能调用团队接口；需要改动请联系团队负责人', 403)
            return
        match = re.fullmatch(r'tm_([a-f0-9]{32})_[a-f0-9]{32}', token)
        if match:
            tid = match[1]
            if not team_alive(tid):
                return fail('令牌无效', 401)
            store._team.set(tid)
            store.touch_team()
            return
        # 3.4.0 Runner 节点凭证 rn_<团队>_<随机>: 仅用于 /api/runner-node/*, 成员 Token 与节点凭证互不通用
        node_match = re.fullmatch(r'rn_([a-f0-9]{32})_[a-f0-9]{32}', token)
        if node_match and request.path.startswith('/api/runner-node/'):
            tid = node_match[1]
            if not team_alive(tid):
                return fail('节点凭证无效', 401)
            store._team.set(tid)

    @app.teardown_request
    def clear_team(exc):
        store._memo.set(None)
        if hasattr(g, 'team_context'):
            store._team.reset(g.team_context)

    @app.after_request
    def private_response(response):
        if request.path.startswith(('/api/', '/internal/', '/install', '/download')):
            response.headers['Cache-Control'] = 'no-store'
        return response


@bp.post('/api/accounts/register')
def register():
    if limited('register', 60):
        return fail('注册过于频繁，请稍后再试', 429)
    d = data()
    import legal
    if d.get('agree') is not True:   # 服务端同样校验：不勾选同意不能注册
        return fail(legal.AGREE_REQUIRED)
    version = legal.current_version()
    try:
        username = text(d, 'username', 40).lower()
        name = text(d, 'name', 40)
        password = str(d.get('password') or '')
        if not re.fullmatch(r'[a-z0-9][a-z0-9_.-]{2,39}', username):
            raise ValueError('账号使用 3–40 位字母、数字、点、下划线或连字符')
        if not 10 <= len(password) <= 128:
            raise ValueError('密码需要 10–128 个字符')
        import account_security as S
        email = str(d.get('email') or '').strip().lower()
        must = S.email_verify_required()
        if must or email:
            if not S.EMAIL_RE.fullmatch(email):
                raise ValueError('请填写正确的邮箱')
        if must:
            if not S.take_code(email, 'register', str(d.get('email_code') or '').strip()):
                raise ValueError('邮箱验证码不正确或已过期，请重新获取')
        elif S.signup_checks() and not S.PROVIDER.check(d.get('captcha_id'), d.get('captcha')):
            raise ValueError('图形验证码不正确，请刷新后重试')
        hashed = generate_password_hash(password)
        with registry(True) as c:
            if email and S.account_by_email(c, email):
                raise ValueError('这个邮箱已绑定其他账号')
            aid = c.execute('INSERT INTO accounts(username,name,password,created) VALUES(?,?,?,?)',
                            (username, name, hashed, time.time())).lastrowid
            legal.record(c, aid, version, 'register')
            c.execute('INSERT INTO credit_pending(account,ip,ts) VALUES(?,?,?)', (aid, digest(_client_ip()), time.time()))
            if email:
                c.execute('INSERT INTO account_emails(account,email,verified) VALUES(?,?,?)', (aid, email, time.time() if must else None))
    except (ValueError, sqlite3.IntegrityError) as e:
        return fail('账号已存在' if isinstance(e, sqlite3.IntegrityError) else str(e))
    __import__('funnel').record('register', account=aid)
    if email and must:
        __import__('funnel').record('email_verified', account=aid)
    import wallet
    try:
        wallet.ensure_credit(aid)   # 新用户赠送额度默认到账；失败或达到全站上限时，使用 AI 时自动补发
    except Exception:
        logging.getLogger(__name__).exception('Credit grant failed')
    return session_response(dict(id=aid, username=username, name=name))


@bp.post('/api/accounts/login')
def login():
    if limited('login', 150):
        return fail('登录尝试过多，请稍后再试', 429)
    import account_security as S
    d = data()
    key = str(d.get('username') or '').strip().lower()
    with registry() as c:
        a = c.execute('SELECT * FROM accounts WHERE username=?', (key,)).fetchone()
        if not a and '@' in key:
            aid = S.account_by_email(c, key)
            a = aid and c.execute('SELECT * FROM accounts WHERE id=?', (aid,)).fetchone()
    sec_key = f'id:{a["id"]}' if a else key
    locked, need_captcha = S.login_state(sec_key)
    if locked:
        return fail('这个账号登录失败次数过多，已锁定 15 分钟，请稍后再试或找回密码', 429, reason_code='account_locked')
    if need_captcha and not S.PROVIDER.check(d.get('captcha_id'), d.get('captcha')):
        return fail('请先填写图形验证码', 400, reason_code='captcha_required', need_captcha=True)
    if not a or not check_password_hash(a['password'], str(d.get('password') or '')[:129]):
        S.record_failure(sec_key, a['id'] if a else None)
        return fail('账号或密码错误', 401, need_captcha=S.login_state(sec_key)[1])
    S.clear_failures(sec_key)
    return session_response(dict(a))


@bp.get('/api/accounts/captcha')
def captcha():
    import account_security as S
    if limited('captcha', 240):
        return fail('请求过于频繁，请稍后再试', 429)
    cid, svg = S.PROVIDER.issue()
    return ok(id=cid, svg=svg, email_verify=S.email_verify_required(), email_verify_policy=S.email_verify_policy())


@bp.post('/api/accounts/register/code')
def register_code():
    import account_security as S
    if limited('register_code', 60):
        return fail('请求过于频繁，请稍后再试', 429)
    d = data()
    if not S.PROVIDER.check(d.get('captcha_id'), d.get('captcha')):
        msg = '请先填写图形验证码' if not str(d.get('captcha') or '').strip() else '图形验证码不正确，请刷新后重试'
        return fail(msg, 400, reason_code='captcha_required')
    email = str(d.get('email') or '').strip().lower()
    if not S.EMAIL_RE.fullmatch(email):
        return fail('请填写正确的邮箱')
    with registry() as c:
        if S.account_by_email(c, email):
            return fail('这个邮箱已绑定其他账号，请直接登录或使用“忘记密码”', 409)
    err = S.send_code(email, 'register')
    if err:
        return fail(err, 502 if '没有发出去' in err else 429)
    return ok(sent=True)


@bp.post('/api/accounts/password/forgot')
def password_forgot():
    import account_security as S
    if limited('forgot', 12):
        return fail('请求过于频繁，请稍后再试', 429)
    d = data()
    if not S.PROVIDER.check(d.get('captcha_id'), d.get('captcha')):
        msg = '请先填写图形验证码' if not str(d.get('captcha') or '').strip() else '图形验证码不正确，请刷新后重试'
        return fail(msg, 400, reason_code='captcha_required')
    email = str(d.get('email') or '').strip().lower()
    with registry() as c:
        aid = S.EMAIL_RE.fullmatch(email) and S.account_by_email(c, email)
    if aid:
        S.send_code(email, 'reset', aid)
    return ok(sent=True, message=S.RESET_SENT)   # 存在与否提示一致


@bp.post('/api/accounts/password/reset')
def password_reset():
    import account_security as S
    if limited('reset', 20):
        return fail('请求过于频繁，请稍后再试', 429)
    d = data()
    email = str(d.get('email') or '').strip().lower()
    password = str(d.get('password') or '')
    if not 10 <= len(password) <= 128:
        return fail('密码需要 10–128 个字符')
    with registry() as c:
        aid = S.account_by_email(c, email)
    if not aid or not S.take_code(email, 'reset', str(d.get('code') or '').strip(), aid):
        return fail('验证码不正确或已过期，请重新获取', 400)
    with registry(True) as c:
        c.execute('UPDATE accounts SET password=? WHERE id=?', (generate_password_hash(password), aid))
        S.revoke_sessions(c, aid)   # 重置后旧会话全部失效
        u = c.execute('SELECT username FROM accounts WHERE id=?', (aid,)).fetchone()
    S.clear_failures(f'id:{aid}'); S.clear_failures(u[0]); S.clear_failures(email)
    return ok(reset=True)


@bp.post('/api/accounts/logout')
def logout():
    with registry(True) as c:
        c.execute('DELETE FROM sessions WHERE hash=?', (digest(request.cookies.get(COOKIE, '')),))
    response = ok()
    _clear_cookie(response)
    return response


@bp.get('/api/accounts/me')
@account_required
def me():
    import legal
    with registry() as c:   # 第 14 段：老用户未绑邮箱时前端提示补绑，不强制
        row = c.execute('SELECT verified FROM account_emails WHERE account=?', (g.account['id'],)).fetchone()
    return ok(account=g.account, legal=legal.state(g.account['id']), email_verified=bool(row and row[0]))


@bp.get('/api/accounts/teams')
@account_required
def my_teams():
    return ok(teams=account_teams(g.account['id']))


def account_teams(account_id):
    import projects
    with registry() as c:
        memberships = c.execute('SELECT m.team,m.member FROM memberships m JOIN teams t ON t.id=m.team '
                                'WHERE m.account=? AND m.team!=? ORDER BY t.created,m.team',
                                (account_id, TOKEN_ONLY)).fetchall()
    result = []
    for r in memberships:
        if not team_alive(r['team']):
            continue
        with store.team_scope(r['team']):
            m = store.row("SELECT id,role FROM members WHERE id=? AND role IN ('admin','member')", (r['member'],))
            if m:
                cfg = store.conf()
                result.append(dict(id=r['team'], name=cfg.get('team_name') or cfg['project_name'], role=m['role'],
                                   owner=m['id'] == projects.owner_id()))
    return result


# ---------- 预建团队库：建团队要建上百张表，提前备好，用户点「创建」时直接取用 ----------
SPARE_TARGET = 3


def prepare_spares(target=SPARE_TARGET):
    """后台补足备用团队库。备用库没有团队目录，不会被巡检或列表当成真实团队。"""
    made = 0
    while made < target:
        with registry() as c:
            if c.execute('SELECT COUNT(*) n FROM spare_teams').fetchone()['n'] >= target:
                break
        tid = secrets.token_hex(16)
        with store.team_scope(tid):
            store.conn().close()
        with registry(True) as c:
            c.execute('INSERT INTO spare_teams(id,created) VALUES(?,?)', (tid, time.time()))
        made += 1
    return made


def _refill():
    import sys
    if 'pytest' in sys.modules or 'unittest' in sys.modules:
        return
    try:
        prepare_spares()
    except Exception:
        logging.getLogger(__name__).exception('Spare team refill failed')


def _take_spare():
    try:
        with registry(True) as c:
            r = c.execute('SELECT id FROM spare_teams ORDER BY created LIMIT 1').fetchone()
            if r and c.execute('DELETE FROM spare_teams WHERE id=?', (r['id'],)).rowcount == 1:
                return r['id']
    except Exception:
        logging.getLogger(__name__).exception('Spare team lookup failed')
    return secrets.token_hex(16)


# ---------- 预设成员：先写好谁擅长什么，AI 按能力分工；本人通过专属邀请加入后接手这个位置 ----------
def add_planned(items, actor=None):
    """在当前团队里登记还没加入的成员。返回新成员编号。"""
    out = []
    for x in (items if isinstance(items, list) else [])[:20]:
        if not isinstance(x, dict):
            continue
        name = str(x.get('name') or '').strip()[:40]
        if not name:
            continue
        if store.row("SELECT COUNT(*) n FROM members WHERE role IN ('admin','member')")['n'] >= 50:
            raise ValueError('团队人数已达 50 人')
        base, i = name, 2
        while store.row('SELECT 1 x FROM members WHERE name=?', (name,)):
            name, i = f'{base} {i}', i + 1
        out.append(store.run('INSERT INTO members(name,role,token,relay_key,skills,ai_experience,budget_cny,created_at,planned) VALUES(?,?,?,?,?,?,?,?,1)',
                             (name, 'member', new_token('tm_'), new_token('rk_'), str(x.get('skills') or '')[:2000],
                              str(x.get('ai_experience') or '')[:1000], 0, time.time())))
    if out:
        store.event(actor, 'member', f'登记了 {len(out)} 位待加入成员')
    return out


@bp.post('/api/team/planned')
@member_required(admin=True)
def planned_members():
    if store.team_id() == TOKEN_ONLY:
        return fail('此团队不支持预设成员', 403)
    try:
        ids = add_planned(data().get('members'), g.me['id'])
    except ValueError as e:
        return fail(str(e))
    return ok(ids=ids) if ids else fail('请填写成员称呼')


@bp.post('/api/accounts/teams')
@account_required
def create_team():
    import materials
    try:
        name = text(data(), 'name')
        deadline = materials.parse_deadline(data().get('deadline_ts'))
    except (ValueError, TypeError) as e:
        return fail(str(e))
    import platform_admin   # 第 07 段：同一账号每天新建团队数有上限
    cap = int(platform_admin.policy().get('teams_per_account_day') or 0)
    with registry(True) as c:
        n = c.execute('SELECT COUNT(*) n FROM team_creations WHERE account=? AND ts>?', (g.account['id'], time.time() - 86400)).fetchone()['n']
        if cap and n >= cap:
            return fail(f'今天已创建 {n} 个团队，明天再来，或先使用已有团队', 429, reason_code='team_daily_limit')
        c.execute('INSERT INTO team_creations(account,ts) VALUES(?,?)', (g.account['id'], time.time()))
    tid = _take_spare()
    team_dir = os.path.dirname(store.database_path(tid))
    d = data()
    paper_id = None
    try:
        os.makedirs(team_dir, mode=0o700)
        with store.team_scope(tid):
            token = new_token('tm_')
            mid = store.run('INSERT INTO members(name,role,token,relay_key,budget_cny,created_at) VALUES(?,?,?,?,?,?)',
                            (g.account['name'], 'admin', token, new_token('rk_'), 0, time.time()))
            store.run('INSERT INTO members(name,role,token,relay_key,budget_cny,created_at) VALUES(?,?,?,?,?,?)',
                      ('云端AI（系统）' if g.account['name'] == '云端AI' else '云端AI', 'system', new_token('sys_'), new_token('rk_'), 0, time.time()))
            store.set_cfg('project_name', name)
            store.set_cfg('team_name', name)
            store.set_cfg('owner_member', mid)
            store.set_cfg('total_budget', 0)
            store.set_cfg('gift_cny', 0)
            pconf = store.platform_conf()
            def_model = str(pconf.get('default_model') or 'deepseek-flash').strip() or 'deepseek-flash'
            plan_model = str(pconf.get('planner_model') or def_model).strip() or def_model
            store.set_cfg('default_model', def_model)
            store.set_cfg('planner_model', plan_model)
            store.set_cfg('deploy_site', '')
            # 第 06 段：新团队默认通用项目；老团队未写 project_kind 时仍按研发项目读取
            store.set_cfg('project_kind', d.get('kind') if d.get('kind') in ('general', 'dev', 'research') else 'general')
            if str(d.get('brief') or '').strip():
                store.set_cfg('brief', str(d['brief'])[:10000])
            if str(d.get('instructions') or '').strip():
                store.set_cfg('project_instructions', str(d['instructions'])[:4000])
            materials.save(d.get('kickoff'), deadline)
            if str(d.get('my_skills') or '').strip():
                store.run('UPDATE members SET skills=? WHERE id=?', (str(d['my_skills'])[:2000], mid))
            store.event(mid, 'team', '创建了团队')
            add_planned(d.get('roster'), mid)
            if d.get('kind') == 'research':   # 科研项目自带一篇论文与章节模板
                import papers
                paper_id = papers.create_paper(dict(title=name, goal=str(d.get('brief') or ''), deadline_ts=deadline, template='draft'), mid)
        with registry(True) as c:
            c.execute('INSERT INTO teams VALUES(?,?)', (tid, time.time()))
            c.execute('INSERT INTO memberships VALUES(?,?,?)', (tid, g.account['id'], mid))
    except BaseException:
        shutil.rmtree(team_dir, ignore_errors=True)
        raise
    import model_account
    import wallet
    with store.team_scope(tid):   # 费用跟人走：创建人有赠送额度或 TokenPay 就能直接使用 AI
        model_account.set_state('pending')
        ma_state = 'pending' if wallet.decide(('a', g.account['id']))['kind'] == 'none' else 'trial'
        import features
        features.mark_new_team()
    __import__('funnel').record('team_created', team=tid, account=g.account['id'])
    threading.Thread(target=_refill, daemon=True).start()
    return ok(team_id=tid, token=token, model_account=ma_state, paper_id=paper_id)


@bp.post('/api/accounts/enter')
@account_required
def enter_team():
    tid = str(data().get('team_id') or '')
    with registry() as c:
        r = c.execute('SELECT member FROM memberships WHERE account=? AND team=? AND team!=?', (g.account['id'], tid, TOKEN_ONLY)).fetchone()
    if not r or not team_alive(tid):
        return fail('没有此团队的访问权限', 403)
    with store.team_scope(tid):
        m = store.row("SELECT token,relay_key FROM members WHERE id=? AND role IN ('admin','member')", (r['member'],))
        if not m:return fail('成员已离开团队', 403)
        if data().get('desktop') is True:
            relay = store.conf()['relay_url'].rstrip('/')
            return ok(token=m['token'], relay_key=m['relay_key'], relay_url=(relay if relay.endswith('/v1') else relay+'/v1') if relay else '')
    return ok(token=m['token'])


@bp.get('/api/team')
@member_required()
def current_team():
    import projects
    with store.project_scope('default'):
        cfg = store.conf()
    ms = store.rows("SELECT id,name,role,skills,COALESCE(ai_experience,'') AS ai_experience,COALESCE(ai_endpoint,'') AS ai_endpoint,COALESCE(planned,0) AS planned FROM members WHERE role IN ('admin','member') ORDER BY id")
    return ok(team=dict(id=store.team_id(), name=cfg.get('team_name') or cfg['project_name'], brief=cfg.get('team_brief',cfg['brief']), track=cfg.get('team_track',cfg['track'])),
              members=ms, me=g.me['id'], admin=g.me['role'] == 'admin',owner_id=projects.owner_id(), token_only=store.team_id() == TOKEN_ONLY)


@bp.get('/api/team/contributions')
@member_required()
def contributions():
    import projects
    import team_activity

    owner = projects.owner_id()
    if g.me['id'] != owner:
        return fail('仅团队所有者可查看成员贡献', 403)
    days = request.args.get('days', '30')
    if days not in ('7', '30', '90'):
        return fail('统计范围须为近 7、30 或 90 天')
    available = projects.listing()
    selected = request.args.get('project', '')
    scope = [p for p in available if not selected or p['id'] == selected]
    if not scope:
        return fail('团队中没有此项目', 404)
    return ok(days=int(days), project=selected, projects=[dict(id=p['id'], name=p['name']) for p in available],
              members=team_activity.summarize(scope, int(days), owner))


@bp.post('/api/team')
@member_required(admin=True)
def edit_team():
    d = data()
    try:
        name = text(d, 'name')
        if len(str(d.get('brief', ''))) > 10000 or len(str(d.get('track', ''))) > 80:
            raise ValueError('团队资料过长')
    except ValueError as e:
        return fail(str(e))
    with store.project_scope('default'), store.tx() as c:
        import json
        for k, v in dict(team_name=name, team_brief=str(d.get('brief') or ''), team_track=str(d.get('track') or '')).items():
            c.execute('INSERT INTO config VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (k, json.dumps(v)))
    store.event(g.me['id'], 'team', '更新了团队资料')
    return ok()


@bp.post('/api/team/link-account')
@account_required
@member_required()
def link_account():
    if store.team_id() == TOKEN_ONLY:
        return fail('令牌团队只能使用成员令牌登录，不能关联账号', 403)
    try:
        with registry(True) as c:
            c.execute('INSERT INTO memberships VALUES(?,?,?)', (store.team_id(), g.account['id'], g.me['id']))
    except sqlite3.IntegrityError:
        return fail('账号或成员已关联，不能重复关联', 409)
    return ok()


@bp.post('/api/team/members/<int:mid>')
@member_required(admin=True)
def edit_member(mid):
    import projects
    owner=projects.owner_id()
    d = data()
    try:
        name = text(d, 'name', 40)
        role = d.get('role', 'member')
        skills = str(d.get('skills') or '')[:2000]
        ai_experience = str(d.get('ai_experience') or '')[:1000] if 'ai_experience' in d else None
        ai_endpoint = str(d.get('ai_endpoint') or '')[:120] if 'ai_endpoint' in d else None
        if role not in ('admin', 'member', 'removed'):
            raise ValueError('成员角色无效')
        with store.tx() as c:
            m = c.execute("SELECT * FROM members WHERE id=? AND role IN ('admin','member')", (mid,)).fetchone()
            if not m:
                return fail('成员不存在', 404)
            if mid==g.me['id'] and role!='admin':return fail('不能移除自己或降低自己的管理员权限')
            if mid==owner and role!='admin':return fail('不能降低团队所有者权限',403)
            if g.me['id']!=owner and (m['role']=='admin' or role=='admin'):
                return fail('仅团队所有者可任免管理员或编辑管理员',403)
            if role == 'removed':
                c.execute("UPDATE members SET role='removed',token=NULL,token_hash=NULL,relay_key=NULL,budget_cny=spent_cny WHERE id=?", (mid,))
                c.execute("DELETE FROM mcp_tokens WHERE member_id=?", (mid,))
                # Retain messages, billing and completed history; unfinished work can be reassigned.
                c.execute("UPDATE tasks SET assignee=NULL,assignment_locked=0 WHERE assignee=? AND status NOT IN ('done','review')", (mid,))
                c.execute("DELETE FROM task_leases WHERE member_id=?", (mid,))
            else:
                new_exp = m['ai_experience'] if ai_experience is None else ai_experience
                new_ep = m['ai_endpoint'] if ai_endpoint is None else ai_endpoint
                c.execute('UPDATE members SET name=?,role=?,skills=?,ai_experience=?,ai_endpoint=? WHERE id=?',
                          (name, role, skills, new_exp, new_ep, mid))
    except (ValueError, sqlite3.IntegrityError) as e:
        return fail('成员姓名不能重复' if isinstance(e, sqlite3.IntegrityError) else str(e))
    if role == 'removed':
        try:
            import agents
            agents.pause_for_owner(mid)
        except Exception:
            pass
        for project in projects.listing():
            with store.project_scope(project['id']):
                store.run("UPDATE tasks SET assignee=NULL,assignment_locked=0 WHERE assignee=? AND status NOT IN ('done','review')",(mid,))
        with registry(True) as c:
            c.execute('DELETE FROM memberships WHERE team=? AND member=?', (store.team_id(), mid))
    store.event(g.me['id'], 'member', ('移除了成员 ' if role == 'removed' else '编辑了成员 ') + name)
    return ok()


@bp.post('/api/me/profile')
@member_required()
def own_profile():
    try:
        d = data()
        name = text(d, 'name', 40) if d.get('name') is not None else g.me['name']
        cur = store.row('SELECT skills,COALESCE(ai_experience,\'\') AS ai_experience,COALESCE(ai_endpoint,\'\') AS ai_endpoint FROM members WHERE id=?', (g.me['id'],)) or {}
        skills = str(d.get('skills') or '')[:2000] if 'skills' in d else (cur.get('skills') or '')
        ai_exp = str(d.get('ai_experience') or '')[:1000] if 'ai_experience' in d else (cur.get('ai_experience') or '')
        ai_ep = str(d.get('ai_endpoint') or '')[:120] if 'ai_endpoint' in d else (cur.get('ai_endpoint') or '')
        store.run('UPDATE members SET name=?,skills=?,ai_experience=?,ai_endpoint=? WHERE id=?',
                  (name, skills, ai_exp, ai_ep, g.me['id']))
    except (ValueError, sqlite3.IntegrityError):
        return fail('姓名无效或已存在')
    return ok(name=name, skills=skills, ai_experience=ai_exp, ai_endpoint=ai_ep)


@bp.get('/api/team/invitations')
@member_required(admin=True)
def invitations():
    if store.team_id() == TOKEN_ONLY:
        return ok(invitations=[])
    with registry() as c:
        rows = [dict(r) for r in c.execute('SELECT id,label,expires,used_by,revoked FROM invitations WHERE team=? ORDER BY id DESC LIMIT 30', (store.team_id(),))]
    return ok(invitations=rows)


@bp.post('/api/team/invitations')
@member_required(admin=True)
def invite():
    if store.team_id() == TOKEN_ONLY:
        return fail('令牌团队不通过邀请链接加入；请在设置中为新成员生成令牌', 403)
    if limited('invite', 60):
        return fail('邀请创建过于频繁', 429)
    d = data()
    code = secrets.token_urlsafe(32)
    seat = None
    if d.get('member'):   # 专属邀请：加入后接手预设成员的能力说明和已分配任务
        seat = store.row("SELECT id,name FROM members WHERE id=? AND planned=1 AND role='member'", (d['member'],)) if str(d['member']).isdigit() else None
        if not seat:
            return fail('这位成员已经加入或不存在', 409)
    label = seat['name'] if seat else str(d.get('label') or '团队邀请')
    with registry(True) as c:
        iid = c.execute('INSERT INTO invitations(team,hash,label,expires,created,created_by,member) VALUES(?,?,?,?,?,?,?)',
                        (store.team_id(), digest(code), label[:80], time.time() + 7 * 86400, time.time(), g.me['id'], seat['id'] if seat else None)).lastrowid
    __import__('funnel').record('invite_sent')
    return ok(id=iid, code=code)


@bp.post('/api/team/invitations/<int:iid>/revoke')
@member_required(admin=True)
def revoke(iid):
    with registry(True) as c:
        c.execute('UPDATE invitations SET revoked=1 WHERE id=? AND team=?', (iid, store.team_id()))
    return ok()


def valid_invite(c, code):
    # Invitations created for the token-only team before this rule are treated as invalid.
    return c.execute('SELECT * FROM invitations WHERE hash=? AND revoked=0 AND used_by IS NULL AND expires>? AND team!=?',
                     (digest(code), time.time(), TOKEN_ONLY)).fetchone()


INVITE_ERRORS = {
    'invite_not_found': '这个邀请链接无效，可能复制不完整。请联系邀请你的人重新发一个链接。',
    'invite_expired': '这个邀请链接已过期（有效期 7 天）。请联系邀请你的人重新发一个链接。',
    'invite_revoked': '这个邀请链接已被撤销。请联系邀请你的人重新发一个链接。',
    'invite_used': '这个邀请链接已经有人用过了（每个链接限一人使用）。请联系邀请你的人重新发一个链接。',
    'team_closed': '邀请你的团队已经注销，无法加入。',
}


def _invite_state(c, code):
    """返回 (邀请行, 错误码)。错误码为 None 表示邀请可用。"""
    inv = c.execute('SELECT * FROM invitations WHERE hash=? AND team!=?', (digest(code), TOKEN_ONLY)).fetchone() if code else None
    if not inv:
        return None, 'invite_not_found'
    if not team_alive(inv['team']):
        return inv, 'team_closed'
    if inv['revoked']:
        return inv, 'invite_revoked'
    if inv['used_by'] is not None:
        return inv, 'invite_used'
    if inv['expires'] <= time.time():
        return inv, 'invite_expired'
    return inv, None


def _inviter_name(inv):
    """邀请人昵称；老邀请没有记录发出人时显示团队所有者。"""
    try:
        with store.team_scope(inv['team']):
            mid = inv['created_by'] if 'created_by' in inv.keys() else None
            row = store.row('SELECT name FROM members WHERE id=?', (mid,)) if mid else None
            if not row:
                row = store.row("SELECT name FROM members WHERE role='admin' ORDER BY id LIMIT 1")
            return row['name'] if row else ''
    except Exception:
        logging.getLogger(__name__).exception('Inviter lookup failed')
        return ''


@bp.get('/api/invitations/preview')
def invitation_preview():
    """第 04 段：邀请落地页用，无需登录。只返回团队名、邀请人昵称、成员数和邀请状态，不返回令牌。"""
    if limited('invite_preview', 120):
        return fail('请求过于频繁，请稍后再试', 429)
    code = str(request.args.get('code') or '')[:200]
    with registry() as c:
        inv, err = _invite_state(c, code)
        member = False
        try:
            acc = current_account()
        except Exception:
            acc = None
        if inv and acc:
            member = bool(c.execute('SELECT 1 FROM memberships WHERE team=? AND account=?', (inv['team'], acc['id'])).fetchone())
    if not inv:
        return fail(INVITE_ERRORS[err], 404, reason_code=err)
    inviter = _inviter_name(inv)
    info = {'team_id': inv['team'], 'inviter': inviter, 'already_member': member}
    if err != 'team_closed':
        try:
            info['team_name'] = team_name(inv['team'])
            with store.team_scope(inv['team']):
                info['member_count'] = store.row("SELECT COUNT(*) n FROM members WHERE role IN ('admin','member')")['n']
        except Exception:
            logging.getLogger(__name__).exception('Invite preview failed')
    if err and not member:
        return fail(INVITE_ERRORS[err], 410, reason_code=err, **info)
    return ok(**info)


@bp.post('/api/accounts/join')
@account_required
def join():
    if limited('join', 60):
        return fail('加入尝试过于频繁，请稍后再试', 429, reason_code='rate_limited')
    code = str(data().get('code') or '')[:200]
    with registry(True) as c:
        inv, err = _invite_state(c, code)
        # 已经是成员：幂等成功，返回成员令牌供前端直接进入该团队（重复点同一个链接也不报错）
        mem = inv and c.execute('SELECT member FROM memberships WHERE team=? AND account=?', (inv['team'], g.account['id'])).fetchone()
        if mem:
            with store.team_scope(inv['team']):
                mrow = store.row('SELECT token FROM members WHERE id=?', (mem['member'],))
            return ok(already=True, team_id=inv['team'], token=(mrow['token'] if mrow else ''))
        if err:
            return fail(INVITE_ERRORS[err], 410 if inv else 404, reason_code=err,
                        inviter=_inviter_name(inv) if inv else '')
        cur = c.execute(
            'UPDATE invitations SET used_by=? WHERE id=? AND used_by IS NULL AND revoked=0 AND expires>?',
            (g.account['id'], inv['id'], time.time()),
        )
        if cur.rowcount != 1:
            return fail(INVITE_ERRORS['invite_used'], 410, reason_code='invite_used', inviter=_inviter_name(inv))
        with store.team_scope(inv['team']):
            if store.row("SELECT COUNT(*) n FROM members WHERE role IN ('admin','member')")['n'] >= 50:
                c.execute('UPDATE invitations SET used_by=NULL WHERE id=? AND used_by=?', (inv['id'], g.account['id']))
                return fail('团队人数已达 50 人')
            name = g.account['name']
            if store.row('SELECT id FROM members WHERE name=?', (name,)):
                name += ' (' + g.account['username'] + ')'
            if store.row('SELECT id FROM members WHERE name=?', (name,)):
                name += '-' + secrets.token_hex(3)
            token = new_token('tm_')
            seat = inv['member'] if 'member' in inv.keys() else None
            if seat and store.row("SELECT 1 x FROM members WHERE id=? AND planned=1 AND role='member'", (seat,)):
                mid = int(seat)   # 接手预设位置：任务和能力说明保留，凭证换新
                store.run('UPDATE members SET name=?,token=?,token_hash=NULL,relay_key=?,planned=0,created_at=? WHERE id=?',
                          (name, token, new_token('rk_'), time.time(), mid))
            else:
                mid = store.run('INSERT INTO members(name,role,token,relay_key,budget_cny,created_at) VALUES(?,?,?,?,?,?)',
                                (name, 'member', token, new_token('rk_'), 0, time.time()))
            store.event(mid, 'member', '通过邀请加入了团队')
        c.execute('INSERT INTO memberships VALUES(?,?,?)', (inv['team'], g.account['id'], mid))
    import memory
    try:
        with store.team_scope(inv['team']):
            memory.on_join(mid)   # 第 23 步：新成员的团队速览（规则生成，不调用模型）
    except Exception:
        logging.getLogger(__name__).exception('Team digest failed')
    __import__('funnel').record('invite_accepted', team=inv['team'], account=g.account['id'])
    return ok(token=token, team_id=inv['team'])


# ---------- 自主注销：团队所有者注销团队，账号持有人注销账号 ----------
RETAIN_DAYS = 7   # 注销后的团队目录归档保留天数（仅用于误操作恢复），之后自动清除


MARK = '.dissolved'


def _deleted_root():
    return os.path.join(store.STORAGE, 'deleted')


def team_alive(tid):
    path = store.database_path(tid)
    return not os.path.exists(os.path.join(os.path.dirname(path), MARK)) and store.database_exists(path)


def _archive(folder, tid):
    """移到归档目录。Linux 下打开中的数据库不影响改名；其他平台被占用时短暂重试，仍失败则保留注销标记待下次清理。"""
    os.makedirs(_deleted_root(), mode=0o700, exist_ok=True)
    dest = os.path.join(_deleted_root(), f'{tid}-{int(time.time())}')
    if mysql_backend.enabled():
        base = Path(folder)
        scopes = [base, *(base / 'projects').glob('*')]
        names = [mysql_backend.schema_name(scope / name, store.STORAGE) for scope in scopes
                 for name in ('hub.sqlite3', 'forge.sqlite3', 'forge-team.sqlite3')]
        (base / '.mysql-schemas.json').write_text(json.dumps(names), encoding='utf-8')
    for _ in range(10):
        try:
            os.replace(folder, dest)
            os.utime(dest)
            return True
        except OSError:
            time.sleep(0.2)
    return False


def purge_deleted(now=None):
    root, now = _deleted_root(), now or time.time()
    teams = os.path.join(store.STORAGE, 'teams')
    if os.path.isdir(teams):   # 补做之前未能移走的已注销团队
        for tid in os.listdir(teams):
            if os.path.exists(os.path.join(teams, tid, MARK)):
                _archive(os.path.join(teams, tid), tid)
    purged = []
    if not os.path.isdir(root):
        return purged
    for name in os.listdir(root):
        if name.endswith('.jsonl'):
            continue
        path = os.path.join(root, name)
        if os.path.isdir(path) and now - os.path.getmtime(path) > RETAIN_DAYS * 86400:
            manifest = Path(path) / '.mysql-schemas.json'
            if mysql_backend.enabled() and manifest.is_file():
                mysql_backend.drop_archives(json.loads(manifest.read_text(encoding='utf-8')))
            shutil.rmtree(path, ignore_errors=True)
            purged.append(name)
    if purged:   # 第 15 段：每次清理写审计日志
        logging.getLogger(__name__).info('Purged dissolved teams: %s', purged)
        try:
            with open(os.path.join(store.STORAGE, 'purge-audit.jsonl'), 'a', encoding='utf-8') as fh:   # 写在归档目录外，归档目录只放团队归档
                fh.write(json.dumps({'ts': now, 'purged': purged}, ensure_ascii=False) + '\n')
        except OSError:
            logging.getLogger(__name__).exception('Purge audit write failed')
    return purged


_LAST_PURGE = [0.0]


def purge_tick(now=None):
    """第 15 段：每日清理解散超过 RETAIN_DAYS 天的团队数据（数据库、附件、对象文件），挂在后台调度 legacy 轮次。"""
    now = now or time.time()
    if now - _LAST_PURGE[0] < 86400:
        return []
    _LAST_PURGE[0] = now
    return purge_deleted(now)


def check_password(account_id, password):
    with registry() as c:
        a = c.execute('SELECT password FROM accounts WHERE id=?', (account_id,)).fetchone()
    return bool(a) and check_password_hash(a['password'], str(password or '')[:129])


def team_name(tid):
    with store.team_scope(tid):
        cfg = store.conf()
        return cfg.get('team_name') or cfg['project_name']


def dissolve(tid):
    """移出团队目录：所有成员令牌立即失效（route_team 找不到数据库即返回 401），注册表中的成员关系与邀请一并删除。"""
    if tid == TOKEN_ONLY or not re.fullmatch(r'[a-f0-9]{32}', tid):
        raise ValueError('该团队不能注销')
    folder = os.path.dirname(store.database_path(tid))
    with open(os.path.join(folder, MARK), 'w') as fh:   # 先让全部令牌失效，再清理注册表和目录
        fh.write(str(time.time()))
    with registry(True) as c:
        c.execute('DELETE FROM memberships WHERE team=?', (tid,))
        c.execute('DELETE FROM invitations WHERE team=?', (tid,))
        c.execute('DELETE FROM teams WHERE id=?', (tid,))
    store._tenant_ready.difference_update({p for p in store._tenant_ready if p.startswith(folder)})
    _archive(folder, tid)
    purge_deleted()


@bp.post('/api/team/dissolve')
@account_required
@member_required()
def dissolve_team():
    import projects
    tid = store.team_id()
    if tid == TOKEN_ONLY:
        return fail('原始令牌团队不能在线注销', 403)
    if g.me['id'] != projects.owner_id():
        return fail('只有团队所有者可以注销团队', 403)
    with registry() as c:
        linked = c.execute('SELECT 1 FROM memberships WHERE team=? AND account=? AND member=?', (tid, g.account['id'], g.me['id'])).fetchone()
    if not linked:
        return fail('请使用创建团队的账号登录后再注销', 403)
    if limited('close', 20):
        return fail('操作过于频繁，请稍后再试', 429)
    d = data()
    name = team_name(tid)
    if str(d.get('confirm') or '').strip() != name:
        return fail('请输入完整的团队名称以确认注销')
    if not check_password(g.account['id'], d.get('password')):
        return fail('账号密码不正确', 403)
    dissolve(tid)
    return ok(team=name)


def closure_plan(account_id):
    """注销账号前的影响清单：dissolve=只有自己的团队，leave=将被移出的团队，blocked=自己是所有者且还有其他成员。"""
    with registry() as c:
        rows = c.execute('SELECT team,member FROM memberships WHERE account=?', (account_id,)).fetchall()
    plan = {'dissolve': [], 'leave': [], 'blocked': [], 'unlink': []}
    for r in rows:
        tid, mid = r['team'], r['member']
        if tid == TOKEN_ONLY or not team_alive(tid):
            plan['unlink'].append({'team': tid, 'member': mid})
            continue
        import projects
        with store.team_scope(tid):
            m = store.row("SELECT id FROM members WHERE id=? AND role IN ('admin','member')", (mid,))
            others = store.row("SELECT COUNT(*) n FROM members WHERE role IN ('admin','member') AND id!=?", (mid,))['n']
            owner = projects.owner_id()
            cfg = store.conf()
        item = {'team': tid, 'member': mid, 'name': cfg.get('team_name') or cfg['project_name'], 'others': others}
        if not m:
            plan['unlink'].append(item)
        elif owner == mid:
            plan['blocked' if others else 'dissolve'].append(item)
        else:
            plan['leave'].append(item)
    return plan


def leave_team(tid, mid, note):
    """与管理员移除成员相同：令牌和模型密钥作废，未完成任务释放给其他成员，历史记录保留。"""
    import projects
    with store.team_scope(tid):
        with store.tx() as c:
            c.execute("UPDATE members SET role='removed',token=NULL,token_hash=NULL,relay_key=NULL,budget_cny=spent_cny WHERE id=?", (mid,))
            c.execute("DELETE FROM mcp_tokens WHERE member_id=?", (mid,))
            c.execute("DELETE FROM task_leases WHERE member_id=?", (mid,))
        for project in projects.listing():
            with store.project_scope(project['id']):
                store.run("UPDATE tasks SET assignee=NULL,assignment_locked=0 WHERE assignee=? AND status NOT IN ('done','review')", (mid,))
        import agents
        agents.pause_for_owner(mid)
        store.event(mid, 'member', note)


@bp.get('/api/accounts/closure')
@account_required
def closure_preview():
    plan = closure_plan(g.account['id'])
    pick = lambda k: [{'name': i['name'], 'others': i['others']} for i in plan[k]]
    return ok(dissolve=pick('dissolve'), leave=pick('leave'), blocked=pick('blocked'), username=g.account['username'])


@bp.post('/api/accounts/delete')
@account_required
def delete_account():
    if limited('close', 20):
        return fail('操作过于频繁，请稍后再试', 429)
    d = data()
    if str(d.get('confirm') or '').strip().lower() != g.account['username']:
        return fail('请输入你的账号名以确认注销')
    if not check_password(g.account['id'], d.get('password')):
        return fail('账号密码不正确', 403)
    with registry() as c:
        is_sa = bool(c.execute('SELECT 1 FROM site_admins WHERE account=?', (g.account['id'],)).fetchone())
        if is_sa:
            sa_count = c.execute('SELECT COUNT(*) FROM site_admins s JOIN accounts a ON a.id=s.account').fetchone()[0]
            if sa_count <= 1:
                return fail('你是唯一一位网站管理员，请先添加其他网站管理员后再注销账号', 409)
    plan = closure_plan(g.account['id'])
    if plan['blocked']:
        return fail('你是以下团队的所有者且团队里还有其他成员，请先移除成员或注销团队：' + '、'.join(i['name'] for i in plan['blocked']), 409)
    import tokenpay
    if not tokenpay.forget(g.account['id']):   # 先清除模型服务里的 TokenPay 授权 Key，失败则不继续注销
        return fail('暂时无法清除你的 TokenPay 授权，请稍后重试', 502)
    for item in plan['dissolve']:
        dissolve(item['team'])
    for item in plan['leave']:
        leave_team(item['team'], item['member'], '注销账号并离开了团队')
    with registry(True) as c:
        c.execute('DELETE FROM site_admins WHERE account=?', (g.account['id'],))
        c.execute('DELETE FROM memberships WHERE account=?', (g.account['id'],))
        c.execute('DELETE FROM sessions WHERE account=?', (g.account['id'],))
        c.execute('DELETE FROM account_mcp_tokens WHERE account=?', (g.account['id'],))
        c.execute('DELETE FROM credit_pending WHERE account=?', (g.account['id'],))
        c.execute('DELETE FROM org_tokens WHERE account=?', (g.account['id'],))
        c.execute('DELETE FROM org_admins WHERE account=?', (g.account['id'],))
        c.execute('DELETE FROM legal_consents WHERE account=?', (g.account['id'],))
        # 第 15 段：解除邮箱绑定、作废未用验证码，邮箱可重新注册
        row = c.execute('SELECT email FROM account_emails WHERE account=?', (g.account['id'],)).fetchone()
        c.execute('DELETE FROM account_emails WHERE account=?', (g.account['id'],))
        c.execute('DELETE FROM email_codes WHERE account=?', (g.account['id'],))
        if row:
            c.execute('DELETE FROM email_codes WHERE email=?', (row[0],))
        c.execute('DELETE FROM accounts WHERE id=?', (g.account['id'],))
    response = ok(dissolved=[i['name'] for i in plan['dissolve']], left=[i['name'] for i in plan['leave']])
    _clear_cookie(response)
    return response
