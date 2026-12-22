"""主动式 AI · 成员的今日计划与日报草稿（第 18 步）。

今日计划：
- 每个工作日早上（默认 08:30，按成员时区，可修改或关闭）生成“今天建议先做”，最多 3 项，每项一句理由。
- 数据复用 /api/me/todo 的待办与任务数据；排序完全由规则完成（不调用模型）：
  依赖没完成的任务不列入；截止不到 24 小时（含已逾期）优先，其次是完成后能让更多任务开工的，再看紧急程度、截止时间、是否已在进行。
- 显示在「我的待办」顶部（/api/me/todo 返回 plan）和通知里；daily_plans(member_id, day) 主键保证每天只生成一次。
日报草稿：
- 每天傍晚（默认 18:00，可修改或关闭）根据本人当天的交付、提交审核、审核结果、确认的约定、对话中的消息和 AI 用量整理。
- 规则先算结构化数据，再由模型润色；模型不可用或输出出现数据里没有的数字时用模板版本。用量记为“日报”（path=/daily-report）。
- 每人每天最多生成 2 次（含手动重新生成）；当天没有任何活动不生成；定时生成用 slot 唯一键，多进程不重复。
- 草稿只有本人可见（负责人和管理员也看不到）；绝不自动发出，只有本人点“发到团队对话”才发送。
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re
import time
import uuid

from flask import Blueprint, g, request

import notify
import store
from auth import fail, member_required, ok

log = logging.getLogger(__name__)
bp = Blueprint("daily", __name__)
DAILY_CAP = 2
PLAN_SIZE = 3
DEFAULTS = {"plan": {"on": True, "at": "08:30"}, "report": {"on": True, "at": "18:00"}}
H = 3600
NUM = re.compile(r"\d+(?:\.\d+)?")
SKIP_KINDS = {"upcoming", "issue_confirm"}
notify.register_type("daily_plan", "今日计划", "{n} 份今日计划")
notify.register_type("daily_report", "日报草稿", "{n} 份日报草稿")


# ---------------- 设置（成员本人） ----------------
def member_settings(mid):
    with store.project_scope("default"):
        r = store.row("SELECT prefs FROM daily_prefs WHERE member_id=?", (mid,))
    try:
        raw = json.loads(r["prefs"]) if r else {}
    except (TypeError, ValueError):
        raw = {}
    out = json.loads(json.dumps(DEFAULTS))
    for k in out:
        if isinstance(raw.get(k), dict):
            out[k].update({x: raw[k][x] for x in out[k] if x in raw[k]})
    return out


def _local(now, mid):
    return dt.datetime.fromtimestamp(now, notify._zone(notify.effective(mid)["tz"]))


def _day(now, mid):
    t = _local(now, mid)
    return f"{t:%Y-%m-%d}", t.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def _reached(at, t):
    hh, mm = (int(x) for x in str(at).split(":"))
    return (t.hour, t.minute) >= (hh, mm)


# ---------------- 今日计划：纯规则排序 ----------------
def rank_plan(cands, now, size=PLAN_SIZE):
    """cands: [{key,title,project,due,blocking,urgency,doing,priority,ready,label}]。返回最多 size 项，附理由。"""
    pick = [c for c in cands if c.get("ready", True)]

    def soon(c):
        return bool(c.get("due")) and float(c["due"]) - now <= 24 * H
    pick.sort(key=lambda c: (0 if soon(c) else 1, -min(int(c.get("blocking") or 0), 99), -int(c.get("urgency") or 1),
                             float(c.get("due") or 9e18), 0 if c.get("doing") else 1, -int(c.get("priority") or 5), str(c.get("title") or "")))
    out = []
    for c in pick[:size]:
        due, block = c.get("due"), int(c.get("blocking") or 0)
        if due and float(due) < now:
            reason = "已经逾期，先把它收尾"
        elif soon(c):
            reason = f"距截止不到 {max(1, round((float(due) - now) / H))} 小时"
        elif block:
            reason = f"完成后 {block} 个任务可以开工"
        elif c.get("doing"):
            reason = "已在进行中，先收尾再开新任务"
        elif int(c.get("urgency") or 1) >= 3:
            reason = f"{c.get('label') or '待处理'}，需要尽快处理"
        else:
            reason = c.get("label") or "可以开始"
        out.append({"key": c["key"], "title": c.get("title") or "", "project": c.get("project") or "", "reason": reason,
                    "link": c.get("link") or ""})
    return out


def _task_cands(mid, now):
    """我在各进行中项目里可以动手的 Agent 任务（依赖未完成的标记为 ready=False）。"""
    import projects
    out = []
    for p in projects.listing():
        if p.get("state", "active") != "active":
            continue
        try:
            with store.project_scope(p["id"]):
                deadline = store.conf().get("deadline_ts")
                tasks = store.rows("SELECT id,title,assignee,status,deps,priority FROM tasks WHERE status NOT IN ('cancelled')")
        except Exception:  # noqa: BLE001 某个项目读取失败不影响其他项目
            continue
        status = {t["id"]: t["status"] for t in tasks}
        deps = {t["id"]: [int(d) for d in _json(t["deps"], []) if str(d).isdigit()] for t in tasks}
        for t in tasks:
            if t["assignee"] != mid or t["status"] not in ("todo", "doing"):
                continue
            ready = all(status.get(d) == "done" for d in deps[t["id"]])
            blocking = sum(1 for x in tasks if t["id"] in deps[x["id"]] and x["status"] not in ("done", "cancelled"))
            out.append({"key": f"{p['id']}:task:{t['id']}", "title": t["title"], "project": p["name"], "due": deadline,
                        "blocking": blocking, "urgency": 2, "doing": t["status"] == "doing", "priority": t["priority"],
                        "ready": ready, "label": "进行中" if t["status"] == "doing" else "待开始",
                        "link": f"/app?project={p['id']}#task-{t['id']}"})
    return out


def _json(raw, default):
    try:
        v = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return default
    return v if isinstance(v, type(default)) else default


def plan_candidates(mid, admin, now):
    import orchestration
    feed = orchestration.todo_feed(mid, admin)["items"]
    cands = [{"key": x["key"], "title": x["title"], "project": x["project"], "due": x.get("due_ts"), "blocking": x.get("blocking") or 0,
              "urgency": x.get("urgency") or 1, "doing": x.get("kind") == "human_task" and "进行中" in (x.get("label") or ""),
              "priority": 5, "ready": True, "label": x.get("label") or "",
              "link": f"/app?project={x['project_id']}#todo-{x['kind']}"} for x in feed if x.get("kind") not in SKIP_KINDS]
    return cands + _task_cands(mid, now)


def make_plan(mid, admin, now):
    return rank_plan(plan_candidates(mid, admin, now), now)


def today_plan(mid, now=None):
    now = float(now if now is not None else time.time())
    day, _ = _day(now, mid)
    with store.project_scope("default"):
        r = store.row("SELECT items,created_at FROM daily_plans WHERE member_id=? AND day=?", (mid, day))
    return {"day": day, "items": _json(r["items"], []), "created_at": r["created_at"]} if r else None


def generate_plan(member, now):
    """写入当天计划并发通知。daily_plans 主键抢占，多进程只生成一次。返回计划或 None。"""
    mid = member["id"]
    day, _ = _day(now, mid)
    owner = uuid.uuid4().hex
    with store.project_scope("default"):
        store.run("INSERT OR IGNORE INTO daily_plans(member_id,day,items,owner,created_at) VALUES(?,?,?,?,?)", (mid, day, "[]", owner, now))
        if store.row("SELECT owner FROM daily_plans WHERE member_id=? AND day=?", (mid, day))["owner"] != owner:
            return None
    items = make_plan(mid, member.get("role") == "admin", now)
    with store.project_scope("default"):
        store.run("UPDATE daily_plans SET items=? WHERE member_id=? AND day=?", (json.dumps(items, ensure_ascii=False), mid, day))
    if items:
        body = "；".join(f"{i + 1}. {x['title']}（{x['reason']}）" for i, x in enumerate(items))
        _notify(mid, "daily_plan", "今天建议先做", body, "/app#todo-plan", now)
    return items


# ---------------- 日报草稿 ----------------
def report_data(mid, now):
    """本人当天的活动（只读、只统计本人）。"""
    import projects
    day, start = _day(now, mid)
    data = {"day": day, "done": [], "submitted": [], "passed": [], "reworked": [], "contracts": [], "messages": [], "usage": {}}
    for p in projects.listing():
        try:
            with store.project_scope(p["id"]):
                mine = {t["id"]: t for t in store.rows("SELECT id,title,status,finished_at,review_result FROM tasks WHERE assignee=?", (mid,))}
                for t in mine.values():
                    if float(t["finished_at"] or 0) >= start and t["status"] == "done":
                        data["done"].append({"project": p["name"], "title": t["title"]})
                    rr = _json(t.get("review_result"), {})
                    if rr and float(rr.get("ts") or 0) >= start:
                        (data["passed"] if rr.get("verdict") == "pass" else data["reworked"]).append({"project": p["name"], "title": t["title"]})
                for e in store.rows("SELECT DISTINCT task_id FROM events WHERE kind='review' AND ts>=? AND task_id IS NOT NULL", (start,)):
                    if e["task_id"] in mine:
                        data["submitted"].append({"project": p["name"], "title": mine[e["task_id"]]["title"]})
                for c in store.rows("SELECT title FROM contracts WHERE agreed_by=? AND agreed_ts>=?", (mid, start)):
                    data["contracts"].append({"project": p["name"], "title": c["title"]})
                for m in store.rows("SELECT text FROM messages WHERE member_id=? AND kind IN ('chat','ask','ask_agent') AND ts>=? "
                                    "ORDER BY id DESC LIMIT 5", (mid, start)):
                    data["messages"].append({"project": p["name"], "text": str(m["text"] or "")[:80]})
        except Exception:  # noqa: BLE001 某个项目读取失败不影响其他项目
            continue
    with store.project_scope("default"):
        u = store.row("SELECT COUNT(*) AS n, COALESCE(SUM(cost),0) AS cost FROM usage WHERE member_id=? AND ts>=?", (mid, start))
    data["usage"] = {"calls": int(u["n"] or 0), "cost": round(float(u["cost"] or 0), 2)}
    data["messages"] = data["messages"][:5]
    return data


def has_activity(data):
    return any(data[k] for k in ("done", "submitted", "passed", "reworked", "contracts", "messages")) or data["usage"]["calls"] > 0


def render_template(data):
    def names(rows):
        return "、".join(f"「{r['title']}」" for r in rows[:5])
    lines = [f"{data['day']} 日报"]
    if data["done"]:
        lines.append(f"完成：{len(data['done'])} 个任务 {names(data['done'])}")
    if data["submitted"]:
        lines.append(f"提交审核：{len(data['submitted'])} 个任务 {names(data['submitted'])}")
    if data["passed"]:
        lines.append(f"通过验收：{names(data['passed'])}")
    if data["reworked"]:
        lines.append(f"被退回修改：{names(data['reworked'])}")
    if data["contracts"]:
        lines.append(f"确认约定：{names(data['contracts'])}")
    if data["messages"]:
        lines.append("对话要点：" + "；".join(m["text"] for m in data["messages"][:3]))
    if data["usage"]["calls"]:
        lines.append(f"AI 用量：{data['usage']['calls']} 次，约 {data['usage']['cost']} 元")
    lines.append("明天计划：（请补充）")
    return "\n".join(lines)


PROMPT = ("你是成员写日报的助手。下面是这位成员今天的工作记录（JSON），请整理成简洁的中文日报，分“今天完成”“进行中与问题”“明天计划”三段。"
          "只依据给出的内容，不要编造；所有数字原样引用，不新增数字；“明天计划”写“（请补充）”；不超过 300 字；不使用 Markdown 标题。")


def model_text(data):
    import llm
    token = llm.USAGE_TAG.set("daily")
    try:
        text = llm.chat([{"role": "system", "content": PROMPT}, {"role": "user", "content": json.dumps(data, ensure_ascii=False)}],
                        max_tokens=800, temperature=0.2, timeout=60, total=90)
    except Exception as e:  # noqa: BLE001 模型不可用时用模板版本
        log.info("Daily report model unavailable: %s", type(e).__name__)
        return None
    finally:
        llm.USAGE_TAG.reset(token)
    text = str(text or "").strip()
    allowed = {float(x) for x in NUM.findall(json.dumps(data, ensure_ascii=False))}
    return text if text and {float(x) for x in NUM.findall(text)} <= allowed else None


class Limit(Exception):
    pass


def generate_report(mid, now, manual=False):
    """生成一份日报草稿。定时生成 slot 为 <成员>:<日期>:auto，多进程只生成一次；手动重新生成另起一个 slot。
    返回草稿 ID；当天没有活动或已被其他进程生成时返回 None；超过每天 2 次抛 Limit。"""
    day, _ = _day(now, mid)
    slot = f"{mid}:{day}:" + (f"manual:{uuid.uuid4().hex[:8]}" if manual else "auto")
    data = report_data(mid, now)
    owner = uuid.uuid4().hex
    with store.project_scope("default"), store.tx() as db:
        if not manual and db.execute("SELECT 1 FROM daily_reports WHERE slot=?", (slot,)).fetchone():
            return None
        if not has_activity(data):
            if not manual:   # 记下“今天无活动”，巡检不再重复检查；不计入每天 2 次
                db.execute("INSERT OR IGNORE INTO daily_reports(member_id,day,slot,state,owner,created_at) VALUES(?,?,?,?,?,?)",
                           (mid, day, slot, "empty", owner, now))
            return None
        used = int(dict(db.execute("SELECT COUNT(*) AS n FROM daily_reports WHERE member_id=? AND day=? AND state!='empty'",
                                   (mid, day)).fetchone())["n"])
        if used >= DAILY_CAP:
            raise Limit(f"今天已生成 {DAILY_CAP} 次日报草稿，明天再试；可以直接修改现有草稿")
        db.execute("INSERT OR IGNORE INTO daily_reports(member_id,day,slot,state,owner,created_at) VALUES(?,?,?,?,?,?)",
                   (mid, day, slot, "generating", owner, now))
        got = dict(db.execute("SELECT id,owner FROM daily_reports WHERE slot=?", (slot,)).fetchone())
    if got["owner"] != owner:
        return None
    import wallet
    with wallet.acting(mid):
        text = model_text(data)
    source = "model" if text else "template"
    text = text or render_template(data)
    with store.project_scope("default"):
        store.run("UPDATE daily_reports SET state='draft',source=?,data=?,text=? WHERE id=?",
                  (source, json.dumps(data, ensure_ascii=False), text, got["id"]))
    if not manual:
        _notify(mid, "daily_report", "日报草稿已生成", "只有你能看到。修改后可以一键发到团队对话，也可以不发。", f"/app#daily-{got['id']}", now)
    return got["id"]


def _notify(mid, type_, title, body, link, now):
    """只发给本人；不计入每日提醒上限（day 留空）。成员关闭该类型时不发。"""
    prefs = notify.effective(mid)
    if not prefs["types"].get(type_, True):
        return
    at = notify.deliver_time(now, prefs)
    status = json.dumps({"site": "delayed" if at > now else "delivered", "desktop": "pending" if prefs["channels"]["desktop"] else "off"})
    with store.project_scope("default"):
        store.run("INSERT INTO notifications(member_id,project,signal_id,type,severity,title,body,link,items,n_items,"
                  "created_at,deliver_at,channel_status,digest,day) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,0,'')",
                  (mid, "default", None, type_, "info", title, body, link,
                   json.dumps([{"title": title, "body": body, "link": link}], ensure_ascii=False), 1, now, at, status))


# ---------------- 定时 ----------------
def tick(now=None):
    """recovery 巡检线程每轮在团队作用域内调用。"""
    now = float(now if now is not None else time.time())
    if store.team_id() == "legacy":
        return []
    made = []
    with store.project_scope("default"):
        members = store.rows("SELECT id,name,role FROM members WHERE role IN ('admin','member')")
    for m in members:
        try:
            conf, t = member_settings(m["id"]), _local(now, m["id"])
            day, _ = _day(now, m["id"])
            if conf["plan"]["on"] and t.weekday() < 5 and _reached(conf["plan"]["at"], t):
                with store.project_scope("default"):
                    done = store.row("SELECT 1 FROM daily_plans WHERE member_id=? AND day=?", (m["id"], day))
                if not done and generate_plan(m, now) is not None:
                    made.append(("plan", m["id"]))
            if conf["report"]["on"] and _reached(conf["report"]["at"], t):
                with store.project_scope("default"):
                    done = store.row("SELECT 1 FROM daily_reports WHERE slot=?", (f"{m['id']}:{day}:auto",))
                if not done:
                    rid = generate_report(m["id"], now)
                    if rid:
                        made.append(("report", rid))
        except Limit:
            continue
        except Exception:
            log.exception("Daily plan/report failed for a member of team %s", store.team_id()[:8])
    return made


# ---------------- 接口（只有本人） ----------------
def _hhmm(v):
    v = str(v or "")
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
        raise ValueError("时间格式应为 HH:MM，例如 08:30")
    return v


@bp.get("/api/me/daily/settings")
@member_required()
def settings_get():
    return ok(settings=member_settings(g.me["id"]))


@bp.post("/api/me/daily/settings")
@member_required()
def settings_set():
    d = request.get_json(silent=True) or {}
    cur = member_settings(g.me["id"])
    try:
        for k in ("plan", "report"):
            x = d.get(k)
            if x is None:
                continue
            if not isinstance(x, dict):
                raise ValueError("设置格式不正确")
            if "on" in x:
                cur[k]["on"] = bool(x["on"])
            if "at" in x:
                cur[k]["at"] = _hhmm(x["at"])
    except ValueError as e:
        return fail(str(e))
    with store.project_scope("default"):
        store.run("INSERT OR REPLACE INTO daily_prefs(member_id,prefs,updated_at) VALUES(?,?,?)",
                  (g.me["id"], json.dumps(cur), time.time()))
    return ok(settings=cur)


def _mine(rid):
    with store.project_scope("default"):
        r = store.row("SELECT * FROM daily_reports WHERE id=? AND state IN ('draft','sent')", (rid,))
    return r if r and r["member_id"] == g.me["id"] else None


def _view(r):
    return {"id": r["id"], "day": r["day"], "state": r["state"], "source": r["source"], "text": r["text"] or "",
            "data": _json(r["data"], {}), "sent_at": r["sent_at"], "created_at": r["created_at"]}


@bp.get("/api/me/daily/reports")
@member_required()
def reports_list():
    now = time.time()
    day, _ = _day(now, g.me["id"])
    with store.project_scope("default"):
        rows = store.rows("SELECT * FROM daily_reports WHERE member_id=? AND state IN ('draft','sent') ORDER BY id DESC LIMIT 14", (g.me["id"],))
        used = store.row("SELECT COUNT(*) AS n FROM daily_reports WHERE member_id=? AND day=? AND state!='empty'", (g.me["id"], day))["n"]
    return ok(items=[_view(r) for r in rows], left_today=max(0, DAILY_CAP - int(used)), plan=today_plan(g.me["id"], now))


@bp.get("/api/me/daily/reports/<int:rid>")
@member_required()
def report_get(rid):
    r = _mine(rid)
    if not r:
        return fail("没有找到这份日报草稿", 404)   # 别人的草稿（包括负责人）一律当作不存在
    return ok(report=_view(r))


@bp.post("/api/me/daily/reports/generate")
@member_required()
def report_generate():
    try:
        rid = generate_report(g.me["id"], time.time(), manual=True)
    except Limit as e:
        return fail(str(e), 429)
    if not rid:
        return fail("今天还没有可以写进日报的活动", 409)
    return ok(id=rid)


@bp.post("/api/me/daily/reports/<int:rid>")
@member_required()
def report_save(rid):
    r = _mine(rid)
    if not r:
        return fail("没有找到这份日报草稿", 404)
    text = str((request.get_json(silent=True) or {}).get("text") or "").strip()
    if not text:
        return fail("日报内容不能为空")
    with store.project_scope("default"):
        store.run("UPDATE daily_reports SET text=? WHERE id=?", (text[:4000], rid))
    return ok()


@bp.post("/api/me/daily/reports/<int:rid>/send")
@member_required()
def report_send(rid):
    """本人确认后发到当前项目的团队对话。这是唯一的发送入口，系统不会自动调用。"""
    import chat
    r = _mine(rid)
    if not r:
        return fail("没有找到这份日报草稿", 404)
    text = str((request.get_json(silent=True) or {}).get("text") or r["text"] or "").strip()
    if not text:
        return fail("日报内容不能为空")
    text, now, project = text[:chat.MAX_TEXT], time.time(), store.project_id()
    mid = store.run("INSERT INTO messages(ts,member_id,kind,text) VALUES(?,?,?,?)", (now, g.me["id"], "chat", text))
    with store.project_scope("default"):
        store.run("UPDATE daily_reports SET text=?,state='sent',sent_at=?,sent_project=? WHERE id=?", (text, now, project, rid))
    return ok(message_id=mid)
