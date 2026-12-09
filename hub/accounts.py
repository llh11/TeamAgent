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
    if not request.path.startswith(('/api/accounts/', '/api/platform/', '/api/orgs')):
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
        # No caller-supplied team header or integer ID may select another team's data.
        g.team_context = store._team.set('legacy')
        if request.path == '/mcp':
            return
        if _csrf_blocked():
            return fail('跨来源请求已被拒绝', 403)
        if request.path.startswith(('/api/accounts/', '/api/team')) and (request.content_length or 0) > 65536:
            return fail('请求内容过大', 413)
        token = _token() or request.args.get('t', '')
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
        if hasattr(g, 'team_context'):
            store._team.reset(g.team_context)

    @app.after_request
    def private_response(response):
        if request.path.startswith(('/api/', '/internal/', '/install', '/download')):
            response.headers['Cache-Control'] = 'no-store'
        return response


@bp.post('/api/accounts/register')
def register():
    if limited('register', 12):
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
        hashed = generate_password_hash(password)
        with registry(True) as c:
            aid = c.execute('INSERT INTO accounts(username,name,password,created) VALUES(?,?,?,?)',
                            (username, name, hashed, time.time())).lastrowid
            legal.record(c, aid, version, 'register')
    except (ValueError, sqlite3.IntegrityError) as e:
        return fail('账号已存在' if isinstance(e, sqlite3.IntegrityError) else str(e))
    return session_response(dict(id=aid, username=username, name=name))


@bp.post('/api/accounts/login')
def login():
    if limited('login', 40):
        return fail('登录尝试过多，请稍后再试', 429)
    d = data()
    with registry() as c:
        a = c.execute('SELECT * FROM accounts WHERE username=?', (str(d.get('username') or '').strip().lower(),)).fetchone()
    if not a or not check_password_hash(a['password'], str(d.get('password') or '')[:129]):
        return fail('账号或密码错误', 401)
    return session_response(dict(a))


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
    return ok(account=g.account, legal=legal.state(g.account['id']))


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


@bp.post('/api/accounts/teams')
@account_required
def create_team():
    try:
        name = text(data(), 'name')
    except ValueError as e:
        return fail(str(e))
    tid = secrets.token_hex(16)
    team_dir = os.path.dirname(store.database_path(tid))
    d = data()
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
            store.set_cfg('default_model', 'deepseek-chat')
            store.set_cfg('planner_model', 'deepseek-chat')
            store.set_cfg('deploy_site', '')
            if d.get('kind') == 'research':
                store.set_cfg('project_kind', 'research')
            if str(d.get('brief') or '').strip():
                store.set_cfg('brief', str(d['brief'])[:10000])
            store.event(mid, 'team', '创建了团队')
            if d.get('kind') == 'research':   # 科研项目自带一篇论文与章节模板
                import papers
                papers.create_paper(dict(title=name, goal=str(d.get('brief') or ''), template='draft'), mid)
        with registry(True) as c:
            c.execute('INSERT INTO teams VALUES(?,?)', (tid, time.time()))
            c.execute('INSERT INTO memberships VALUES(?,?,?)', (tid, g.account['id'], mid))
    except BaseException:
        shutil.rmtree(team_dir, ignore_errors=True)
        raise
    import model_account
    with store.team_scope(tid):   # 新团队先连接模型账户（TokenDance），连接前需要模型的操作由服务端拒绝
        model_account.set_state('pending')
        import features
        features.mark_new_team()
    return ok(team_id=tid, token=token, model_account='pending')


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
    ms = store.rows("SELECT id,name,role,skills,COALESCE(ai_experience,'') AS ai_experience,COALESCE(ai_endpoint,'') AS ai_endpoint FROM members WHERE role IN ('admin','member') ORDER BY id")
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
                c.execute("UPDATE members SET role='removed',token=NULL,relay_key=NULL,budget_cny=spent_cny WHERE id=?", (mid,))
                c.execute("DELETE FROM mcp_tokens WHERE member_id=?", (mid,))
                # Retain messages, billing and completed history; unfinished work can be reassigned.
                c.execute("UPDATE tasks SET assignee=NULL,assignment_locked=0 WHERE assignee=? AND status NOT IN ('done','review')", (mid,))
                c.execute("DELETE FROM task_leases WHERE member_id=?", (mid,))
                c.execute("UPDATE agents SET status='paused',paused_reason='负责人已离开团队' WHERE owner=?", (mid,)) if c.execute("SELECT name FROM sqlite_master WHERE name='agents'").fetchone() else None
            else:
                new_exp = m['ai_experience'] if ai_experience is None else ai_experience
                new_ep = m['ai_endpoint'] if ai_endpoint is None else ai_endpoint
                c.execute('UPDATE members SET name=?,role=?,skills=?,ai_experience=?,ai_endpoint=? WHERE id=?',
                          (name, role, skills, new_exp, new_ep, mid))
    except (ValueError, sqlite3.IntegrityError) as e:
        return fail('成员姓名不能重复' if isinstance(e, sqlite3.IntegrityError) else str(e))
    if role == 'removed':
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
    with registry(True) as c:
        iid = c.execute('INSERT INTO invitations(team,hash,label,expires,created) VALUES(?,?,?,?,?)',
                        (store.team_id(), digest(code), str(d.get('label') or '团队邀请')[:80], time.time() + 7 * 86400, time.time())).lastrowid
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


