"""TokenPay：成员把自己的 TokenDance 余额授权给 TeamAgent 使用，谁发起 AI 就扣谁的余额。

与旧版「团队级 TokenDance 授权」的区别：授权跟人走，不再由管理员替全队付款；授权和每次请求都带观猹分配的 App URL
（tokendance.APP_URL），调用因此计入 TeamAgent 应用。平台价格不变，应用定价未开通，不发送定价请求头。

流程（S256 PKCE，https://tokendance.space/docs/api-key-oauth.md）：
1. 本人点「连接 TokenPay」，Hub 生成 verifier（只存服务端，10 分钟有效）并返回授权链接；
2. 确认后回到 /api/tokenpay/callback/<nonce>。浏览器登录的不是发起授权的账号时，先显示确认页，防止有人拿自己的链接骗别人授权；
3. Hub 用授权码换 Key，直接交给中转保存，Hub 不落盘；账号库只记状态。
旧接口 /api/tokendance/* 保留为别名，老版本桌面端不用升级即可连接。
"""
import functools
import hashlib
import json
import logging
import re
import secrets
import time
import urllib.error
from html import escape
from urllib.parse import urlencode

import store
import tokendance as td
from auth import _token, fail, member_required, ok
from flask import Blueprint, g, redirect, request

bp = Blueprint("tokenpay", __name__)
log = logging.getLogger(__name__)
PENDING_TTL = 600
RETURN_TO = ("settings", "onboarding", "studio")
NEXT = {"connected": "已连接 TokenPay。", "denied": "已取消授权，可以重新连接。",
        "expired": "授权已超过 10 分钟，请重新连接。", "failed": "没有完成连接，请重试。"}


def _registry(write=False):
    import accounts
    return accounts.registry(write)


def _alias(path, methods):
    """同时注册新接口和旧版桌面端使用的 /api/tokendance/*。"""
    def deco(fn):
        for prefix in ("/api/tokenpay/", "/api/tokendance/"):
            bp.add_url_rule(prefix + path, endpoint=f"{prefix.split('/')[2]}_{fn.__name__}", view_func=fn, methods=methods)
        return fn
    return deco


def account_api(fn):
    """本人操作：带成员令牌时用该成员绑定的账号，否则用账号登录会话。不开放给 MCP。"""
    def with_member():
        import wallet
        account = wallet.account_of(store.team_id(), g.me["id"]) if store.team_id() != "legacy" else None
        if not account:
            return fail("请先绑定账号：TokenPay 跟随个人账号，团队令牌不能连接", 400, reason_code="need_account")
        return fn(account)
    guarded = member_required(mcp=False)(with_member)

    @functools.wraps(fn)
    def wrapper():
        if _token():
            return guarded()
        import accounts
        account = accounts.current_account()
        return fn(account["id"]) if account else fail("请先登录账号", 401)
    return wrapper


def _load(account):
    with _registry() as c:
        r = c.execute("SELECT data,connected_at FROM tokenpay_accounts WHERE account=?", (account,)).fetchone()
    return dict(json.loads(r["data"] or "{}"), connected_at=r["connected_at"]) if r else None


@_alias("authorize", ["POST"])
@account_api
def authorize(account):
    d = request.get_json(silent=True) or {}
    period, expiration = str(d.get("quota_period") or "month"), str(d.get("expiration") or "never")
    return_to = str(d.get("return_to") or "settings")
    if period not in td.QUOTA_PERIODS or expiration not in td.EXPIRATIONS:
        return fail("限额周期或有效期无效")
    if return_to not in RETURN_TO:
        return fail("返回位置无效")
    limit = d.get("limit")
    if limit in (None, ""):
        limit = None
    else:
        try:
            limit = round(float(limit), 2)
        except (TypeError, ValueError):
            return fail("消费限额必须是数字")
        if not 0.01 <= limit <= 999999.99:
            return fail("消费限额须在 0.01 至 999,999.99 元之间，留空表示不限额")
    verifier, challenge = td.new_pkce()
    nonce, origin = secrets.token_hex(16), td._origin()
    with _registry() as c:
        username = c.execute("SELECT username FROM accounts WHERE id=?", (account,)).fetchone()["username"]
    key_name = f"TeamAgent·{username}"
    data = {"verifier": verifier, "origin": origin, "key_name": key_name, "limit": limit, "quota_period": period, "return_to": return_to}
    with _registry(True) as c:
        c.execute("DELETE FROM tokenpay_pending WHERE account=? OR expires<?", (account, time.time() - 86400))
        c.execute("INSERT INTO tokenpay_pending(account,nonce,data,expires) VALUES(?,?,?,?)",
                  (account, hashlib.sha256(nonce.encode()).hexdigest(), json.dumps(data, ensure_ascii=False), time.time() + PENDING_TTL))
    params = {"callback_url": f"{origin}/api/tokenpay/callback/{nonce}", "code_challenge": challenge,
              "code_challenge_method": "S256", "app_url": td.APP_URL, "key_name": key_name, "expiration": expiration}
    if limit is not None:
        params.update(limit=f"{limit:.2f}", quota_period=period)
    return ok(url=f"{td.TD_SITE}/auth?{urlencode(params)}", expires_in=PENDING_TTL)


