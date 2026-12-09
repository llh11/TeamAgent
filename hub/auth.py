"""令牌鉴权与统一响应格式。"""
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
    return request.headers.get("X-Team-Token") or request.args.get("token") or ""


def member_required(admin=False, *, mcp=True):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            t = _token()
            m = store.row("SELECT * FROM members WHERE token=? AND role IN ('admin','member')", (t,)) if t else None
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
