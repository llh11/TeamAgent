"""TokenDance（词元跳动）接入：团队用自己的 TokenDance 账户支付模型费用。

流程（S256 PKCE，见 https://tokendance.space/docs/api-key-oauth.md）：
1. 团队管理员在设置里点「连接 TokenDance」，Hub 生成 code_verifier（只保存在服务端，10 分钟有效）并返回授权链接；
2. 用户在 TokenDance 确认授权后回到 /api/tokendance/callback/<团队>/<nonce>，Hub 用授权码和 verifier 换取 API Key；
3. Key 只交给 relay 保存为团队自带上游（Hub 不落盘），模型调用由 TokenDance 从团队账户余额扣费；
4. 「结算待定价调用」时按 TokenDance 调用记录的实际扣费回填尚未定价的账目。
"""
import base64
import hashlib
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.request
from urllib.parse import urlencode, urlsplit

import netguard
import store
from auth import fail, member_required, ok
from flask import Blueprint, g, redirect, request

bp = Blueprint("tokendance", __name__)

TD_SITE = "https://tokendance.space"
GATEWAY = TD_SITE + "/gateway/v1"
EXCHANGE_URL = TD_SITE + "/portal/api/v1/auth/keys"
MODELS_URL = GATEWAY + "/models"
APP_URL = os.environ.get("TEAMAGENT_APP_URL", "https://www.teamagents.top").strip() or "https://www.teamagents.top"
PRIMARY = "https://www.teamagents.top"
PENDING_KEY = "tokendance_pending"
PENDING_TTL = 600
RETURN_TO = ("settings", "onboarding", "studio")
_STUDIO_NEXT = {"connected": "已连接 TokenDance。请回到 TeamAgent 桌面端，点「我已完成授权」进入团队工作台。",
                "denied": "已取消授权。请回到 TeamAgent 桌面端重新点「连接 TokenDance」。",
                "expired": "授权已超过 10 分钟。请回到 TeamAgent 桌面端重新点「连接 TokenDance」。",
                "failed": "没有完成连接。请回到 TeamAgent 桌面端重试。"}
QUOTA_PERIODS = ("total", "day", "week", "month")
EXPIRATIONS = ("1-hour", "1-day", "7-days", "30-days", "90-days", "180-days", "1-year", "never")
PREFERRED_DEFAULTS = ("deepseek-flash-latest", "deepseek-v4-pro", "glm-5", "kimi-k2.5", "qwen3.5-plus")
_ALLOWED_HOSTS = re.compile(r"(^|\.)(teamagents\.top|teamworkagent\.top)$")
_STATUS = {"connected": "已连接 TokenDance", "denied": "已取消 TokenDance 授权", "expired": "授权已过期，请重新连接",
           "failed": "连接 TokenDance 失败，请重试"}


def _b64url(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def new_pkce():
    """返回 (code_verifier, code_challenge)。verifier 为 64 个 URL 安全字符，满足 43–128 位要求。"""
    verifier = _b64url(secrets.token_bytes(48))
    return verifier, _b64url(hashlib.sha256(verifier.encode()).digest())


def _origin():
    """回调与返回地址：优先服务端配置，其次当前访问的 TeamAgent 域名或本机回环地址，避免 Host 头注入。"""
    configured = (os.environ.get("HUB_PUBLIC_URL") or "").strip().rstrip("/")
    if configured:
        return configured
    parts = urlsplit(request.host_url)
    host = (parts.hostname or "").lower()
    if parts.scheme == "https" and _ALLOWED_HOSTS.search(host):
        return f"https://{parts.netloc}"
    if host in ("127.0.0.1", "localhost") and parts.scheme in ("http", "https"):
        return f"{parts.scheme}://{parts.netloc}"
    return PRIMARY


def _relay(path, body=None):
    import admin
    return admin.relay_call(path, body)


def _team_name():
    return str(store.conf().get("team_name") or store.conf().get("project_name") or "团队")[:40]


def _post_json(url, body, timeout=20):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "TeamAgent"})
    with netguard.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def _get_json(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "TeamAgent"})
    with netguard.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def chat_models():
    """TokenDance 公开模型目录中支持 OpenAI Chat Completions 的模型。失败时返回空列表（团队仍可手填）。"""
    try:
        data = _get_json(MODELS_URL)
    except (OSError, ValueError, urllib.error.URLError):
        return []
    items = data.get("data") if isinstance(data, dict) else None
    return [str(m["id"]) for m in items or [] if isinstance(m, dict) and m.get("id")
            and "openai:chat-completions" in (m.get("supported_protocols") or [])]


def pick_default(models, current):
    if current in models:
        return current
    for name in PREFERRED_DEFAULTS:
        if name in models:
            return name
    return models[0] if models else current


