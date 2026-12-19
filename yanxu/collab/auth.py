"""令牌鉴权与统一响应格式。"""
import hashlib
import hmac
import re
import secrets
import time
from functools import wraps

from flask import g, jsonify, request

import store


def fail(msg, code=400, **extra):
    return jsonify(ok=False, error=msg, **extra), code


def ok(**kw):
    return jsonify(ok=True, **kw)


def new_token(prefix):
    scope = store.team_id() + '_' if store.team_id() != 'legacy' and prefix in ('tm_', 'rk_') else ''
    return prefix + scope + secrets.token_hex(16)


def _token():
    h = request.headers.get("Authorization", "")
    if h.lower().startswith("bearer "):
        return h[7:].strip()
    return request.headers.get("X-Team-Token") or ""   # 不接受 URL 查询参数里的令牌（会进入日志、历史和 Referer）


def token_digest(token):
    return hashlib.sha256(str(token or "").encode()).hexdigest()


def find_member_by_token(token, columns="*"):
    """按令牌摘要查成员；旧数据只有明文时按明文匹配一次并立即补写摘要（首次校验即迁移）。"""
    if not token:
        return None
    h = token_digest(token)

    def lookup():
        m = store.row(f"SELECT {columns} FROM members WHERE token_hash=? AND role IN ('admin','member')", (h,))
        if m:
            return m
        m = store.row(f"SELECT {columns} FROM members WHERE token=? AND role IN ('admin','member')", (token,))
        if m:
            store.run("UPDATE members SET token_hash=? WHERE token=? AND (token_hash IS NULL OR token_hash='')", (h, token))
        return m

    m = lookup()
    if not m and store.mysql_backend.sqlite_mode() and store.project_id() != 'default':
        # 本地 SQLite 验收模式：成员主记录保存在团队默认库；项目库无命中时回查团队库
        with store.project_scope('default'):
            m = lookup()
    return m


def member_required(admin=False, *, mcp=True):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            t = _token()
            m = find_member_by_token(t)
            if not m:
                return fail("未登录或令牌无效", 401)
            if admin and m["role"] != "admin":
                return fail("需要管理员权限", 403)
            if request.method not in ("GET", "HEAD", "OPTIONS"):
                import enterprise_access
                if not enterprise_access.allows_http(m, request.method, request.path):
                    return fail("当前项目角色无权执行此操作", 403, reason_code="project_role_denied")
            if time.time() - (m["last_seen"] or 0) > 15:
                store.run("UPDATE members SET last_seen=? WHERE id=?", (time.time(), m["id"]))
            g.me = m
            import agents
            denied = agents.guard(m)
            if denied is not None:
                return denied
            if request.method=='POST' and (request.path.startswith('/api/tasks/') and not request.path.endswith(('/reassign','/assign')) or request.path in ('/api/repo/push','/api/admin/plan','/api/admin/replan','/api/admin/dispatch','/api/deploy')):
                import projects
                if not projects.execution_allowed(m['id']):
                    return fail('当前项目或成员 Agent 已暂停，停止执行并保留本地进度',409)
            return fn(*a, **kw)
        if mcp:
            wrapper.mcp_role = 'admin' if admin else 'member'
        return wrapper
    return deco


def relay_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        secret = store.relay_secret()
        got = request.headers.get("X-Relay-Secret", "")
        if not secret or not secrets.compare_digest(secret, got):
            return fail("模型服务密钥错误", 403)
        return fn(*a, **kw)
    return wrapper


_EPHEMERAL_DOWNLOAD_KEY = secrets.token_hex(32)


def _download_key():
    import os
    secret = (store.relay_secret() or os.environ.get("TEAMAGENT_DOWNLOAD_SECRET") or "").strip()
    if secret:
        return secret.encode("utf-8")
    key_file = os.path.join(store.STORAGE, ".download_signing_key")
    try:
        if os.path.isfile(key_file):
            with open(key_file, encoding="utf-8") as fh:
                val = fh.read().strip()
            if len(val) >= 32:
                return val.encode("utf-8")
        os.makedirs(store.STORAGE, exist_ok=True)
        val = secrets.token_hex(32)
        fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(val)
        return val.encode("utf-8")
    except OSError:
        return _EPHEMERAL_DOWNLOAD_KEY.encode("utf-8")


def sign_download(path, member_id, team_id=None, ttl=300, project_id=None):
    """生成 5 分钟过期的签名下载参数（不暴露成员长期令牌）。"""
    tid = team_id or store.team_id()
    pid = project_id if project_id is not None else store.project_id()
    exp = int(time.time()) + max(10, min(int(ttl), 300))
    msg = f"{path}|{tid}|{pid}|{int(member_id)}|{exp}".encode("utf-8")
    sig = hmac.new(_download_key(), msg, hashlib.sha256).hexdigest()
    params = {"exp": exp, "mid": int(member_id), "team": tid, "sig": sig}
    if pid and pid != "default":
        params["project_id"] = pid
    return params


def verify_download_context(path):
    """校验 5 分钟签名下载参数；通过返回 (member, team_id, project_id)，否则返回 (None, None, None)。"""
    sig = (request.args.get("sig") or "").strip()
    if not sig:
        return None, None, None
    try:
        exp = int(request.args.get("exp") or 0)
        mid = int(request.args.get("mid") or 0)
    except (TypeError, ValueError):
        return None, None, None
    tid = (request.args.get("team") or store.team_id() or "").strip()
    pid = (request.args.get("project_id") or "default").strip() or "default"
    if exp < time.time() or mid <= 0:
        return None, None, None
    if tid != "legacy" and not re.fullmatch(r"[a-f0-9]{32}", tid):
        return None, None, None
    if pid != "default" and not re.fullmatch(r"[a-f0-9]{32}", pid):
        return None, None, None
    msg = f"{path}|{tid}|{pid}|{mid}|{exp}".encode("utf-8")
    expected = hmac.new(_download_key(), msg, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        return None, None, None
    if tid != "legacy":
        import accounts
        if not accounts.team_alive(tid):
            return None, None, None
    with store.team_scope(tid):
        member = store.row("SELECT * FROM members WHERE id=? AND role IN ('admin','member')", (mid,))
    if not member:
        return None, None, None
    return member, tid, pid


def verify_download(path):
    """校验 5 分钟签名下载参数；通过返回对应成员行，否则返回 None。"""
    member, _, _ = verify_download_context(path)
    return member
