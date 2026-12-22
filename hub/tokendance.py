"""TokenDance（词元跳动）公共部分：PKCE、授权码兑换、模型目录、按实际扣费对账。

个人授权（TokenPay）在 tokenpay.py。团队级授权已停用；reconcile() 只为历史账目和未绑定账号的成员保留。
APP_URL 是观猹分配给 TeamAgent 的应用地址，用于调用归因和分润，必须逐字一致，不能换成官网域名。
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
from urllib.parse import urlsplit

import netguard
import store
from flask import request

TD_SITE = "https://tokendance.space"
GATEWAY = TD_SITE + "/gateway/v1"
EXCHANGE_URL = TD_SITE + "/portal/api/v1/auth/keys"
MODELS_URL = GATEWAY + "/models"
APP_URL = "https://tokendance.space/apps/01MAEPB1TKVD0SVZE0C3K73PMS"
PRIMARY = "https://www.teamagents.top"
QUOTA_PERIODS = ("total", "day", "week", "month")
EXPIRATIONS = ("1-hour", "1-day", "7-days", "30-days", "90-days", "180-days", "1-year", "never")
PREFERRED_DEFAULTS = ("deepseek-flash-latest", "deepseek-v4-pro", "glm-5", "kimi-k2.5", "qwen3.5-plus")
_ALLOWED_HOSTS = re.compile(r"(^|\.)(teamagents\.top|teamworkagent\.top)$")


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
    rows = store.rows("SELECT id,ts,member_id,in_tok,out_tok FROM usage WHERE upstream='own' AND payer IS NULL AND ts>? "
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