def _done(origin, status, return_to="settings"):
    """回到发起连接的地方：建团队向导回到向导（成功进完成页，失败回第二步并说明原因），设置页回到设置页。"""
    if return_to == "studio":
        from html import escape
        text = escape(_STUDIO_NEXT.get(status, _STUDIO_NEXT["failed"]))
        page = (f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>TeamAgent · TokenDance</title>'
                f'<body style="font:16px system-ui;margin:15vh auto;max-width:520px;padding:0 20px"><p>{text}</p><p>可以关闭此页面。</p></body></html>')
        return page, 200, {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"}
    if return_to == "onboarding":
        return redirect(f"{origin}/app?{urlencode({'tokendance': status, 'return_to': 'onboarding'})}#team-setup", code=302)
    return redirect(f"{origin}/app?{urlencode({'tokendance': status})}#team-settings/model", code=302)


@bp.post("/api/tokendance/authorize")
@member_required(admin=True)
def authorize():
    team = store.team_id()
    if team == "legacy":
        return fail("令牌团队使用平台模型服务，请在账号创建的团队中连接 TokenDance")
    d = request.get_json(silent=True) or {}
    period = str(d.get("quota_period") or "month")
    expiration = str(d.get("expiration") or "never")
    return_to = str(d.get("return_to") or "settings")
    if period not in QUOTA_PERIODS or expiration not in EXPIRATIONS:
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
    verifier, challenge = new_pkce()
    nonce = secrets.token_hex(16)
    origin = _origin()
    key_name = f"TeamAgent·{_team_name()}·{team[:6]}"
    with store.project_scope("default"):
        store.set_cfg(PENDING_KEY, {"nonce": hashlib.sha256(nonce.encode()).hexdigest(), "verifier": verifier,
                                    "member": g.me["id"], "expires": time.time() + PENDING_TTL, "origin": origin,
                                    "key_name": key_name, "limit": limit, "quota_period": period,
                                    "return_to": return_to})
    params = {"callback_url": f"{origin}/api/tokendance/callback/{team}/{nonce}", "code_challenge": challenge,
              "code_challenge_method": "S256", "key_name": key_name, "expiration": expiration, "app_url": APP_URL}
    if limit is not None:
        params.update(limit=f"{limit:.2f}", quota_period=period)
    return ok(url=f"{TD_SITE}/auth?{urlencode(params)}", expires_in=PENDING_TTL)


@bp.get("/api/tokendance/callback/<team>/<nonce>")
def callback(team, nonce):
    if not re.fullmatch(r"[a-f0-9]{32}", team) or not re.fullmatch(r"[a-f0-9]{32}", nonce):
        return fail("授权链接无效", 404)
    from accounts import team_alive
    if not team_alive(team):
        return fail("授权链接无效", 404)
    with store.team_scope(team):
        pending = store.read_project_setting(PENDING_KEY) or {}
        expected = pending.get("nonce") or ""
        if not expected or not secrets.compare_digest(expected, hashlib.sha256(nonce.encode()).hexdigest()):
            return fail("授权链接无效或已使用，请回到 TeamAgent 重新连接", 404)
        origin = pending.get("origin") or PRIMARY
        back = pending.get("return_to") if pending.get("return_to") in RETURN_TO else "settings"
        store.set_cfg(PENDING_KEY, {})           # 授权码只能用一次：无论成败都作废本次 verifier
        if pending.get("expires", 0) < time.time():
            return _done(origin, "expired", back)
        if request.args.get("error"):
            return _done(origin, "denied", back)
        code = str(request.args.get("code") or "")[:512]
        if not code:
            return _done(origin, "failed", back)
        try:
            key = str(_post_json(EXCHANGE_URL, {"code": code, "code_verifier": pending["verifier"],
                                                "code_challenge_method": "S256"}).get("key") or "")
        except (OSError, ValueError, urllib.error.URLError):
            key = ""
        if not key:
            store.event(pending.get("member"), "settings", "连接 TokenDance 失败：授权码换取 API Key 未成功")
            return _done(origin, "failed", back)
        models = chat_models()
        cfg = store.conf()
        default = pick_default(models, cfg.get("default_model") or "")
        planner = pick_default(models, cfg.get("planner_model") or "")
        body = {"team": team, "upstream_url": GATEWAY, "upstream_key": key, "provider": "tokendance",
                "key_name": pending.get("key_name", ""), "limit": pending.get("limit"),
                "quota_period": pending.get("quota_period", "month"), "connected_at": time.time()}
        if models:
            body.update(models=models, default_model=default)
        try:
            _relay("/admin/team-config", body)
        except Exception:  # noqa: BLE001 - relay 未确认时不能标记为已连接
            store.event(pending.get("member"), "settings", "连接 TokenDance 失败：模型服务未确认保存")
            return _done(origin, "failed", back)
        store.set_cfg("own_upstream", True)
        import model_account
        model_account.set_state("connected")
        if models:
            store.set_cfg("default_model", default)
            store.set_cfg("planner_model", planner)
        store.event(pending.get("member"), "settings", "团队模型改为通过 TokenDance 计费")
        return _done(origin, "connected", back)


@bp.get("/api/tokendance/status")
@member_required(admin=True)
def status():
    team = store.team_id()
    if team == "legacy":
        return ok(available=False, connected=False)
    try:
        info = _relay("/admin/team-tokendance?team=" + team)
    except Exception:  # noqa: BLE001
        return ok(available=True, connected=False, error="暂时无法读取 TokenDance 状态")
    import radar
    radar._record_tokendance(info)   # 余额与错误记到团队配置，费用规则离线读取
    if info.get("error"):   # 余额不足或需要重新授权：交给主动式 AI 评估
        import proactive
        proactive.mark_dirty()
    return ok(available=True, default_model=store.conf().get("default_model") or "",
              **{k: info.get(k) for k in ("connected", "key_name", "key_tail", "limit", "quota_period",
                                          "connected_at", "balance", "credits", "used", "error")})


@bp.post("/api/tokendance/topup")
@member_required(admin=True)
def topup():
    team = store.team_id()
    d = request.get_json(silent=True) or {}
    try:
        amount = int(d.get("amount") or 0)
    except (TypeError, ValueError):
        return fail("充值金额须为整数元")
    if team == "legacy" or not 1 <= amount <= 100000:
        return fail("充值金额须在 1 至 100,000 元之间")
    try:
        r = _relay("/admin/team-tokendance/topup", {"team": team, "amount": amount})
    except Exception:  # noqa: BLE001
        __import__('logging').getLogger(__name__).exception("TokenDance topup failed")
        return fail("暂时无法打开充值页面，请稍后重试；如果一直失败，请联系网站管理员", 502)
    if not r.get("payment_url"):
        return fail(r.get("error") or "创建充值会话失败", 502)
    store.event(g.me["id"], "budget", f"发起 TokenDance 充值 {amount} 元")
    return ok(payment_url=r["payment_url"], session_id=r.get("id"), expired_at=r.get("expired_at"))


def match_usage(rows, items, window=300):
    """把 TokenDance 调用记录一对一匹配到本地账目：输入、输出 token 完全相同且时间相差不超过 window 秒。

    rows: 本地账目 dict(id, ts, in_tok, out_tok)；items: TokenDance 记录 dict(id, created_ts, input_tokens, output_tokens, cost)。
    返回 [(row_id, item)]。每条记录最多使用一次，按时间最接近优先。
    """
    from datetime import datetime
    used, out = set(), []
    parsed = []
    for it in items:
        ts = it.get("created_ts")
        if ts is None:
            try:
                ts = datetime.fromisoformat(str(it.get("created_at", "")).replace("Z", "+00:00")).timestamp()  # noqa: FURB162 - 兼容 Python 3.10
            except ValueError:
                continue
        parsed.append((float(ts), it))
    for row in sorted(rows, key=lambda r: r["ts"]):
        best = None
        for ts, it in parsed:
            if it["id"] in used or int(it.get("input_tokens") or -1) != int(row["in_tok"] or 0) \
                    or int(it.get("output_tokens") or -1) != int(row["out_tok"] or 0):
                continue
            gap = abs(ts - row["ts"])
            if gap <= window and (best is None or gap < best[0]):
                best = (gap, it)
        if best:
            used.add(best[1]["id"])
            out.append((row["id"], best[1]))
    return out


def reconcile():
    """按 TokenDance 实际扣费结算本团队尚未定价的账目。不改写已按价格表结算的记录。返回 (条数, 金额)。"""
    team = store.team_id()
    if team == "legacy":
        return 0, 0.0
    since = time.time() - 7 * 86400
    rows = store.rows("SELECT id,ts,member_id,in_tok,out_tok FROM usage WHERE upstream='own' AND ts>? "
                      "AND billing_status IN ('unpriced','estimated')", (since,))
    if not rows:
        return 0, 0.0
    info = _relay("/admin/team-tokendance/usage?team=" + team)
    if not info.get("connected"):
        return 0, 0.0
    pairs = match_usage(rows, [it for it in info.get("items") or [] if it.get("is_success", True)])
    by_id = {r["id"]: r for r in rows}
    total, settled = 0.0, 0
    with store.tx() as db:
        for rid, it in pairs:
            cost = round(int(it.get("cost") or 0) / 1_000_000, 6)
            cur = db.execute("SELECT cost, billing_status FROM usage WHERE id=?", (rid,)).fetchone()
            if not cur or cur["billing_status"] not in ("unpriced", "estimated"):
                continue
            settled += 1
            prev_cost = float(cur["cost"] or 0) if cur["billing_status"] == "estimated" else 0.0
            delta = round(cost - prev_cost, 6)
            db.execute("UPDATE usage SET cost=?,billing_status='tokendance',breakdown=? WHERE id=?",
                       (cost, json.dumps({"tokendance_trace": it.get("trace_id", ""), "tokendance_record": it["id"],
                                          "cached_tokens": it.get("cached_tokens", 0)}), rid))
            if delta:
                db.execute("UPDATE members SET spent_cny=spent_cny+? WHERE id=?", (delta, by_id[rid]["member_id"]))
            total += cost
    return settled, total


def status_text(code):
    return _STATUS.get(code, "")
