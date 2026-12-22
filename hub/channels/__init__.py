"""外部渠道（一）：飞书、钉钉、企业微信群机器人（第 15 步）。

统一接口 send(channel, message)：channel 是一条机器人配置，message = {title, points, evidence, link, severity}。
- 配置在「团队设置 → 提醒 → 群机器人」，只有所有者和管理员能添加、查看、测试和删除。
- Webhook 地址与签名密钥按密钥处理：只写不读，接口只返回末四位；日志与错误信息里只出现机器人编号，
  字段名 webhook / bot_secret 已加入 member_mcp.PRIVATE_FIELDS 脱敏清单。
- 出站：只允许三家官方域名（https），经 netguard 解析并固定目标 IP、拒绝内网地址，不跟随重定向。
- 可靠性：消息先写入 channel_outbox 队列，由巡检线程投递；失败按指数退避重试 3 次（30 秒、60 秒、120 秒）；
  机器人连续失败 5 次自动停用，并在站内通知管理员。每个机器人每小时最多 20 条，超出部分合并成一条汇总。
- 内容只有摘要与“在 TeamAgent 中处理”链接（指向提醒详情，打开需要登录）；不含代码、附件正文、对话原文、令牌或密钥，
  也不放任何可以直接执行写操作的链接。
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
import uuid
from urllib.parse import urlsplit

from flask import Blueprint, g, request

import netguard
import notify
import store
from auth import fail, member_required, ok

from . import dingtalk, feishu, wecom

log = logging.getLogger(__name__)
bp = Blueprint("channels", __name__)
ADAPTERS = {"feishu": feishu, "dingtalk": dingtalk, "wecom": wecom}
NAMES = {"feishu": "飞书", "dingtalk": "钉钉", "wecom": "企业微信"}
RETRY_DELAYS = (30, 60, 120)      # 失败后的第 1、2、3 次重试
DISABLE_AFTER = 5                 # 连续失败次数
HOURLY_LIMIT = 20
TYPE_CHOICES = {"brief": "简报", "high": "所有高风险"}
notify.register_type("channel_disabled", "群机器人已停用", "{n} 个群机器人已停用")


def public_origin():
    return (os.environ.get("HUB_PUBLIC_URL") or "").strip().rstrip("/") or "https://www.teamagents.top"


def tail(value):
    value = str(value or "")
    return ("…" + value[-4:]) if value else ""


def validate_webhook(kind, url):
    """只允许对应厂商的官方域名与路径（https，无端口、无账号），再经 netguard 校验不指向内网。"""
    mod = ADAPTERS.get(kind)
    if not mod:
        raise ValueError("机器人类型只能是飞书、钉钉或企业微信")
    url = str(url or "").strip()
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise ValueError("Webhook 地址格式不正确，请从群机器人设置里完整复制") from None
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or host not in mod.HOSTS or port not in (None, 443) or parts.username or parts.password:
        raise ValueError(f"{NAMES[kind]}机器人的 Webhook 地址必须以 https://{mod.HOSTS[0]} 开头，请从群机器人设置里完整复制")
    if not parts.path.startswith(mod.PATH_PREFIX) or len(url) > 600:
        raise ValueError(f"这不是{NAMES[kind]}群机器人的 Webhook 地址，请从群机器人设置里完整复制")
    if kind == "dingtalk" and "access_token=" not in (parts.query or ""):
        raise ValueError("钉钉机器人的 Webhook 地址缺少 access_token，请完整复制")
    netguard.check(url)   # 拒绝解析到本机或内网的地址
    return url


def detect_kind(url):
    """按 Webhook 地址的域名识别平台，用户不需要自己选对类型。"""
    try:
        host = (urlsplit(str(url or "").strip()).hostname or "").lower()
    except ValueError:
        return ""
    return next((k for k, mod in ADAPTERS.items() if host in mod.HOSTS), "")


def explain_failure(kind, detail, has_secret):
    """把平台错误码换成用户能照做的说明。返回 (说明, 是否需要填写签名密钥)。"""
    code = (re.search(r"错误 (\d+)", detail or "") or [None, ""])[1]
    sign_error = (kind == "feishu" and code == "19021") or (kind == "dingtalk" and code == "310000")
    if sign_error and not has_secret:
        return f"这个{NAMES[kind]}机器人开启了安全校验，请把机器人设置里的签名密钥也粘贴进来。", True
    if sign_error:
        return "签名密钥不对，请从机器人设置里重新复制。", True
    if code in ("19001", "300001", "93000", "300005"):
        return "这个链接已失效，请到群里重新复制机器人的链接。", False
    return f"没有发送成功，还没有连接。{detail}", False


def _scrub(text, ch):
    """错误信息里去掉 Webhook 地址、密钥及地址中的凭据片段。"""
    text = str(text or "")[:300]
    for s in (ch.get("webhook"), ch.get("secret")):
        if s:
            text = text.replace(s, "***")
    return re.sub(r"(access_token|key|hook/)[=]?[A-Za-z0-9_\-]{6,}", r"\1***", text)


def _open(url, data, headers, timeout=10):
    """固定解析结果、禁止重定向的出站请求（netguard）。测试中替换为指向本地假服务器。"""
    req = urllib.request.Request(url, data=data, method="POST", headers=headers)
    with netguard.urlopen(req, timeout) as r:
        return r.status, r.read(65536)


def send(channel, message, now=None):
    """发送一条消息。返回 (成功?, 说明)。说明里不含地址和密钥。"""
    now = float(now if now is not None else time.time())
    mod = ADAPTERS[channel["kind"]]
    try:
        url = validate_webhook(channel["kind"], channel["webhook"])
        url, body = mod.build(url, channel.get("secret") or "", message, now)
        status, raw = _open(url, json.dumps(body, ensure_ascii=False).encode(), {"Content-Type": "application/json"})
        resp = json.loads(raw or b"{}")
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}" + ("（不跟随重定向）" if 300 <= e.code < 400 else "")
    except ValueError as e:
        return False, _scrub(e, channel)
    except Exception as e:  # noqa: BLE001  网络错误：只记类型
        return False, f"网络错误（{type(e).__name__}）"
    if status != 200 or not mod.succeeded(resp):
        code = resp.get("code", resp.get("errcode")) if isinstance(resp, dict) else ""
        return False, _scrub(f"对方返回错误 {code}：{(resp or {}).get('msg') or (resp or {}).get('errmsg') or ''}", channel)
    return True, "已送达"


# ---------------- 消息 ----------------
def message_for_signal(s, sid):
    import radar  # noqa: F401  确保规则的提醒类型已登记
    from types import SimpleNamespace
    title, body = notify._text(SimpleNamespace(type=s.type, evidence=s.evidence))
    return {"title": title, "points": [body] if body else [], "evidence": _evidence(s.evidence),
            "link": f"{public_origin()}/app#signal-{sid}", "severity": s.severity, "type": s.type}


def _evidence(ev):
    keys = (("task_id", "任务 #{}"), ("contract_id", "约定 #{}"), ("elapsed_min", "已进行 {} 分钟"), ("need_min", "关键路径还需 {} 分钟"))
    return "；".join(fmt.format(ev[k]) for k, fmt in keys if ev.get(k) is not None)[:200]


def message_for_brief(bid, title, data):
    top = [f"{x['title']}" for x in (data.get("top") or [])[:3]]
    c = data.get("cost") or {}
    points = [f"完成 {data['done']['count']} 个任务，风险 {data['risk_count']} 条"] + top + [f"本期花费 {c.get('spent', 0)} 元"]
    return {"title": title, "points": points, "evidence": "", "link": f"{public_origin()}/app#brief-{bid}", "severity": "info", "type": "brief"}


def _wants(ch, mtype, severity):
    types = set(json.loads(ch["types"] or "[]"))
    return mtype in types or (severity == "high" and "high" in types)


def _bots():
    with store.project_scope("default"):
        return store.rows("SELECT * FROM channel_bots WHERE enabled=1 ORDER BY id")


def enqueue(message, now=None):
    """按配置把消息放进每个匹配机器人的队列；超过每小时上限的先挂起，稍后合并成一条汇总。"""
    now = float(now if now is not None else time.time())
    n = 0
    for ch in _bots():
        if not _wants(ch, message["type"], message.get("severity")):
            continue
        with store.project_scope("default"):
            used = int(store.row("SELECT COUNT(*) AS n FROM channel_outbox WHERE bot_id=? AND state IN ('queued','sending','sent') "
                                 "AND created_at>?", (ch["id"], now - 3600))["n"])
            state = "queued" if used < HOURLY_LIMIT else "held"
            store.run("INSERT INTO channel_outbox(bot_id,message,state,attempts,next_at,created_at) VALUES(?,?,?,?,?,?)",
                      (ch["id"], json.dumps(message, ensure_ascii=False), state, 0, now, now))
        n += 1
    return n


def dispatch_signals(project, created, now=None):
    for sid, s in created:
        enqueue(message_for_signal(s, sid), now)


def _disable(ch, now, reason):
    with store.project_scope("default"):
        store.run("UPDATE channel_bots SET enabled=0,disabled_reason=? WHERE id=?", (reason, ch["id"]))
        store.run("UPDATE channel_outbox SET state='dropped' WHERE bot_id=? AND state IN ('queued','held')", (ch["id"],))
        title = f"群机器人「{ch['name']}」已停用"
        body = f"连续 {DISABLE_AFTER} 次发送失败（最近一次：{reason}）。请到团队设置 → 提醒 → 群机器人检查地址与密钥后重新启用。"
        for member in notify._recipients(["admin"]):
            store.run("INSERT INTO notifications(member_id,project,signal_id,type,severity,title,body,link,items,n_items,"
                      "created_at,deliver_at,channel_status,digest,day) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,0,'')",
                      (member, "default", None, "channel_disabled", "warn", title, body, "/app#team-settings/notify",
                       json.dumps([{"title": title, "body": body, "link": "/app#team-settings/notify"}], ensure_ascii=False), 1, now, now,
                       json.dumps({"site": "delivered", "desktop": "pending"})))
    log.warning("Channel bot %s disabled after repeated failures", ch["id"])


def _record(ch, ok_, detail, now):
    with store.project_scope("default"):
        if ok_:
            store.run("UPDATE channel_bots SET fail_count=0,last_status='ok',last_detail=?,last_at=? WHERE id=?", (detail, now, ch["id"]))
            return False
        store.run("UPDATE channel_bots SET fail_count=fail_count+1,last_status='failed',last_detail=?,last_at=? WHERE id=?",
                  (detail, now, ch["id"]))
        fails = int(store.row("SELECT fail_count FROM channel_bots WHERE id=?", (ch["id"],))["fail_count"])
    if fails >= DISABLE_AFTER:
        _disable(ch, now, detail)
        return True
    return False


def _merge_held(ch, now):
    """上一小时的配额有空余时，把挂起的消息合并成一条汇总放入队列。"""
    with store.project_scope("default"):
        held = store.rows("SELECT id,message FROM channel_outbox WHERE bot_id=? AND state='held' ORDER BY id", (ch["id"],))
        if not held:
            return
        used = int(store.row("SELECT COUNT(*) AS n FROM channel_outbox WHERE bot_id=? AND state IN ('queued','sending','sent') "
                             "AND created_at>?", (ch["id"], now - 3600))["n"])
        if used >= HOURLY_LIMIT:
            return
        titles = [json.loads(h["message"])["title"] for h in held]
        msg = {"title": f"提醒汇总：另有 {len(held)} 条提醒", "points": titles[:10] + ([f"……共 {len(held)} 条"] if len(held) > 10 else []),
               "evidence": "超过每小时发送上限的提醒已合并", "link": f"{public_origin()}/app", "severity": "info", "type": "digest"}
        store.run(f"UPDATE channel_outbox SET state='merged' WHERE id IN ({','.join(str(int(h['id'])) for h in held)})")
        store.run("INSERT INTO channel_outbox(bot_id,message,state,attempts,next_at,created_at) VALUES(?,?,?,?,?,?)",
                  (ch["id"], json.dumps(msg, ensure_ascii=False), "queued", 0, now, now))


def tick(now=None):
    """巡检线程每轮调用：投递到期的队列消息。抢占用 owner 字段，多进程不会重复发送。返回本轮发送结果。"""
    now = float(now if now is not None else time.time())
    out = []
    for ch in _bots():
        _merge_held(ch, now)
    with store.project_scope("default"):
        due = store.rows("SELECT o.id FROM channel_outbox o JOIN channel_bots b ON b.id=o.bot_id "
                         "WHERE o.state='queued' AND o.next_at<=? AND b.enabled=1 ORDER BY o.id LIMIT 50", (now,))
    for row in due:
        token = uuid.uuid4().hex
        with store.project_scope("default"):
            store.run("UPDATE channel_outbox SET state='sending',owner=? WHERE id=? AND state='queued'", (token, row["id"]))
            item = store.row("SELECT * FROM channel_outbox WHERE id=?", (row["id"],))
            ch = store.row("SELECT * FROM channel_bots WHERE id=?", (item["bot_id"],)) if item else None
        if not item or item["owner"] != token or not ch or not ch["enabled"]:
            continue
        ok_, detail = send(ch, json.loads(item["message"]), now)
        attempts = int(item["attempts"]) + 1
        with store.project_scope("default"):
            if ok_:
                store.run("UPDATE channel_outbox SET state='sent',attempts=?,sent_at=?,detail=? WHERE id=?", (attempts, now, detail, item["id"]))
            elif attempts <= len(RETRY_DELAYS):
                store.run("UPDATE channel_outbox SET state='queued',owner=NULL,attempts=?,next_at=?,detail=? WHERE id=?",
                          (attempts, now + RETRY_DELAYS[attempts - 1], detail, item["id"]))
            else:
                store.run("UPDATE channel_outbox SET state='failed',attempts=?,detail=? WHERE id=?", (attempts, detail, item["id"]))
        _record(ch, ok_, detail, now)
        out.append((item["id"], ok_, detail))
    return out


# ---------------- 接口：只给所有者与管理员 ----------------
def _lead_required():
    import radar
    if not radar._is_lead():
        return fail("群机器人只有团队所有者和管理员可以配置", 403)
    return None


def _view(ch):
    return {"id": ch["id"], "kind": ch["kind"], "kind_name": NAMES.get(ch["kind"], ""), "name": ch["name"],
            "webhook_tail": tail(ch["webhook"]), "secret_tail": tail(ch["secret"]), "has_secret": bool(ch["secret"]),
            "types": json.loads(ch["types"] or "[]"), "enabled": bool(ch["enabled"]), "fail_count": ch["fail_count"],
            "last_status": ch["last_status"] or "", "last_detail": ch["last_detail"] or "", "last_at": ch["last_at"],
            "disabled_reason": ch["disabled_reason"] or ""}


def _type_choices():
    import radar  # noqa: F401
    out = dict(TYPE_CHOICES)
    out.update({k: v["label"] for k, v in notify.TYPES.items() if k not in ("brief", "channel_disabled", "digest")})
    return [{"key": k, "label": v} for k, v in out.items()]


def _clean_types(raw):
    allowed = {t["key"] for t in _type_choices()}
    if not isinstance(raw, list) or any(t not in allowed for t in raw):
        raise ValueError("推送类型无效")
    return sorted(set(raw))


@bp.get("/api/channels")
@member_required()
def listing():
    if (err := _lead_required()):
        return err
    with store.project_scope("default"):
        rows = store.rows("SELECT * FROM channel_bots ORDER BY id")
    return ok(items=[_view(r) for r in rows], kinds=[{"key": k, "label": v} for k, v in NAMES.items()], types=_type_choices())


@bp.post("/api/channels")
@member_required()
def create():
    if (err := _lead_required()):
        return err
    d = request.get_json(silent=True) or {}
    kind = str(d.get("kind") or "") or detect_kind(d.get("webhook"))
    if not kind:
        return fail("没有识别出平台。请粘贴飞书、钉钉或企业微信群机器人的完整链接")
    name = str(d.get("name") or "").strip()[:40] or f"{NAMES.get(kind, '')}群机器人"
    try:
        url = validate_webhook(kind, d.get("webhook"))
        types = _clean_types(d.get("types", ["brief", "high"]))
    except ValueError as e:
        return fail(str(e))
    secret = str(d.get("secret") or "").strip()[:200]
    now = time.time()
    if d.get("verify") is True:   # 先往群里试发一条，送达后才保存
        sent, detail = send({"kind": kind, "webhook": url, "secret": secret}, _test_message(), now)
        if not sent:
            message, need_secret = explain_failure(kind, detail, bool(secret))
            return fail(message, need_secret=need_secret)
    with store.project_scope("default"):
        bid = store.run("INSERT INTO channel_bots(kind,name,webhook,secret,types,enabled,fail_count,created_by,created_at) "
                        "VALUES(?,?,?,?,?,1,0,?,?)", (kind, name, url, secret, json.dumps(types), g.me["id"], now))
        row = store.row("SELECT * FROM channel_bots WHERE id=?", (bid,))
    if d.get("verify") is True:
        _record(row, True, "已送达", now)
        row = _bot(bid)
    import humans
    humans.audit("channel.create", f"channel:{bid}", {"kind": kind, "name": name, "types": types})
    return ok(item=_view(row))


def _test_message():
    return {"title": "TeamAgent 已连接到本群", "points": ["之后的简报与风险提醒会发到这里。"],
            "evidence": "", "link": f"{public_origin()}/app#team-settings/notify", "severity": "info", "type": "test"}


def _bot(bid):
    with store.project_scope("default"):
        return store.row("SELECT * FROM channel_bots WHERE id=?", (bid,))


@bp.post("/api/channels/<int:bid>")
@member_required()
def update(bid):
    """修改名称、推送类型、启用状态；地址与密钥只能整体替换（只写不读）。"""
    if (err := _lead_required()):
        return err
    ch = _bot(bid)
    if not ch:
        return fail("没有找到这个机器人", 404)
    d = request.get_json(silent=True) or {}
    sets, args = [], []
    try:
        if "name" in d:
            sets.append("name=?"); args.append(str(d["name"] or "").strip()[:40] or ch["name"])
        if "types" in d:
            sets.append("types=?"); args.append(json.dumps(_clean_types(d["types"])))
        if d.get("webhook"):
            sets.append("webhook=?"); args.append(validate_webhook(ch["kind"], d["webhook"]))
        if "secret" in d and d["secret"] is not None:
            sets.append("secret=?"); args.append(str(d["secret"]).strip()[:200])
        if "enabled" in d:
            sets.append("enabled=?"); args.append(1 if d["enabled"] is True else 0)
            if d["enabled"] is True:
                sets.append("fail_count=0"); sets.append("disabled_reason=''")
    except ValueError as e:
        return fail(str(e))
    if sets:
        with store.project_scope("default"):
            store.run(f"UPDATE channel_bots SET {','.join(sets)} WHERE id=?", (*args, bid))
    import humans
    humans.audit("channel.update", f"channel:{bid}", {k: d[k] for k in ("name", "types", "enabled") if k in d} |
                 {k: "已替换" for k in ("webhook", "secret") if d.get(k)})
    return ok(item=_view(_bot(bid)))


@bp.post("/api/channels/<int:bid>/delete")
@member_required()
def delete(bid):
    if (err := _lead_required()):
        return err
    with store.project_scope("default"):
        store.run("DELETE FROM channel_bots WHERE id=?", (bid,))
        store.run("UPDATE channel_outbox SET state='dropped' WHERE bot_id=? AND state IN ('queued','held')", (bid,))
    import humans
    humans.audit("channel.delete", f"channel:{bid}", {})
    return ok()


@bp.post("/api/channels/<int:bid>/test")
@member_required()
def test(bid):
    """立即发送一条测试消息（不进队列），并记录最近一次结果。"""
    if (err := _lead_required()):
        return err
    ch = _bot(bid)
    if not ch:
        return fail("没有找到这个机器人", 404)
    now = time.time()
    ok_, detail = send(ch, _test_message(), now)
    _record(ch, ok_, detail, now)
    return ok(sent=ok_, detail=detail, item=_view(_bot(bid)))


@bp.get("/api/signals/<int:sid>/open")
@member_required()
def open_signal(sid):
    """外部消息里的“在 TeamAgent 中处理”：登录后按信号定位到原来的提醒。只有信号的接收人能打开。"""
    with store.project_scope("default"):
        r = store.row("SELECT audience,evidence FROM signals WHERE id=?", (sid,))
    if not r or g.me["id"] not in notify._recipients(json.loads(r["audience"] or "[]")):
        return fail("没有找到这条提醒，或你不是它的接收人", 404)
    return ok(link=(json.loads(r["evidence"] or "{}")).get("link") or "/app")