@bp.post('/api/accounts/join')
@account_required
def join():
    if limited('join', 60):
        return fail('加入尝试过于频繁', 429)
    code = str(data().get('code') or '')[:200]
    with registry(True) as c:
        inv = valid_invite(c, code)
        if not inv:
            return fail('邀请已过期、撤销或被使用', 400)
        existing = c.execute('SELECT member FROM memberships WHERE team=? AND account=?', (inv['team'], g.account['id'])).fetchone()
        if existing:
            return fail('你已加入这个团队')
        if not team_alive(inv['team']):
            return fail('邀请所属团队已关闭', 400)
        with store.team_scope(inv['team']):
            if store.row("SELECT COUNT(*) n FROM members WHERE role IN ('admin','member')")['n'] >= 50:
                return fail('团队人数已达 50 人')
            name = g.account['name']
            if store.row('SELECT id FROM members WHERE name=?', (name,)):
                name += ' (' + g.account['username'] + ')'
            if store.row('SELECT id FROM members WHERE name=?', (name,)):
                name += '-' + secrets.token_hex(3)
            token = new_token('tm_')
            mid = store.run('INSERT INTO members(name,role,token,relay_key,budget_cny,created_at) VALUES(?,?,?,?,?,?)',
                            (name, 'member', token, new_token('rk_'), 0, time.time()))
            store.event(mid, 'member', '通过邀请加入了团队')
        c.execute('INSERT INTO memberships VALUES(?,?,?)', (inv['team'], g.account['id'], mid))
        c.execute('UPDATE invitations SET used_by=? WHERE id=?', (g.account['id'], inv['id']))
    import memory
    try:
        with store.team_scope(inv['team']):
            memory.on_join(mid)   # 第 23 步：新成员的团队速览（规则生成，不调用模型）
    except Exception:
        logging.getLogger(__name__).exception('Team digest failed')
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
    if not os.path.isdir(root):
        return
    for name in os.listdir(root):
        path = os.path.join(root, name)
        if os.path.isdir(path) and now - os.path.getmtime(path) > RETAIN_DAYS * 86400:
            manifest = Path(path) / '.mysql-schemas.json'
            if mysql_backend.enabled() and manifest.is_file():
                mysql_backend.drop_archives(json.loads(manifest.read_text(encoding='utf-8')))
            shutil.rmtree(path, ignore_errors=True)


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
            c.execute("UPDATE members SET role='removed',token=NULL,relay_key=NULL,budget_cny=spent_cny WHERE id=?", (mid,))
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
    for item in plan['dissolve']:
        dissolve(item['team'])
    for item in plan['leave']:
        leave_team(item['team'], item['member'], '注销账号并离开了团队')
    with registry(True) as c:
        c.execute('DELETE FROM site_admins WHERE account=?', (g.account['id'],))
        c.execute('DELETE FROM memberships WHERE account=?', (g.account['id'],))
        c.execute('DELETE FROM sessions WHERE account=?', (g.account['id'],))
        c.execute('DELETE FROM account_mcp_tokens WHERE account=?', (g.account['id'],))
        c.execute('DELETE FROM legal_consents WHERE account=?', (g.account['id'],))
        c.execute('DELETE FROM accounts WHERE id=?', (g.account['id'],))
    response = ok(dissolved=[i['name'] for i in plan['dissolve']], left=[i['name'] for i in plan['leave']])
    _clear_cookie(response)
    return response
