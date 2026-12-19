"""主动式 AI · 负责人每日与每周简报（第 14 步）。

两步生成：
1. 规则先算出结构化数据（完成了什么、最需要处理的 3 件事、风险与依据、成员进展、费用），数字全部直接来自数据库；
2. 只把结构化摘要交给模型改写成段落（不含原始对话和代码），数字必须原样引用。
   模型不可用、额度不足、输出为空，或输出里出现结构化数据中没有的数字时，退回纯模板版本——不发空简报，也不发数字错误的简报。
- 模型调用走团队上游，用量记为“简报”（path=/brief）；每个团队每天最多生成 2 次（含手动“立即生成”）。
- 定时：每日默认 21:00，每周默认周日 20:00，可在团队设置 → 提醒中修改或关闭；briefs.period 唯一，多进程只生成一次。
- 接收人与查看：只有团队所有者和管理员；通过通知中心投递，类型“简报”，不计入每日推送上限。
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re
import time
import uuid
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from flask import Blueprint, request

import notify
import proactive
import store
from auth import fail, member_required, ok

log = logging.getLogger(__name__)
bp = Blueprint("brief", __name__)
DAILY_CAP = 2
DEFAULTS = {"daily": {"on": True, "at": "21:00"}, "weekly": {"on": True, "weekday": 6, "at": "20:00"}}   # weekday: 0=周一 … 6=周日
WEEKDAYS = "一二三四五六日"
KIND_NAMES = {"daily": "每日简报", "weekly": "每周简报"}
notify.register_type("brief", "简报", "{n} 份简报")
NUM = re.compile(r"\d+(?:\.\d+)?")


# ---------------- 设置 ----------------
def settings():
    with store.project_scope("default"):
        raw = store.conf().get("brief_schedule") or {}   # 不能用 brief：那是项目简介
    out = json.loads(json.dumps(DEFAULTS))
    if isinstance(raw, dict):
        for k in ("daily", "weekly"):
            if isinstance(raw.get(k), dict):
                out[k].update({x: raw[k][x] for x in out[k] if x in raw[k]})
    return out


def _tz():
    try:
        return ZoneInfo(notify.team_prefs().get("tz") or "Asia/Shanghai")
    except Exception:  # noqa: BLE001
        return ZoneInfo("Asia/Shanghai")


def _local(now):
    return dt.datetime.fromtimestamp(now, _tz())


def period(kind, now):
    """返回 (period 键, 统计起点时间戳, 显示用标签)。每日：当天 0 点起；每周：本周一 0 点起。"""
    t = _local(now)
    day = t.replace(hour=0, minute=0, second=0, microsecond=0)
    if kind == "weekly":
        start = day - dt.timedelta(days=t.weekday())
        return f"weekly:{start:%Y-%m-%d}", start.timestamp(), f"{start.month} 月 {start.day} 日至 {t.month} 月 {t.day} 日"
    return f"daily:{day:%Y-%m-%d}", day.timestamp(), f"{t.month} 月 {t.day} 日"


# ---------------- 第一步：结构化数据 ----------------
def _lead_signals():
    """全团队（所有进行中项目）面向负责人的 open 风险信号，按严重程度排序。与雷达读取同一张信号表。"""
    import radar
    rows = [s for s in proactive.open_signals() if set(s["audience"]) & set(radar.AUDIENCE) and s["type"] in notify.TYPES]
    rows.sort(key=lambda s: (radar.RANK.get(s["severity"], 0), s["updated_at"] or 0), reverse=True)
    out = []
    for s in rows:
        title, body = notify._text(SimpleNamespace(type=s["type"], evidence=s["evidence"]))
        act = next((a["name"] for a in s["actions"] if a.get("name")), None)
        out.append({"signal": s["id"], "type": s["type"], "severity": s["severity"], "title": title, "body": body,
                    "link": s["evidence"].get("link", ""), "action": act, "project": s["project"]})
    return out


def build_data(kind, now=None):
    """全部数字直接来自数据库。"""
    import budget
    import projects
    now = float(now if now is not None else time.time())
    key, start, label = period(kind, now)
    done, members_done, members_doing = [], {}, {}
    for p in projects.listing():
        if p.get("state", "active") != "active":
            continue
        with store.project_scope(p["id"]):
            for t in store.rows("SELECT id,title,assignee FROM tasks WHERE status='done' AND finished_at>=? AND finished_at<=? ORDER BY finished_at DESC",
                                (start, now)):
                done.append({"id": t["id"], "title": t["title"] or "", "project": p["name"]})
                members_done[t["assignee"]] = members_done.get(t["assignee"], 0) + 1
            for t in store.rows("SELECT assignee FROM tasks WHERE status='doing'"):
                members_doing[t["assignee"]] = members_doing.get(t["assignee"], 0) + 1
    risks = _lead_signals()
    with store.project_scope("default"):
        members = store.rows("SELECT id,name FROM members WHERE role IN ('admin','member') ORDER BY id")
        spent_period = float(store.row("SELECT COALESCE(SUM(cost),0) AS c FROM usage WHERE ts>=? AND ts<=?", (start, now))["c"])
        s = budget.summary()
        health = store.conf().get("tokendance_health") or {}
    total = float(s["total"] or 0)
    people = []
    for m in members:
        d, w = members_done.get(m["id"], 0), members_doing.get(m["id"], 0)
        line = f"完成 {d} 项，进行中 {w} 项" if d or w else "本期没有分到任务"
        people.append({"id": m["id"], "name": m["name"], "done": d, "doing": w, "line": line})
    return {"kind": kind, "period": key, "label": label, "start": start, "end": now,
            "done": {"count": len(done), "key": done[:5]},
            "top": risks[:3], "risks": risks[:8], "risk_count": len(risks), "members": people,
            "cost": {"spent": round(spent_period, 2), "budget_pct": round(float(s["spent"] or 0) / total * 100) if total > 0 else None,
                     "balance": health.get("balance") if isinstance(health, dict) else None}}


# ---------------- 第二步：模板与模型 ----------------
def render_template(d):
    """纯模板版本：一定非空，数字原样来自结构化数据。"""
    lines = [f"{KIND_NAMES[d['kind']]}（{d['label']}）", "",
             f"【完成】本期完成 {d['done']['count']} 个任务。" + ("关键交付：" + "；".join(t["title"] for t in d["done"]["key"]) + "。" if d["done"]["key"] else "")]
    lines.append("【最需要你处理】" + ("" if d["top"] else "目前没有需要你处理的风险。"))
    lines += [f"{i}. {x['title']}：{x['body']}" for i, x in enumerate(d["top"], 1)]
    lines.append(f"【风险与依据】共 {d['risk_count']} 条。" + ("" if d["risks"] else "暂无。"))
    lines += [f"- {x['title']}（{x['body']}）" for x in d["risks"][3:]]
    lines.append("【成员进展】")
    lines += [f"- {m['name']}：{m['line']}。" for m in d["members"]]
    c = d["cost"]
    cost = f"【费用】本期花费 {c['spent']} 元"
    cost += f"，预算已使用 {c['budget_pct']}%" if c["budget_pct"] is not None else "，未设预算"
    cost += f"，TokenDance 余额 {c['balance']} 元。" if c["balance"] is not None else "。"
    lines.append(cost)
    return "\n".join(lines)


def _numbers(text):
    return {float(x) for x in NUM.findall(text or "")}


def check_numbers(text, data):
    """模型输出里的每个数字都必须出现在结构化数据（含标题中的数字）里；完成数必须被原样引用。"""
    allowed = _numbers(json.dumps(data, ensure_ascii=False)) | _numbers(render_template(data)) | {1.0, 2.0, 3.0}
    found = _numbers(text)
    return bool(text and text.strip()) and found <= allowed and float(data["done"]["count"]) in found


PROMPT = ("你是项目负责人的助理。下面是一份结构化的项目简报数据（JSON），请改写成通顺的中文段落，按顺序包含："
          "完成了什么、最需要处理的 3 件事、风险和依据、每个成员一句话的进展、费用。"
          "要求：所有数字必须原样引用，不允许换算、取整、估算或新增数字；不要编造数据里没有的事实；不超过 500 字；不使用 Markdown 标题。")


def model_text(data):
    """调用团队上游改写；失败或校验不通过返回 None。"""
    import llm
    token = llm.USAGE_TAG.set("brief")
    try:
        text = llm.chat([{"role": "system", "content": PROMPT},
                         {"role": "user", "content": json.dumps({k: v for k, v in data.items() if k not in ("start", "end")},
                                                                ensure_ascii=False)}],
                        max_tokens=1200, temperature=0.2, timeout=60, total=120)
    except Exception as e:  # noqa: BLE001  模型不可用、额度不足等一律退回模板
        log.info("Brief model unavailable: %s", type(e).__name__)
        return None
    finally:
        llm.USAGE_TAG.reset(token)
    text = str(text or "").strip()
    return text if check_numbers(text, data) else None


# ---------------- 生成、限次与投递 ----------------
def _today_count(now):
    start = _local(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    with store.project_scope("default"):
        return int(store.row("SELECT COUNT(*) AS n FROM briefs WHERE created_at>=?", (start,))["n"])


class Limit(Exception):
    pass


def generate(kind, now=None, manual=False):
    """生成一份简报并投递。定时生成以 period 唯一键抢占（多进程只生成一次）；手动生成另起一个键。返回简报 ID 或 None。"""
    now = float(now if now is not None else time.time())
    key = period(kind, now)[0] + (f":manual:{uuid.uuid4().hex[:8]}" if manual else "")
    owner = uuid.uuid4().hex
    with store.project_scope("default"), store.tx() as db:
        start = _local(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        used = int(dict(db.execute("SELECT COUNT(*) AS n FROM briefs WHERE created_at>=?", (start,)).fetchone())["n"])
        if used >= DAILY_CAP:
            raise Limit(f"今天已生成 {DAILY_CAP} 份简报，明天再试")
        db.execute("INSERT OR IGNORE INTO briefs(period,kind,state,owner,created_at) VALUES(?,?,?,?,?)", (key, kind, "generating", owner, now))
        got = db.execute("SELECT id,owner FROM briefs WHERE period=?", (key,)).fetchone()
    if not got or dict(got)["owner"] != owner:
        return None
    bid = dict(got)["id"]
    try:
        data = build_data(kind, now)
        text = model_text(data)
        source = "model" if text else "template"
        text = text or render_template(data)
    except Exception:
        with store.project_scope("default"):
            store.run("DELETE FROM briefs WHERE id=? AND owner=?", (bid, owner))
        raise
    with store.project_scope("default"):
        store.run("UPDATE briefs SET state='ready',source=?,data=?,text=? WHERE id=?",
                  (source, json.dumps(data, ensure_ascii=False, default=str), text, bid))
    deliver(bid, kind, data, now, text)
    return bid


def deliver(bid, kind, data, now, text=""):
    """通知中心投递给所有者与管理员；类型“简报”，不计入每日上限（day 留空），也不与其他提醒合并。"""
    title = f"{KIND_NAMES[kind]}：{data['label']}"
    body = f"完成 {data['done']['count']} 个任务，{data['risk_count']} 条风险需要关注。"
    import channels
    channels.enqueue(channels.message_for_brief(bid, title, data), now)   # 第 15 步：按配置同时发到群里
    with store.project_scope("default"):
        for member in notify._recipients(["owner", "admin"]):
            prefs = notify.effective(member)
            if not prefs["types"].get("brief", True):
                continue
            from channels import mail
            mail.enqueue(member, "brief", title, text or body, f"/app#brief-{bid}", now)   # 第 16 步：HTML + 纯文本双版本，不计入每日 5 封
            at = notify.deliver_time(now, prefs)
            status = json.dumps({"site": "delayed" if at > now else "delivered",
                                 "desktop": "pending" if prefs["channels"]["desktop"] else "off"})
            store.run("INSERT INTO notifications(member_id,project,signal_id,type,severity,title,body,link,items,n_items,"
                      "created_at,deliver_at,channel_status,digest,day) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,0,'')",
                      (member, "default", None, "brief", "info", title, body, f"/app#brief-{bid}",
                       json.dumps([{"brief": bid, "title": title, "body": body, "link": f"/app#brief-{bid}"}], ensure_ascii=False),
                       1, now, at, status))


def _due(kind, conf, now):
    c = conf[kind]
    if not c.get("on"):
        return False
    t = _local(now)
    hh, mm = (int(x) for x in str(c["at"]).split(":"))
    if kind == "weekly" and t.weekday() != int(c.get("weekday", 6)):
        return False
    return (t.hour, t.minute) >= (hh, mm)


def tick(now=None):
    """recovery 巡检线程每轮在团队作用域内调用：到点且本期尚未生成时生成。"""
    now = float(now if now is not None else time.time())
    if store.team_id() == "legacy":
        return []
    conf, made = settings(), []
    for kind in ("weekly", "daily"):
        if not _due(kind, conf, now):
            continue
        with store.project_scope("default"):
            if store.row("SELECT 1 FROM briefs WHERE period=?", (period(kind, now)[0],)):
                continue
        try:
            bid = generate(kind, now)
        except Limit:
            continue
        except Exception:
            log.exception("Brief generation failed for team %s", store.team_id()[:8])
            continue
        if bid:
            made.append(bid)
    return made


# ---------------- 接口 ----------------
def _is_lead():
    import radar
    return radar._is_lead()


def _view(r, full=False):
    out = {"id": r["id"], "kind": r["kind"], "title": f"{KIND_NAMES.get(r['kind'], '简报')}", "source": r["source"],
           "created_at": r["created_at"], "manual": ":manual:" in (r["period"] or "")}
    data = json.loads(r["data"] or "{}")
    out["label"] = data.get("label", "")
    if full:
        out.update(text=r["text"], data=data)
    return out


@bp.get("/api/briefs")
@member_required()
def listing():
    if not _is_lead():
        return fail("简报只对团队所有者和管理员开放", 403)
    with store.project_scope("default"):
        rows = store.rows("SELECT * FROM briefs WHERE state='ready' ORDER BY id DESC LIMIT 30")
    return ok(items=[_view(r) for r in rows], left_today=max(0, DAILY_CAP - _today_count(time.time())))


@bp.get("/api/briefs/<int:bid>")
@member_required()
def detail(bid):
    if not _is_lead():
        return fail("简报只对团队所有者和管理员开放", 403)
    with store.project_scope("default"):
        r = store.row("SELECT * FROM briefs WHERE id=? AND state='ready'", (bid,))
    if not r:
        return fail("没有找到这份简报", 404)
    return ok(brief=_view(r, True))


@bp.post("/api/briefs/generate")
@member_required(admin=True)
def generate_now():
    kind = (request.get_json(silent=True) or {}).get("kind", "daily")
    if kind not in KIND_NAMES:
        return fail("简报类型只能是 daily 或 weekly")
    try:
        bid = generate(kind, manual=True)
    except Limit as e:
        return fail(str(e), 429, reason_code="brief_daily_cap")
    except Exception:
        log.exception("Manual brief failed")
        return fail("暂时无法生成简报，请稍后重试", 500)
    import humans
    humans.audit("brief.generate", f"brief:{bid}", {"kind": kind})
    return ok(id=bid)


@bp.get("/api/briefs/settings")
@member_required(admin=True)
def settings_get():
    return ok(settings=settings())


def _hhmm(v):
    v = str(v or "")
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
        raise ValueError("时间格式应为 HH:MM，例如 21:00")
    return v


@bp.post("/api/briefs/settings")
@member_required(admin=True)
def settings_set():
    d = request.get_json(silent=True) or {}
    cur = settings()
    try:
        for k in ("daily", "weekly"):
            if k not in d:
                continue
            x = d[k] if isinstance(d[k], dict) else {}
            if "on" in x:
                cur[k]["on"] = x["on"] is True
            if "at" in x:
                cur[k]["at"] = _hhmm(x["at"])
            if k == "weekly" and "weekday" in x:
                if x["weekday"] not in range(7) or isinstance(x["weekday"], bool):
                    raise ValueError("每周简报的星期应为 0（周一）到 6（周日）")
                cur[k]["weekday"] = x["weekday"]
    except ValueError as e:
        return fail(str(e))
    with store.project_scope("default"):
        store.set_cfg("brief_schedule", cur)
    import humans
    humans.audit("brief.settings", "brief", cur)
    return ok(settings=cur)

