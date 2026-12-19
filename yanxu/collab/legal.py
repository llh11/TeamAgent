"""隐私政策与用户协议：页面、协议版本号与同意记录。

- 协议版本号是平台配置项 legal_version（网站管理员在平台策略中修改），未设置时使用 DEFAULT_VERSION；
- 注册必须勾选同意，服务端校验；每次同意记录账号、版本号、时间和来源（register / reconfirm）；
- 版本号提高后，老用户下次登录时看到重新确认的提示。提示不阻塞已打开的会话，也不拦截其他接口。
"""
import os
import time

import store
from auth import fail, ok
from flask import Blueprint, Response, g, request

bp = Blueprint("legal", __name__)
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_VERSION = "2026-12-11"   # 第 15 段：补充邮箱、登录锁定、注销与 7 天清理说明，触发重新确认
DEFAULT_OPERATOR = "TeamAgent 项目协作中台运营团队"
DEFAULT_EMAIL = "support@teamagents.top"
AGREE_REQUIRED = "请先阅读并勾选同意《用户协议》和《隐私政策》"
PAGES = {"privacy": "privacy.html", "terms": "terms.html"}


def current_version():
    with store.team_scope("legacy"):
        v = store.conf().get("legal_version")
    return str(v or DEFAULT_VERSION)[:40]


def legal_contact():
    with store.team_scope("legacy"):
        cfg = store.conf()
    op = str(cfg.get("legal_operator") or DEFAULT_OPERATOR)[:120]
    em = str(cfg.get("legal_email") or DEFAULT_EMAIL)[:120]
    return op, em


def record(c, account_id, version, source):
    """在 accounts 注册表的连接 c 上写一条同意记录（调用方负责事务）。"""
    c.execute("INSERT INTO legal_consents(account,version,ts,source) VALUES(?,?,?,?)",
              (account_id, version, time.time(), source))


def accepted(c, account_id):
    r = c.execute("SELECT version,ts FROM legal_consents WHERE account=? ORDER BY id DESC LIMIT 1", (account_id,)).fetchone()
    return (r["version"], r["ts"]) if r else ("", None)


def state(account_id):
    import accounts
    with accounts.registry() as c:
        version, ts = accepted(c, account_id)
    cur = current_version()
    return {"version": cur, "accepted_version": version, "accepted_at": ts, "needs_consent": version != cur,
            "privacy_url": "/privacy", "terms_url": "/terms"}


def _page(name):
    import html as _html
    op, em = legal_contact()
    ver_esc = _html.escape(str(current_version() or ""), quote=True)
    op_esc = _html.escape(str(op or ""), quote=True)
    em_esc = _html.escape(str(em or ""), quote=True)
    with open(os.path.join(HERE, "web", PAGES[name]), encoding="utf-8") as f:
        html = (f.read()
                .replace("{{LEGAL_VERSION}}", ver_esc)
                .replace("{{LEGAL_OPERATOR}}", op_esc)
                .replace("{{LEGAL_EMAIL}}", em_esc)
                .replace("【运营主体】", op_esc)
                .replace("【联系邮箱】", em_esc))
    return Response(html, mimetype="text/html", headers={"Cache-Control": "no-cache"})


@bp.get("/privacy")
def privacy():
    return _page("privacy")


@bp.get("/terms")
def terms():
    return _page("terms")


@bp.get("/api/legal")
def legal_info():
    return ok(version=current_version(), privacy_url="/privacy", terms_url="/terms")


@bp.post("/api/accounts/consent")
def consent():
    import accounts

    @accounts.account_required
    def inner():
        d = request.get_json(silent=True) or {}
        cur = current_version()
        if d.get("agree") is not True:
            return fail(AGREE_REQUIRED)
        if str(d.get("version") or "") != cur:
            return fail("协议已经更新，请刷新页面后阅读最新版本再确认", 409, version=cur)
        with accounts.registry(True) as c:
            record(c, g.account["id"], cur, "reconfirm")
        return ok(legal=state(g.account["id"]))
    return inner()
