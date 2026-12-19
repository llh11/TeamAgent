"""老板的 AI 参谋：从目标到执行（第 20 步）。

目标（组织级）：名称、衡量方式、截止日期、负责团队、预期费用、里程碑；可以关联多个团队的多个项目。
进度口径（PROGRESS_BASIS，纯规则，不用模型估算）：
  关联项目完成率 = 各关联项目“已完成任务数 / 未取消任务数”的平均值；里程碑完成率 = 已完成里程碑数 / 里程碑总数；
  两者都有时各占 50%；只有一项时取该项；都没有时为 0。
从目标到计划：AI 参谋生成推进方案草案（项目与负责团队、里程碑、风险与前提假设、人手与费用估算），模型不可用时用规则模板；
  老板可修改，确认后：确认人本身是该团队管理员时直接创建项目并关联；否则向该团队负责人发出“创建项目”请求，对方同意后才创建。
  具体任务仍由团队用现有规划流程拆解，参谋不在团队里创建任务。
持续跟踪（目标级规则，沿用第 10 步“规则发现事实 → 去重保存 → 新信号才提醒”的框架）：
  milestone_late 里程碑按当前速度会延期；goal_high_risk 关联项目有高风险信号；goal_over_budget 费用超出预期；goal_stalled 长时间没有进展。
  新偏差出现时生成调整方案：规则先列出 2–3 个选项（代价与影响、对应动作），模型只负责把事实组织成文字；
  模型不可用时仍显示偏差与选项，只是没有润色文字。每个目标每天自动生成方案最多 2 次；老板手动提问不受限但计费。
动作（组织级白名单 ORG_ACTIONS）：adjust_milestone 调整里程碑日期；request_support 向另一个团队负责人发协助请求（对方同意前不产生改动）；
  request_scope_cut 请负责团队评估缩小范围（请求形式）；raise_budget 给负责团队追加本月预算（第 24 步，组织所有者确认）。
费用：参谋的模型调用走目标负责团队的上游，用量标记为“参谋”（path=/advisor），计入组织汇总。
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re
import time

from flask import Blueprint, g, request

import accounts
import orgs as org
import store
from auth import fail, member_required, ok

log = logging.getLogger(__name__)
bp = Blueprint("goals", __name__)
DAY = 86400
AUTO_PLANS_PER_DAY = 2
STALL_DAYS = 5
EVAL_EVERY = 300
NUM = re.compile(r"\d+(?:\.\d+)?")
PROGRESS_BASIS = ("进度 = 关联项目完成率（各项目已完成任务数 ÷ 未取消任务数的平均值）× 50% + 里程碑完成率（已完成里程碑 ÷ 全部里程碑）× 50%；"
                  "只有其中一项时取该项；都没有时为 0。不使用模型估算。")
TYPE_NAMES = {"milestone_late": "里程碑会延期", "goal_high_risk": "关联项目高风险", "goal_over_budget": "费用超出预期", "goal_stalled": "长时间没有进展"}
_last_eval = {"ts": 0.0}


def reg(write=False):
    return accounts.registry(write)


_row, _rows = org._row, org._rows


def _ts(v):
    """接受时间戳或 YYYY-MM-DD。"""
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", str(v))
    if not m:
        raise ValueError("日期格式应为 YYYY-MM-DD")
    return dt.datetime(int(m[1]), int(m[2]), int(m[3]), 23, 59, tzinfo=org.TZ).timestamp()


def _day(now):
    return f"{dt.datetime.fromtimestamp(now, org.TZ):%Y-%m-%d}"


# ---------------- 读取与进度 ----------------
def _goal(c, oid, gid):
    return _row(c, "SELECT * FROM goals WHERE id=? AND org=?", (gid, oid))


def project_stats(team, pid, since=0.0):
    """一个关联项目的事实：名称、任务数、完成数、自 since 起的花费、未处理的高风险信号数。团队已退出组织时返回 None。"""
    import projects
    if not accounts.team_alive(team):
        return None
    with store.team_scope(team):
        p = next((x for x in projects.listing() if x["id"] == pid), None)
        if not p:
            return None
        with store.project_scope(pid):
            r = store.row("SELECT COUNT(*) AS n, SUM(CASE WHEN status='done' THEN 1 ELSE 0 END) AS d FROM tasks WHERE status!='cancelled'")
            open_n = store.row("SELECT COUNT(*) AS n FROM tasks WHERE status IN ('todo','doing','review','blocked')")["n"]
        with store.project_scope("default"):
            cost = store.row("SELECT COALESCE(SUM(cost),0) AS c FROM usage WHERE ts>=? AND path LIKE ?", (since, f"/projects/{pid}/%"))["c"]
            high = store.rows("SELECT id,type FROM signals WHERE state='open' AND severity='high' AND project=?", (pid,))
            team_name = store.conf().get("team_name") or "团队"
    total, done = int(r["n"] or 0), int(r["d"] or 0)
    return {"team": team, "team_name": team_name, "project": pid, "name": p["name"], "tasks": total, "done": done, "open": int(open_n or 0),
            "completion": round(done * 100 / total) if total else 0, "cost": round(float(cost or 0), 2), "high_risks": len(high),
            "high_types": [h["type"] for h in high], "link": f"/org#project-{team}-{pid}"}


def goal_facts(c, goal, now=None):
    now = float(now if now is not None else time.time())
    teams = set(org.org_teams(goal["org"]))
    links = _rows(c, "SELECT team,project FROM goal_projects WHERE goal=?", (goal["id"],))
    projs = [s for s in (project_stats(l["team"], l["project"], goal["created"]) for l in links if l["team"] in teams) if s]
    ms = _rows(c, "SELECT id,title,due_ts,done_ts,position FROM goal_milestones WHERE goal=? ORDER BY position,id", (goal["id"],))
    proj_pct = sum(p["completion"] for p in projs) / len(projs) if projs else None
    ms_pct = sum(1 for m in ms if m["done_ts"]) * 100 / len(ms) if ms else None
    parts = [x for x in (proj_pct, ms_pct) if x is not None]
    progress = round(sum(parts) / len(parts)) if parts else 0
    return {"goal": {k: goal[k] for k in ("id", "name", "measure", "deadline_ts", "owner_team", "budget_cny", "state", "created")},
            "progress": progress, "project_completion": None if proj_pct is None else round(proj_pct),
            "milestone_completion": None if ms_pct is None else round(ms_pct), "progress_basis": PROGRESS_BASIS,
            "projects": projs, "milestones": ms, "cost": round(sum(p["cost"] for p in projs), 2), "now": now}


# ---------------- 目标级规则（只读，事实与数字全部来自数据库） ----------------
def evaluate(c, goal, now=None):
    f = goal_facts(c, goal, now)
    now, p, out = f["now"], f["progress"], []
    elapsed = max(DAY, now - float(goal["created"] or now))
    rate = p / elapsed                      # 每秒进度（百分点）
    ms = f["milestones"]
    for i, m in enumerate(ms):
        if m["done_ts"] or not m["due_ts"]:
            continue
        target = round((i + 1) * 100 / len(ms))
        if rate <= 0 and now - float(goal["created"] or now) < 3 * DAY and now <= float(m["due_ts"]):
            break                           # 刚创建、还没有速度数据：不预测
        projected = now if p >= target else (now + (target - p) / rate if rate > 0 else None)
        if (projected is None or projected > float(m["due_ts"])) or now > float(m["due_ts"]):
            delay = None if projected is None else max(1, int((projected - float(m["due_ts"])) // DAY) + 1)
            out.append({"type": "milestone_late", "severity": "high", "key": str(m["id"]),
                        "evidence": {"milestone_id": m["id"], "milestone": m["title"], "due_ts": m["due_ts"], "progress": p, "target": target,
                                     "rate_per_day": round(rate * DAY, 2), "projected_ts": projected, "delay_days": delay}})
            break                           # 只报最近一个会延期的里程碑
    risky = [x for x in f["projects"] if x["high_risks"]]
    if risky:
        out.append({"type": "goal_high_risk", "severity": "high", "key": ",".join(f"{x['team'][:8]}:{x['project'][:8]}" for x in risky),
                    "evidence": {"projects": [{"name": x["name"], "team": x["team_name"], "risks": x["high_risks"], "link": x["link"]} for x in risky]}})
    budget = float(goal["budget_cny"] or 0)
    if budget > 0 and f["cost"] > budget:
        out.append({"type": "goal_over_budget", "severity": "warn", "key": "budget",
                    "evidence": {"cost": f["cost"], "budget": budget, "over": round(f["cost"] - budget, 2)}})
    changed = float(goal["progress_changed"] or goal["created"] or now)
    if p < 100 and now - changed > STALL_DAYS * DAY:
        out.append({"type": "goal_stalled", "severity": "warn", "key": "stall",
                    "evidence": {"days": int((now - changed) // DAY), "progress": p}})
    return f, out


def save_signals(c, goal, found, now):
    """去重保存；消失的偏差标记已解决。返回本轮新出现的信号。"""
    seen, new = set(), []
    for s in found:
        key = f"{goal['id']}:{s['type']}:{s['key']}"
        seen.add(key)
        old = _row(c, "SELECT id,state FROM goal_signals WHERE dedupe=?", (key,))
        ev = json.dumps(s["evidence"], ensure_ascii=False, default=str)
        if old and old["state"] == "open":
            c.execute("UPDATE goal_signals SET evidence=?,severity=?,updated=? WHERE id=?", (ev, s["severity"], now, old["id"]))
            continue
        if old:
            c.execute("UPDATE goal_signals SET evidence=?,severity=?,state='open',updated=?,resolved=NULL WHERE id=?", (ev, s["severity"], now, old["id"]))
            sid = old["id"]
        else:
            c.execute("INSERT INTO goal_signals(goal,type,severity,evidence,dedupe,state,created,updated) VALUES(?,?,?,?,?,?,?,?)",
                      (goal["id"], s["type"], s["severity"], ev, key, "open", now, now))
            sid = _row(c, "SELECT id FROM goal_signals WHERE dedupe=?", (key,))["id"]
        new.append(dict(s, id=sid))
    for r in _rows(c, "SELECT id,dedupe FROM goal_signals WHERE goal=? AND state='open'", (goal["id"],)):
        if r["dedupe"] not in seen:
            c.execute("UPDATE goal_signals SET state='resolved',resolved=? WHERE id=?", (now, r["id"]))
    return new


# ---------------- 调整方案：规则列选项，模型只负责组织文字 ----------------
def _support_team(f, goal):
    """可以借调人手的团队：组织内负责团队以外、进行中任务最少的团队。"""
    import projects
    best = None
    for tid in org.org_teams(goal["org"]):
        if tid == goal["owner_team"]:
            continue
        with store.team_scope(tid):
            n = 0
            for p in projects.listing():
                with store.project_scope(p["id"]):
                    n += store.row("SELECT COUNT(*) AS n FROM tasks WHERE status IN ('todo','doing')")["n"]
            name = store.conf().get("team_name") or "团队"
        if best is None or n < best["open"]:
            best = {"team": tid, "name": name, "open": n}
    return best


def build_options(c, goal, f, signals):
    opts = []
    late = next((s for s in signals if s["type"] == "milestone_late"), None)
    if late:
        e = late["evidence"]
        new_due = e["projected_ts"] or float(e["due_ts"]) + 14 * DAY
        days = e["delay_days"] or 14
        opts.append({"key": "delay", "title": f"把里程碑「{e['milestone']}」延后 {days} 天",
                     "cost": f"截止从 {_day(float(e['due_ts']))} 改到 {_day(new_due)}；后续里程碑可能需要同步顺延。",
                     "impact": f"按当前每天 {e['rate_per_day']} 个百分点的速度可以按期完成新日期。",
                     "action": {"name": "adjust_milestone", "params": {"milestone_id": e["milestone_id"], "due": _day(new_due)}}})
        opts.append({"key": "scope", "title": "请负责团队评估缩小范围",
                     "cost": f"需要放弃部分目标内容，才能在 {_day(float(e['due_ts']))} 前达到 {e['target']}% 的进度。",
                     "impact": "由负责团队负责人确认要砍掉哪些任务，参谋不直接改任务。",
                     "action": {"name": "request_scope_cut", "params": {"team": goal["owner_team"], "note": f"里程碑「{e['milestone']}」按当前速度会延期，请评估可以缩小的范围。"}}})
        helper = _support_team(f, goal)
        if helper:
            opts.append({"key": "support", "title": f"请「{helper['name']}」借调人手",
                         "cost": f"该团队目前有 {helper['open']} 个待办或进行中的任务，借调后可能变慢。",
                         "impact": "对方负责人同意后才生效；同意前不产生任何改动。",
                         "action": {"name": "request_support", "params": {"team": helper["team"], "note": f"目标「{goal['name']}」的里程碑「{e['milestone']}」需要协助。"}}})
    over = next((s for s in signals if s["type"] == "goal_over_budget"), None)
    if over:
        e = over["evidence"]
        opts.append({"key": "budget", "title": f"追加预算 {e['over']} 元", "cost": f"费用已达 {e['cost']} 元，超出预期 {e['budget']} 元。",
                     "impact": "给负责团队追加本月模型预算，老板确认后生效。",
                     "action": {"name": "raise_budget", "params": {"amount": e["over"]}}})
        if not late:
            opts.append({"key": "scope", "title": "请负责团队评估缩小范围", "cost": "减少剩余工作量以控制费用。",
                         "impact": "由负责团队负责人确认，参谋不直接改任务。",
                         "action": {"name": "request_scope_cut", "params": {"team": goal["owner_team"], "note": f"目标「{goal['name']}」费用超出预期，请评估缩小范围。"}}})
    if not opts and signals:
        helper = _support_team(f, goal)
        opts.append({"key": "scope", "title": "请负责团队评估当前阻碍", "cost": "占用负责团队负责人一次沟通时间。",
                     "impact": "由负责团队负责人确认后续安排。",
                     "action": {"name": "request_scope_cut", "params": {"team": goal["owner_team"], "note": f"目标「{goal['name']}」出现偏差，请评估当前阻碍。"}}})
        if helper:
            opts.append({"key": "support", "title": f"请「{helper['name']}」协助", "cost": f"该团队目前有 {helper['open']} 个待办或进行中的任务。",
                         "impact": "对方负责人同意后才生效。",
                         "action": {"name": "request_support", "params": {"team": helper["team"], "note": f"目标「{goal['name']}」需要协助。"}}})
    for o in opts:
        o.setdefault("available", o["action"]["name"] in ORG_ACTIONS and ORG_ACTIONS[o["action"]["name"]]["available"])
    return opts[:3]


ADVISOR_PROMPT = ("你是老板的 AI 参谋。下面是规则发现的目标偏差和 2 到 3 个调整选项（JSON）。请用简洁的中文写成一段建议："
                  "先说偏差和依据，再逐个说明选项的代价和影响，最后说明哪个选项更稳妥及理由。"
                  "所有数字必须原样引用，不允许新增数字或编造事实；不超过 300 字；不使用 Markdown 标题。")


def _model(goal, system, payload, max_tokens=700):
    """在目标负责团队的上游调用模型，用量标记为“参谋”。失败返回 None。"""
    if not goal.get("owner_team") or not accounts.team_alive(goal["owner_team"]):
        return None
    import llm
    try:
        with store.team_scope(goal["owner_team"]):
            token = llm.USAGE_TAG.set("advisor")
            try:
                return str(llm.chat([{"role": "system", "content": system},
                                     {"role": "user", "content": json.dumps(payload, ensure_ascii=False, default=str)}],
                                    max_tokens=max_tokens, temperature=0.2, timeout=60, total=90) or "").strip() or None
            finally:
                llm.USAGE_TAG.reset(token)
    except Exception as e:  # noqa: BLE001  模型不可用时仍显示规则发现的偏差
        log.info("Advisor model unavailable: %s", type(e).__name__)
        return None


def _numbers_ok(text, data):
    allowed = {float(x) for x in NUM.findall(json.dumps(data, ensure_ascii=False, default=str))}
    return {float(x) for x in NUM.findall(text)} <= allowed


def make_plan(goal_id, now=None, auto=True):
    """为目标生成调整方案。自动生成每个目标每天最多 2 次。返回方案 ID 或 None。"""
    now = float(now if now is not None else time.time())
    with reg(True) as c:
        goal = _row(c, "SELECT * FROM goals WHERE id=?", (goal_id,))
        sigs = _rows(c, "SELECT id,type,severity,evidence FROM goal_signals WHERE goal=? AND state='open' ORDER BY id", (goal_id,))
        if not goal or not sigs:
            return None
        if auto and int(_row(c, "SELECT COUNT(*) AS n FROM goal_plans WHERE goal=? AND day=? AND auto=1", (goal_id, _day(now)))["n"]) >= AUTO_PLANS_PER_DAY:
            return None
        c.execute("INSERT INTO goal_plans(goal,day,auto,signal_ids,options,text,source,created) VALUES(?,?,?,?,?,?,?,?)",
                  (goal_id, _day(now), 1 if auto else 0, json.dumps([s["id"] for s in sigs]), "[]", "", "pending", now))
        pid = _row(c, "SELECT MAX(id) AS id FROM goal_plans WHERE goal=?", (goal_id,))["id"]
    for s in sigs:
        s["evidence"] = json.loads(s["evidence"] or "{}")
    with reg() as c:
        f = goal_facts(c, goal, now)
    opts = build_options(None, goal, f, sigs)
    data = {"goal": goal["name"], "progress": f["progress"], "deviations": [{"type": TYPE_NAMES[s["type"]], **s["evidence"]} for s in sigs],
            "options": [{k: o[k] for k in ("title", "cost", "impact")} for o in opts]}
    text = _model(goal, ADVISOR_PROMPT, data)
    source = "model" if text and _numbers_ok(text, data) else "rules"
    with reg(True) as c:
        c.execute("UPDATE goal_plans SET options=?,text=?,source=? WHERE id=?",
                  (json.dumps(opts, ensure_ascii=False, default=str), text if source == "model" else "", source, pid))
        o = _row(c, "SELECT owner_account FROM orgs WHERE id=?", (goal["org"],))
        title = f"目标「{goal['name']}」出现偏差"
        body = "；".join(TYPE_NAMES[s["type"]] for s in sigs) + f"。参谋给出 {len(opts)} 个调整选项，确认后才执行。"
        c.execute("INSERT OR IGNORE INTO org_notifications(org,account,team,signal_id,kind,severity,title,summary,link,created_at,dedupe) "
                  "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (goal["org"], o["owner_account"], "", pid, "goal", "high", title, body,
                                                    f"/org#goal-{goal_id}", now, f"goal:{goal_id}:{pid}"))
    return pid


def tick(now=None):
    """巡检（legacy 轮次）：每 5 分钟评估一次所有目标；出现新偏差时生成调整方案。"""
    now = float(now if now is not None else time.time())
    if now - _last_eval["ts"] < EVAL_EVERY:
        return []
    _last_eval["ts"] = now
    return evaluate_all(now)


def evaluate_all(now=None):
    now = float(now if now is not None else time.time())
    made = []
    with reg() as c:
        goals = _rows(c, "SELECT * FROM goals WHERE state='active'")
    for goal in goals:
        try:
            with reg(True) as c:
                f, found = evaluate(c, goal, now)
                if abs(f["progress"] - float(goal["last_progress"] or 0)) >= 1 or not goal["progress_changed"]:
                    c.execute("UPDATE goals SET last_progress=?,progress_changed=? WHERE id=?", (f["progress"], now, goal["id"]))
                new = save_signals(c, goal, found, now)
            if new:
                pid = make_plan(goal["id"], now, auto=True)
                if pid:
                    made.append(pid)
        except Exception:
            log.exception("Goal evaluation failed for goal %s", goal["id"])
    return made


# ---------------- 组织级动作白名单 ----------------
def _act_adjust(c, goal, p, account, now):
    m = _row(c, "SELECT * FROM goal_milestones WHERE id=? AND goal=?", (int(p["milestone_id"]), goal["id"]))
    if not m:
        raise ValueError("没有找到这个里程碑")
    due = _ts(p["due"])
    c.execute("UPDATE goal_milestones SET due_ts=? WHERE id=?", (due, m["id"]))
    return {"milestone_id": m["id"], "from": m["due_ts"], "to": due}


def _request(kind):
    def run(c, goal, p, account, now):
        team = str(p.get("team") or "")
        if team not in org.org_teams(goal["org"]):
            raise ValueError("这个团队不在组织里")
        c.execute("INSERT INTO goal_requests(org,goal,team,kind,payload,state,requested_by,created) VALUES(?,?,?,?,?,?,?,?)",
                  (goal["org"], goal["id"], team, kind, json.dumps({"note": str(p.get("note") or "")[:500]}, ensure_ascii=False), "pending", account, now))
        return {"request": _row(c, "SELECT MAX(id) AS id FROM goal_requests WHERE goal=?", (goal["id"],))["id"], "state": "pending"}
    return run


def _act_budget(c, goal, p, account, now):
    """第 24 步：老板（组织所有者）确认后，给目标负责团队追加本月预算。"""
    o, role = org.org_role(c, goal["org"], account)
    if role != "owner":
        raise PermissionError("只有组织所有者可以追加团队预算")
    import policy
    budget = policy.raise_team_budget(c, goal["org"], goal["owner_team"], p["amount"], account)
    return {"team": goal["owner_team"], "amount": float(p["amount"]), "monthly_budget": budget}


ORG_ACTIONS = {
    "adjust_milestone": {"label": "调整里程碑日期", "params": ("milestone_id", "due"), "available": True, "run": _act_adjust,
                         "consequence": "只改目标里程碑的日期，不改任何团队内部的任务。"},
    "request_support": {"label": "请求另一个团队协助", "params": ("team", "note"), "available": True, "run": _request("support"),
                        "consequence": "向对方团队负责人发出请求，对方同意前不产生任何改动。"},
    "request_scope_cut": {"label": "请负责团队评估缩小范围", "params": ("team", "note"), "available": True, "run": _request("scope"),
                          "consequence": "向团队负责人发出请求，由对方决定怎么调整任务。"},
    "raise_budget": {"label": "追加预算", "params": ("amount",), "available": True, "run": _act_budget,
                     "consequence": "给目标负责团队追加本月模型预算（组织所有者确认后生效，记审计）。"},
}


# ---------------- 接口：组织一侧 ----------------
def _access(oid, write=False):
    got, err = org._org_access(oid)
    return got, err


def _goal_view(c, goal, full=False):
    f = goal_facts(c, goal)
    sigs = _rows(c, "SELECT id,type,severity,evidence,created FROM goal_signals WHERE goal=? AND state='open' ORDER BY id", (goal["id"],))
    for s in sigs:
        s["evidence"], s["label"] = json.loads(s["evidence"] or "{}"), TYPE_NAMES[s["type"]]
    plan = _row(c, "SELECT id,options,text,source,created FROM goal_plans WHERE goal=? AND source!='pending' ORDER BY id DESC LIMIT 1", (goal["id"],))
    if plan:
        plan["options"] = json.loads(plan["options"] or "[]")
    out = dict(f, signals=sigs, plan=plan)
    if full:
        drafts = _rows(c, "SELECT id,data,source,state,created FROM goal_drafts WHERE goal=? ORDER BY id DESC LIMIT 5", (goal["id"],))
        for d in drafts:
            d["data"] = json.loads(d["data"] or "{}")
        out["drafts"] = drafts
        out["requests"] = _rows(c, "SELECT id,team,kind,state,created,decided FROM goal_requests WHERE goal=? ORDER BY id DESC LIMIT 20", (goal["id"],))
    return org._safe(out)


@bp.get("/api/orgs/<oid>/goals")
def goals_list(oid):
    _, err = _access(oid)
    if err:
        return err
    with reg() as c:
        goals = _rows(c, "SELECT * FROM goals WHERE org=? AND state='active' ORDER BY id", (oid,))
        return ok(goals=[_goal_view(c, x) for x in goals], progress_basis=PROGRESS_BASIS)


@bp.post("/api/orgs/<oid>/goals")
def goal_create(oid):
    got, err = _access(oid)
    if err:
        return err
    d = request.get_json(silent=True) or {}
    name, measure = str(d.get("name") or "").strip(), str(d.get("measure") or "").strip()
    if not 1 <= len(name) <= 80 or not measure:
        return fail("请填写目标名称（1–80 字）和衡量方式（可量化的结果）")
    team = str(d.get("owner_team") or "")
    if team and team not in org.org_teams(oid):
        return fail("负责团队需要是组织里的团队")
    try:
        deadline = _ts(d.get("deadline"))
        budget = max(0.0, float(d.get("budget_cny") or 0))
        ms = [(str(m.get("title") or "").strip()[:80], _ts(m.get("due"))) for m in (d.get("milestones") or []) if isinstance(m, dict)]
    except (TypeError, ValueError) as e:
        return fail(str(e) or "格式不正确")
    now = time.time()
    with reg(True) as c:
        c.execute("INSERT INTO goals(org,name,measure,deadline_ts,owner_team,budget_cny,state,created_by,created,last_progress,progress_changed) "
                  "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (oid, name, measure, deadline, team, budget, "active", got[2], now, 0, now))
        gid = _row(c, "SELECT MAX(id) AS id FROM goals WHERE org=?", (oid,))["id"]
        for i, (title, due) in enumerate(m for m in ms if m[0]):
            c.execute("INSERT INTO goal_milestones(goal,title,due_ts,position) VALUES(?,?,?,?)", (gid, title, due, i))
    return ok(goal_id=gid)


@bp.get("/api/orgs/<oid>/goals/<int:gid>")
def goal_get(oid, gid):
    _, err = _access(oid)
    if err:
        return err
    with reg() as c:
        goal = _goal(c, oid, gid)
        if not goal:
            return fail("没有找到这个目标", 404)
        return ok(goal=_goal_view(c, goal, full=True), actions={k: {x: v[x] for x in ("label", "consequence", "available")} for k, v in ORG_ACTIONS.items()})


DRAFT_PROMPT = ("你是老板的 AI 参谋。根据目标和组织里的团队，输出一份推进方案草案，只输出 JSON："
                '{"projects":[{"name":"","team":"团队编号","why":""}],"milestones":[{"title":"","due":"YYYY-MM-DD"}],'
                '"risks":[""],"assumptions":[""],"staffing":[{"team":"团队编号","people":1,"cost_estimate_cny":0}]}。'
                "团队编号只能用给出的编号；人手和费用是估算；不要编造团队。")


def template_draft(goal, teams, now):
    """模型不可用时的规则模板：负责团队一个项目，按截止日期均分 3 个里程碑。"""
    end = float(goal["deadline_ts"] or now + 90 * DAY)
    team = goal["owner_team"] or (teams[0]["team"] if teams else "")
    steps = [(now + (end - now) * k / 3) for k in (1, 2, 3)]
    return {"projects": [{"name": goal["name"], "team": team, "why": "由负责团队推进"}] if team else [],
            "milestones": [{"title": t, "due": _day(s)} for t, s in zip(("方案确定", "主要功能完成", "目标达成"), steps)],
            "risks": ["截止时间偏紧时需要提前确认范围"], "assumptions": ["负责团队有可投入的人手"],
            "staffing": [{"team": team, "people": 1, "cost_estimate_cny": 0}] if team else []}


def _clean_draft(raw, team_ids):
    if not isinstance(raw, dict):
        raise ValueError("草案格式不正确")
    out = {"projects": [], "milestones": [], "risks": [], "assumptions": [], "staffing": []}
    for p in raw.get("projects") or []:
        if isinstance(p, dict) and str(p.get("name") or "").strip() and p.get("team") in team_ids:
            out["projects"].append({"name": str(p["name"]).strip()[:80], "team": p["team"], "why": str(p.get("why") or "")[:200]})
    for m in raw.get("milestones") or []:
        if isinstance(m, dict) and str(m.get("title") or "").strip():
            _ts(m.get("due"))
            out["milestones"].append({"title": str(m["title"]).strip()[:80], "due": str(m.get("due") or "")})
    for k in ("risks", "assumptions"):
        out[k] = [str(x)[:200] for x in (raw.get(k) or []) if str(x).strip()][:8]
    for s in raw.get("staffing") or []:
        if isinstance(s, dict) and s.get("team") in team_ids:
            out["staffing"].append({"team": s["team"], "people": max(0, int(float(s.get("people") or 0))),
                                    "cost_estimate_cny": max(0.0, float(s.get("cost_estimate_cny") or 0)), "estimate": True})
    return out


@bp.post("/api/orgs/<oid>/goals/<int:gid>/draft")
def goal_draft(oid, gid):
    _, err = _access(oid)
    if err:
        return err
    now = time.time()
    with reg() as c:
        goal = _goal(c, oid, gid)
    if not goal:
        return fail("没有找到这个目标", 404)
    teams = [{"team": t, "name": org.team_summary(t, now)["name"]} for t in org.org_teams(oid)]
    ids = {t["team"] for t in teams}
    text = _model(goal, DRAFT_PROMPT, {"目标": goal["name"], "衡量方式": goal["measure"], "截止": _day(goal["deadline_ts"]) if goal["deadline_ts"] else "未定",
                                        "团队": teams}, max_tokens=1200)
    draft, source = None, "template"
    if text:
        try:
            draft, source = _clean_draft(json.loads(text[text.find("{"): text.rfind("}") + 1]), ids), "model"
        except (ValueError, TypeError):
            draft = None
    if not draft or not draft["projects"]:
        draft, source = template_draft(goal, teams, now), "template"
    with reg(True) as c:
        c.execute("INSERT INTO goal_drafts(goal,data,source,state,created) VALUES(?,?,?,?,?)",
                  (gid, json.dumps(draft, ensure_ascii=False), source, "draft", now))
        did = _row(c, "SELECT MAX(id) AS id FROM goal_drafts WHERE goal=?", (gid,))["id"]
    return ok(draft_id=did, draft=draft, source=source, teams=teams)


@bp.post("/api/orgs/<oid>/goals/<int:gid>/drafts/<int:did>")
def draft_edit(oid, gid, did):
    _, err = _access(oid)
    if err:
        return err
    try:
        data = _clean_draft((request.get_json(silent=True) or {}).get("draft"), set(org.org_teams(oid)))
    except (TypeError, ValueError) as e:
        return fail(str(e) or "草案格式不正确")
    with reg(True) as c:
        d = _row(c, "SELECT d.id FROM goal_drafts d JOIN goals g ON g.id=d.goal WHERE d.id=? AND d.goal=? AND g.org=? AND d.state='draft'", (did, gid, oid))
        if not d:
            return fail("没有找到这份草案，或已经确认", 404)
        c.execute("UPDATE goal_drafts SET data=? WHERE id=?", (json.dumps(data, ensure_ascii=False), did))
    return ok(draft=data)


def _is_team_admin(account, team):
    with reg() as c:
        r = _row(c, "SELECT member FROM memberships WHERE account=? AND team=?", (account, team))
    if not r:
        return None
    with store.team_scope(team):
        m = store.row("SELECT id,role FROM members WHERE id=? AND role='admin'", (r["member"],))
    return m["id"] if m else None


def create_team_project(team, name, brief, actor):
    import projects
    with store.team_scope(team):
        pid = projects.new_project(name, "dev", brief=brief, actor=actor)
    return pid


@bp.post("/api/orgs/<oid>/goals/<int:gid>/drafts/<int:did>/confirm")
def draft_confirm(oid, gid, did):
    """确认草案：写入里程碑；项目在确认人是团队管理员时直接创建并关联，否则向团队负责人发出请求。"""
    got, err = _access(oid)
    if err:
        return err
    now = time.time()
    with reg(True) as c:
        goal = _goal(c, oid, gid)
        d = _row(c, "SELECT * FROM goal_drafts WHERE id=? AND goal=? AND state='draft'", (did, gid))
        if not goal or not d:
            return fail("没有找到这份草案，或已经确认", 404)
        c.execute("UPDATE goal_drafts SET state='confirmed',confirmed=? WHERE id=?", (now, did))
        data = json.loads(d["data"] or "{}")
        if data.get("milestones"):
            c.execute("DELETE FROM goal_milestones WHERE goal=? AND done_ts IS NULL", (gid,))
            base = int(_row(c, "SELECT COUNT(*) AS n FROM goal_milestones WHERE goal=?", (gid,))["n"])
            for i, m in enumerate(data["milestones"]):
                c.execute("INSERT INTO goal_milestones(goal,title,due_ts,position) VALUES(?,?,?,?)", (gid, m["title"], _ts(m.get("due")), base + i))
    created, requested = [], []
    teams = set(org.org_teams(oid))
    for p in data.get("projects") or []:
        if p["team"] not in teams:
            continue
        member = _is_team_admin(got[2], p["team"])
        brief = f"目标：{goal['name']}；衡量方式：{goal['measure']}。{p.get('why') or ''}"
        if member:
            pid = create_team_project(p["team"], p["name"], brief, member)
            with reg(True) as c:
                c.execute("INSERT OR REPLACE INTO goal_projects(team,project,goal,linked) VALUES(?,?,?,?)", (p["team"], pid, gid, now))
            created.append({"team": p["team"], "project": pid, "name": p["name"]})
        else:
            with reg(True) as c:
                c.execute("INSERT INTO goal_requests(org,goal,team,kind,payload,state,requested_by,created) VALUES(?,?,?,?,?,?,?,?)",
                          (oid, gid, p["team"], "project", json.dumps({"name": p["name"], "brief": brief}, ensure_ascii=False), "pending", got[2], now))
            requested.append({"team": p["team"], "name": p["name"]})
    return ok(created=created, requested=requested)


@bp.post("/api/orgs/<oid>/goals/<int:gid>/link")
def goal_link(oid, gid):
    _, err = _access(oid)
    if err:
        return err
    d = request.get_json(silent=True) or {}
    team, pid = str(d.get("team") or ""), str(d.get("project") or "")
    if team not in org.org_teams(oid) or not re.fullmatch(r"default|[a-f0-9]{32}", pid) or not project_stats(team, pid):
        return fail("没有找到这个项目，或团队不在组织里", 404)
    with reg(True) as c:
        if not _goal(c, oid, gid):
            return fail("没有找到这个目标", 404)
        c.execute("INSERT OR REPLACE INTO goal_projects(team,project,goal,linked) VALUES(?,?,?,?)", (team, pid, gid, time.time()))
    return ok()


@bp.post("/api/orgs/<oid>/goals/<int:gid>/milestones/<int:mid>/done")
def milestone_done(oid, gid, mid):
    _, err = _access(oid)
    if err:
        return err
    with reg(True) as c:
        if not _goal(c, oid, gid):
            return fail("没有找到这个目标", 404)
        c.execute("UPDATE goal_milestones SET done_ts=? WHERE id=? AND goal=?", (time.time(), mid, gid))
    return ok()


@bp.post("/api/orgs/<oid>/goals/<int:gid>/actions")
def goal_action(oid, gid):
    """老板确认执行方案里的一个动作。只接受组织级白名单动作；团队内部的改动一律变成给团队负责人的请求。"""
    got, err = _access(oid)
    if err:
        return err
    d = request.get_json(silent=True) or {}
    spec = ORG_ACTIONS.get(str(d.get("name") or ""))
    if not spec:
        return fail("不支持的动作", 400)
    params = d.get("params") if isinstance(d.get("params"), dict) else {}
    if any(k not in params for k in spec["params"] if k != "note"):
        return fail("动作参数不完整")
    with reg(True) as c:
        goal = _goal(c, oid, gid)
        if not goal:
            return fail("没有找到这个目标", 404)
        try:
            result = spec["run"](c, goal, params, got[2], time.time())
        except PermissionError as e:
            return fail(str(e), 409)
        except (TypeError, ValueError) as e:
            return fail(str(e) or "动作参数不正确")
    return ok(result=result, consequence=spec["consequence"])


ASK_PROMPT = ("你是老板的 AI 参谋。只根据给出的依据回答问题，每个结论后用 [S编号] 标出依据，例如 [S2]。"
              "依据里没有的内容就说“现有数据里没有”。数字原样引用。不超过 250 字。")


@bp.post("/api/orgs/<oid>/goals/<int:gid>/ask")
def goal_ask(oid, gid):
    """就目标提问。回答必须引用依据；模型不可用时返回依据本身。手动提问不受每天自动生成次数限制，但计费（参谋）。"""
    _, err = _access(oid)
    if err:
        return err
    q = str((request.get_json(silent=True) or {}).get("question") or "").strip()
    if not 1 <= len(q) <= 300:
        return fail("请输入 1–300 字的问题")
    with reg() as c:
        goal = _goal(c, oid, gid)
        if not goal:
            return fail("没有找到这个目标", 404)
        view = _goal_view(c, goal)
    sources = [{"id": "S1", "label": f"目标进度 {view['progress']}%", "detail": view["progress_basis"], "link": f"/org#goal-{gid}"}]
    for m in view["milestones"]:
        sources.append({"id": f"S{len(sources) + 1}", "label": f"里程碑「{m['title']}」" + ("已完成" if m["done_ts"] else f"截止 {_day(m['due_ts'])}" if m["due_ts"] else "未定日期"),
                        "detail": "", "link": f"/org#goal-{gid}"})
    for p in view["projects"]:
        sources.append({"id": f"S{len(sources) + 1}", "label": f"{p['team_name']} / {p['name']}：完成 {p['done']}/{p['tasks']}，高风险 {p['high_risks']} 条，花费 {p['cost']} 元",
                        "detail": "", "link": p["link"]})
    for s in view["signals"]:
        sources.append({"id": f"S{len(sources) + 1}", "label": f"偏差：{s['label']}", "detail": json.dumps(s["evidence"], ensure_ascii=False, default=str)[:300],
                        "link": f"/org#goal-{gid}"})
    answer = _model(goal, ASK_PROMPT, {"问题": q, "依据": sources}, max_tokens=600)
    cited = sorted(set(re.findall(r"\[(S\d+)\]", answer or "")), key=lambda x: int(x[1:]))
    if answer and not cited:
        answer = None   # 没有引用依据的回答不展示
    return ok(answer=answer, sources=[s for s in sources if s["id"] in cited] if answer else sources,
              note=None if answer else "模型暂不可用或回答没有引用依据，下面列出相关依据。")


# ---------------- 接口：团队一侧（负责人确认请求） ----------------
@bp.get("/api/team/goal-requests")
@member_required()
def team_requests():
    with reg() as c:
        rows = _rows(c, "SELECT r.id,r.kind,r.payload,r.state,r.created,g.name AS goal FROM goal_requests r JOIN goals g ON g.id=r.goal "
                        "WHERE r.team=? ORDER BY r.id DESC LIMIT 30", (store.team_id(),))
    for r in rows:
        r["payload"] = json.loads(r["payload"] or "{}")
    return ok(items=rows)


@bp.post("/api/team/goal-requests/<int:rid>/<action>")
@member_required(admin=True)
def team_request_decide(rid, action):
    if action not in ("accept", "decline"):
        return fail("操作无效", 404)
    now = time.time()
    with reg(True) as c:
        r = _row(c, "SELECT * FROM goal_requests WHERE id=? AND team=? AND state='pending'", (rid, store.team_id()))
        if not r:
            return fail("这条请求已处理或不属于本团队", 404)
        if r["team"] not in org.org_teams(r["org"]):
            return fail("团队已经退出组织，请求失效", 409)
        c.execute("UPDATE goal_requests SET state=?,decided=?,decided_by=? WHERE id=?",
                  ("accepted" if action == "accept" else "declined", now, g.me["id"], rid))
    result = None
    if action == "accept" and r["kind"] == "project":
        p = json.loads(r["payload"] or "{}")
        import projects
        pid = projects.new_project(str(p.get("name") or "目标项目")[:80], "dev", brief=str(p.get("brief") or ""), actor=g.me["id"])
        with reg(True) as c:
            c.execute("INSERT OR REPLACE INTO goal_projects(team,project,goal,linked) VALUES(?,?,?,?)", (r["team"], pid, r["goal"], now))
            c.execute("UPDATE goal_requests SET result=? WHERE id=?", (pid, rid))
        result = pid
    kinds = {"project": "创建目标项目", "support": "协助请求", "scope": "缩小范围评估"}
    store.event(g.me["id"], "settings", f"团队负责人{'同意' if action == 'accept' else '拒绝'}了组织的{kinds.get(r['kind'], '请求')}")
    return ok(project_id=result)