def _page(body, status=200):
    return (f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f'<title>TeamAgent · TokenPay</title><body style="font:16px/1.7 system-ui;margin:15vh auto;max-width:520px;padding:0 20px">{body}</body></html>',
            status, {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"})


def _done(data, status):
    if data["return_to"] == "studio":
        return _page(f"<p>{escape(NEXT[status])}</p><p>请回到 TeamAgent 桌面端继续，可以关闭此页面。</p>")
    return redirect(f"{data['origin']}/app?{urlencode({'tokenpay': status})}#tokenpay", code=302)


@bp.route("/api/tokenpay/callback/<nonce>", methods=["GET", "POST"])
def callback(nonce):
    if not re.fullmatch(r"[a-f0-9]{32}", nonce):
        return fail("授权链接无效", 404)
    digest = hashlib.sha256(nonce.encode()).hexdigest()
    with _registry() as c:
        r = c.execute("SELECT p.account,p.data,p.expires,a.username FROM tokenpay_pending p JOIN accounts a ON a.id=p.account WHERE p.nonce=?",
                      (digest,)).fetchone()
    if not r:
        return fail("授权链接无效或已使用，请回到 TeamAgent 重新连接", 404)
    account, data = int(r["account"]), json.loads(r["data"])
    code = str(request.values.get("code") or "")[:512]
    status = "expired" if r["expires"] < time.time() else "denied" if request.args.get("error") else "" if code else "failed"
    if not status and request.method == "GET":
        import accounts
        me = accounts.current_account()
        if not me or me["id"] != account:
            return _page(f'<h1 style="font-size:22px">确认连接的账号</h1><p>你在 TokenDance 的余额将授权给 TeamAgent 账号 '
                         f'<b>{escape(r["username"])}</b> 使用。</p><p>只有这是你本人的账号时才继续；如果链接是别人发给你的，请关闭此页面。</p>'
                         f'<form method="post"><input type="hidden" name="code" value="{escape(code, quote=True)}">'
                         f'<button style="font:inherit;padding:8px 18px">是我本人的账号，继续</button></form>')
    with _registry(True) as c:   # 授权码只能用一次：无论成败都作废本次 verifier
        if c.execute("DELETE FROM tokenpay_pending WHERE account=? AND nonce=?", (account, digest)).rowcount != 1:
            return fail("授权链接已使用，请回到 TeamAgent 重新连接", 404)
    return _done(data, status or _connect(account, data, code))


def _connect(account, data, code):
    try:
        key = str(td._post_json(td.EXCHANGE_URL, {"code": code, "code_verifier": data["verifier"], "code_challenge_method": "S256"}).get("key") or "")
    except (OSError, ValueError, urllib.error.URLError):
        key = ""
    if not key:
        log.warning("TokenPay code exchange failed for account %s", account)
        return "failed"
    models = td.chat_models()
    default = td.pick_default(models, store.platform_conf().get("default_model") or "")
    now = time.time()
    meta = {"key_name": data["key_name"], "limit": data["limit"], "quota_period": data["quota_period"]}
    body = dict(meta, account=account, upstream_url=td.GATEWAY, upstream_key=key, provider="tokenpay", connected_at=now, models=models)
    if default:
        body["default_model"] = default
    try:
        td._relay("/admin/account-config", body)
    except Exception:  # noqa: BLE001 - 中转未确认保存时不能标记为已连接
        log.exception("TokenPay key was not saved by relay for account %s", account)
        return "failed"
    meta["default_model"] = default
    with _registry(True) as c:
        c.execute("DELETE FROM tokenpay_accounts WHERE account=?", (account,))
        c.execute("INSERT INTO tokenpay_accounts(account,data,connected_at,reconcile_day) VALUES(?,?,?,?)",
                  (account, json.dumps(meta, ensure_ascii=False), now, ""))
    return "connected"


@_alias("status", ["GET"])
@account_api
def status(account):
    import wallet
    out = {"available": True, "connected": False, "credit": wallet.credit(account)}
    saved = _load(account)
    if not saved:
        return ok(**out)
    try:
        info = td._relay(f"/admin/team-tokendance?account={account}")
    except Exception:  # noqa: BLE001
        info = {"connected": True, "error": "暂时无法读取 TokenPay 余额"}
    if not info.get("connected"):
        info = {"error": "授权信息已丢失，请重新连接 TokenPay"}
    return ok(**out | {"connected": True, "default_model": saved.get("default_model") or ""},
              **{k: info.get(k, saved.get(k)) for k in ("key_name", "key_tail", "limit", "quota_period", "connected_at", "balance", "used", "error", "action")})


@_alias("topup", ["POST"])
@account_api
def topup(account):
    try:
        amount = int((request.get_json(silent=True) or {}).get("amount") or 0)
    except (TypeError, ValueError):
        return fail("充值金额须为整数元")
    if not 1 <= amount <= 100000:
        return fail("充值金额须在 1 至 100,000 元之间")
    if not _load(account):
        return fail("请先连接 TokenPay", 409)
    try:
        r = td._relay("/admin/team-tokendance/topup", {"account": account, "amount": amount})
    except Exception:  # noqa: BLE001
        log.exception("TokenPay topup failed")
        return fail("暂时无法打开充值页面，请稍后重试；如果一直失败，请联系网站管理员", 502)
    if not r.get("payment_url"):
        return fail(r.get("error") or "创建充值会话失败", 502)
    return ok(payment_url=r["payment_url"], session_id=r.get("id"), expired_at=r.get("expired_at"))


def forget(account):
    """清除本人的授权 Key。中转确认后才删除状态。"""
    if _load(account):
        try:
            td._relay("/admin/account-config", {"account": account, "clear": True})
        except Exception:  # noqa: BLE001
            log.exception("TokenPay key removal failed for account %s", account)
            return False
    with _registry(True) as c:
        c.execute("DELETE FROM tokenpay_accounts WHERE account=?", (account,))
        c.execute("DELETE FROM tokenpay_pending WHERE account=?", (account,))
    return True


@bp.post("/api/tokenpay/disconnect")
@account_api
def disconnect(account):
    if not forget(account):
        return fail("模型服务暂未确认断开，请稍后重试", 502)
    return ok(connected=False)


# ---------------- 按实际扣费对账 ----------------
def reconcile_account(account, teams=None):
    """把本人 TokenPay 调用中尚未定价的账目，按 TokenDance 实际扣费回填。返回 (条数, 金额)。"""
    import accounts
    if teams is None:
        with _registry() as c:
            teams = [r["team"] for r in c.execute("SELECT team FROM memberships WHERE account=?", (account,)).fetchall()]
    pending = []
    for tid in teams:
        if tid == "legacy" or not accounts.team_alive(tid):
            continue
        with store.team_scope(tid):
            for r in store.rows("SELECT id,ts,in_tok,out_tok FROM usage WHERE payer=? AND ts>? AND billing_status IN ('unpriced','estimated')",
                                (f"personal:{account}", time.time() - 7 * 86400)):
                pending.append(dict(r, id=(tid, r["id"])))
    if not pending:
        return 0, 0.0
    info = td._relay(f"/admin/team-tokendance/usage?account={account}")
    count, total = 0, 0.0
    for (tid, rid), it in td.match_usage(pending, [x for x in info.get("items") or [] if x.get("is_success", True)]):
        cost = round(int(it.get("cost") or 0) / 1_000_000, 6)
        with store.team_scope(tid), store.tx() as db:
            count += db.execute("UPDATE usage SET cost=?,billing_status='tokendance',breakdown=? WHERE id=? AND billing_status IN ('unpriced','estimated')",
                                (cost, json.dumps({"tokendance_trace": it.get("trace_id", ""), "tokendance_record": it["id"],
                                                   "cached_tokens": it.get("cached_tokens", 0)}), rid)).rowcount
        total += cost
    return count, total


def _connected_in(tid):
    with _registry() as c:
        return [(int(r["account"]), r["reconcile_day"] or "") for r in c.execute(
            "SELECT t.account,t.reconcile_day FROM tokenpay_accounts t JOIN memberships m ON m.account=t.account WHERE m.team=?", (tid,)).fetchall()]


def reconcile_team(tid):
    done = [reconcile_account(account, [tid]) for account, _ in _connected_in(tid)]
    return sum(n for n, _ in done), sum(c for _, c in done)


def daily(tid, now=None):
    """每个账号每天自动对账一次；多进程、多团队同时巡检也只执行一次。"""
    if tid == "legacy":
        return
    day = time.strftime("%Y-%m-%d", time.localtime(now or time.time()))
    for account, last in _connected_in(tid):
        if last == day:
            continue
        with _registry(True) as c:
            if c.execute("UPDATE tokenpay_accounts SET reconcile_day=? WHERE account=? AND reconcile_day!=?", (day, account, day)).rowcount != 1:
                continue
        try:
            reconcile_account(account)
        except Exception:  # noqa: BLE001 - 对账失败不影响使用，明天再试
            log.exception("TokenPay reconcile failed for account %s", account)
