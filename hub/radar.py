"""主动式 AI · 负责人项目雷达（第 13 步）。

在第 10 步的信号框架里补齐面向负责人（团队所有者、管理员）的风险规则，并给首屏雷达卡片提供数据。
- 全部是确定性规则：只读数据库快照，不调用模型、不访问网络；阈值在「团队设置 → 提醒」调整，保存后立即重新评估。
- 雷达与通知共用同一批信号（signals 表）：雷达只读取已有的 open 信号并排序，不重复计算。
- 费用异常是团队级规则：每轮只在团队层面评估一次，信号记在 default 项目下。
- 雷达接口只对管理员与团队所有者开放；普通成员调用返回 403，拿不到团队风险数据。
"""
from __future__ import annotations

import statistics
import time
from types import SimpleNamespace

from flask import Blueprint, g, request

import notify
import proactive
import store
from auth import fail, member_required, ok
from proactive import DONE, Signal, rule

bp = Blueprint("radar", __name__)
AUDIENCE = ["owner", "admin"]
HOURS = 3600

# 阈值：键 → (缺省值, 最小值, 最大值, 显示名)。0 表示关闭该项（仅允许 0 的键）。
THRESHOLDS = {
    "blocked_downstream": (2, 1, 50, "阻塞链：一个上游卡住的下游任务数"),
    "blocked_hours": (24, 1, 720, "阻塞链：下游等待超过（小时）"),
    "contract_hours": (12, 1, 720, "约定提出后未确认超过（小时）"),
    "no_device_minutes": (30, 5, 1440, "任务可执行但负责人没有在线设备超过（分钟）"),
    "review_hours": (24, 1, 720, "成果等待审核超过（小时）"),
    "review_reworks": (2, 1, 20, "同一任务被退回达到（次）"),
    "silent_days": (2, 1, 30, "成员没有任何提交、确认或发言超过（天）"),
    "budget_pct": (80, 10, 100, "用量达到预算的（%）"),
    "daily_budget_cny": (0, 0, 1e6, "每日预算（元，0 表示不设）"),
    "weekly_budget_cny": (0, 0, 1e6, "每周预算（元，0 表示不设）"),
    "member_cost_factor": (3, 1.5, 50, "成员用量达到团队中位数的（倍）"),
    "tokendance_min_balance": (10, 0, 1e6, "TokenDance 余额低于（元，0 表示不提醒）"),
}
DEADLINE_MARKS = (6, 24, 72)   # 截止提醒：距截止 72 / 24 / 6 小时各提醒一次

proactive.DEFAULTS.update({k: v[0] for k, v in THRESHOLDS.items()})
proactive.ALLOW_ZERO.update(k for k, v in THRESHOLDS.items() if v[1] == 0)
for key, label, group in (("deadline_risk", "延期风险", "{n} 个项目有延期风险"),
                          ("blocked_chain", "阻塞链", "{n} 处阻塞链"),
                          ("contract_unconfirmed", "约定未确认", "{n} 项约定未确认"),
                          ("no_device", "无人接单", "{n} 位成员没有在线设备"),
                          ("review_backlog", "审核积压", "{n} 项成果待审核"),
                          ("member_silent", "成员近期没有进展记录", "{n} 位成员近期没有进展记录"),
                          ("cost_anomaly", "费用异常", "{n} 项费用异常"),
                          ("deadline_near", "截止提醒", "{n} 条截止提醒")):
    notify.register_type(key, label, group)


def org_level(type_, severity, evidence, snap):
    """第 19 步：组织级高风险信号才推给老板——项目整体延期、费用超支、关键成员长期缺席。"""
    if type_ == "deadline_risk":
        return True
    if type_ == "cost_anomaly":
        return severity == "high"
    if type_ == "member_silent":
        return int(evidence.get("days") or 0) >= max(7, 3 * float(snap["settings"]["silent_days"]))
    return False


def _sig(snap, type_, subject, severity, evidence, key, actions=()):
    return Signal(type=type_, team=snap["team"], project=snap["project"], subject=subject, severity=severity,
                  audience=list(AUDIENCE) + (["org_owner"] if org_level(type_, severity, evidence, snap) else []), evidence=evidence, dedupe_key=f"{type_}:{snap['project']}:{key}",
                  suggested_actions=[{"name": n, "args": a} for n, a in actions], created_at=snap["now"])


def _open(snap):
    return [t for t in snap["tasks"] if t["status"] not in DONE and t["status"] != "cancelled"]


def _remaining_min(t):
    est = max(int(t.get("est_min") or 0), 1)
    if t["status"] == "doing":
        return est * (100 - max(0, min(99, int(t.get("progress") or 0)))) / 100
    return est


def critical_path(snap):
    """未完成任务的关键路径：返回 (剩余分钟, 自上游到下游的任务 ID 列表)。依赖成环时忽略回边。"""
    todo = {t["id"]: t for t in _open(snap)}
    memo, visiting = {}, set()

    def longest(tid):
        if tid in memo:
            return memo[tid]
        visiting.add(tid)
        best, chain = 0.0, []
        for d in todo[tid].get("deps") or []:
            if d in todo and d not in visiting:
                length, path = longest(d)
                if length > best:
                    best, chain = length, path
        visiting.discard(tid)
        memo[tid] = (best + _remaining_min(todo[tid]), chain + [tid])
        return memo[tid]

    results = [longest(tid) for tid in sorted(todo)]
    return max(results, key=lambda r: r[0]) if results else (0.0, [])


def _when(ts):
    return time.strftime("%m 月 %d 日 %H:%M", time.localtime(ts))


# ---------------- 项目级规则 ----------------
@rule("deadline_risk")
def deadline_risk(snap):
    """按关键路径剩余工时推算，截止前已经来不及。没有截止日期的项目不评估。"""
    deadline = snap["project_conf"].get("deadline_ts")
    if not deadline:
        return []
    need, chain = critical_path(snap)
    now, deadline = snap["now"], float(deadline)
    if not chain or now + need * 60 <= deadline:
        return []
    by_id = {t["id"]: t for t in snap["tasks"]}
    head = next((by_id[i] for i in chain if by_id[i].get("assignee")), by_id[chain[0]])
    left = max(0.0, (deadline - now) / 60)
    late = round(need - left)
    return [_sig(snap, "deadline_risk", {"kind": "project", "id": snap["project"]},
                 "high" if now >= deadline or need > 1.5 * max(left, 1) else "warn",
                 {"headline": "延期风险：关键路径来不及", "task_id": head["id"], "assignee": head.get("assignee"), "status": head["status"],
                  "body": f"关键路径还需约 {round(need)} 分钟，距截止（{_when(deadline)}）只剩 {round(left)} 分钟，预计晚 {late} 分钟。",
                  "title": head.get("title") or "", "deadline_ts": deadline, "need_min": round(need), "left_min": round(left),
                  "chain": chain, "link": proactive._link(snap, "task", head["id"])},
                 "path", [("reschedule", {}), ("reassign", {"task_id": head["id"]})])]


def _status_log(snap):
    """每个任务的状态事件：最近一次进入待审核的时间、被退回（待审核 → 进行中/待开始）的次数。"""
    out = {}
    for e in snap["status_events"]:
        s = out.setdefault(e["task_id"], {"review_at": None, "reworks": 0, "last": None})
        if e["kind"] == "review":
            s["review_at"] = float(e["ts"] or 0)
        elif s["last"] == "review" and e["kind"] in ("doing", "todo"):
            s["reworks"] += 1
        s["last"] = e["kind"]
    return out


@rule("blocked_chain")
def blocked_chain(snap):
    """上游任务卡住下游：上游已上报阻塞且卡住 N 个（默认 2 个）及以上下游，或任一下游已等待超过 X 小时（默认 24 小时）。
    只统计“这个上游是唯一还没交付的前置”的下游，避免计划初期正常排队的任务被误报。"""
    conf, now = snap["settings"], snap["now"]
    by_id = {t["id"]: t for t in snap["tasks"]}
    out = []
    for u in _open(snap):
        waiting = []
        for t in snap["tasks"]:
            deps = t.get("deps") or []
            if t["status"] not in ("todo", "blocked") or u["id"] not in deps:
                continue
            others = [by_id.get(d) for d in deps if d != u["id"]]
            if not all(o and o["status"] in DONE for o in others):
                continue
            since = max([float(t.get("created_at") or 0)] + [float(o.get("finished_at") or 0) for o in others])
            waiting.append((t, now - since))
        if not waiting:
            continue
        longest = max(w for _, w in waiting)
        many = u["status"] == "blocked" and len(waiting) >= int(conf["blocked_downstream"])
        if not many and longest <= float(conf["blocked_hours"]) * HOURS:
            continue
        hours = round(longest / HOURS, 1)
        out.append(_sig(snap, "blocked_chain", {"kind": "task", "id": u["id"]}, "high" if len(waiting) >= 3 or hours >= 48 else "warn",
                        {"headline": f"阻塞链：{u.get('title') or ''}", "title": u.get("title") or "", "task_id": u["id"],
                         "assignee": u.get("assignee"), "status": u["status"], "downstream": [t["id"] for t, _ in waiting],
                         "body": f"卡住 {len(waiting)} 个下游任务，最久已等待 {hours} 小时。",
                         "remind": f"任务「{u.get('title') or ''}」卡住了 {len(waiting)} 个下游任务，方便时更新一下进展或说明需要的帮助。",
                         "link": proactive._link(snap, "task", u["id"])},
                        u["id"], [("remind_owner", {"task_id": u["id"]})] if u.get("assignee") else []))
    return out


@rule("contract_unconfirmed")
def contract_unconfirmed(snap):
    """约定提出后超过 X 小时（默认 12 小时）仍未确认。"""
    limit = float(snap["settings"]["contract_hours"]) * HOURS
    by_id = {t["id"]: t for t in snap["tasks"]}
    out = []
    for c in snap["contracts"]:
        waited = snap["now"] - float(c.get("created") or snap["now"])
        if c["state"] != "proposed" or waited <= limit:
            continue
        t = by_id.get(c.get("task_id")) or {}
        title = c.get("title") or t.get("title") or f"约定 #{c['id']}"
        actions = [("remind_owner", {"task_id": t["id"]})] if t.get("assignee") else []
        actions.append(("create_contract_review", {"title": f"复核约定：{title}"[:120], "accept": "双方确认约定内容，或写明需要修改的地方",
                                                   "detail": f"约定 #{c['id']} 提出后 {round(waited / HOURS)} 小时仍未确认。"}))
        out.append(_sig(snap, "contract_unconfirmed", {"kind": "contract", "id": c["id"]}, "warn",
                        {"headline": f"约定未确认：{title}", "title": title, "contract_id": c["id"], "task_id": t.get("id"),
                         "assignee": t.get("assignee"), "status": t.get("status"),
                         "body": f"提出后已 {round(waited / HOURS)} 小时仍未确认，相关任务可能在等待。",
                         "remind": f"约定「{title}」还在等确认，方便时看一下。",
                         "link": proactive._link(snap, "task", t["id"]) if t else f"/app?project={snap['project']}#contracts"},
                        c["id"], actions))
    return out


@rule("no_device")
def no_device(snap):
    """任务已经可以执行，但负责人在当前项目没有在线且接单的设备，持续超过 X 分钟（默认 30 分钟）。"""
    limit = float(snap["settings"]["no_device_minutes"]) * 60
    by_id = {t["id"]: t for t in snap["tasks"]}
    waiting = {}
    for t in snap["tasks"]:
        mid = t.get("assignee")
        if not mid or mid in snap["online"]:
            continue
        deps = [by_id.get(d) for d in t.get("deps") or []]
        if t["status"] == "doing":
            since = float(t.get("started_at") or t.get("created_at") or 0)
        elif t["status"] == "todo" and all(d and d["status"] in DONE for d in deps):
            since = max([float(t.get("created_at") or 0)] + [float(d.get("finished_at") or 0) for d in deps])
        else:
            continue
        if snap["now"] - since > limit:
            waiting.setdefault(mid, []).append(t)
    names = {m["id"]: m["name"] for m in snap["members"]}
    out = []
    for mid, tasks in waiting.items():
        head = tasks[0]
        out.append(_sig(snap, "no_device", {"kind": "member", "id": mid}, "warn",
                        {"headline": f"无人接单：{names.get(mid, '成员')}", "member_id": mid, "task_id": head["id"], "assignee": mid,
                         "status": head["status"], "tasks": [t["id"] for t in tasks], "title": head.get("title") or "",
                         "body": f"{len(tasks)} 个任务可以执行，但 {names.get(mid, '负责人')} 在这个项目没有在线的桌面端。",
                         "remind": "你有任务可以开始执行了，方便时打开 TeamAgent 桌面端并在这个项目开始接单。",
                         "link": proactive._link(snap, "task", head["id"])},
                        mid, [("remind_owner", {"task_id": head["id"]}), ("reassign", {"task_id": head["id"]})]))
    return out


@rule("review_backlog")
def review_backlog(snap):
    """成果等待审核超过 X 小时（默认 24 小时），或同一任务被退回达到 N 次（默认 2 次）。"""
    conf, log = snap["settings"], _status_log(snap)
    out = []
    for t in snap["tasks"]:
        info = log.get(t["id"], {})
        if t["status"] == "review":
            since = info.get("review_at") or float(t.get("finished_at") or t.get("started_at") or t.get("created_at") or snap["now"])
            waited = snap["now"] - since
            if waited > float(conf["review_hours"]) * HOURS:
                out.append(_sig(snap, "review_backlog", {"kind": "task", "id": t["id"]}, "high" if waited > 3 * float(conf["review_hours"]) * HOURS else "warn",
                                {"headline": f"审核积压：{t.get('title') or ''}", "title": t.get("title") or "", "task_id": t["id"],
                                 "body": f"成果已等待审核 {round(waited / HOURS, 1)} 小时。", "link": proactive._link(snap, "task", t["id"])},
                                f"wait:{t['id']}", [("open_review", {"task_id": t["id"]})]))
        reworks = int(info.get("reworks") or 0)
        if t["status"] not in ("done", "cancelled") and reworks >= int(conf["review_reworks"]):
            out.append(_sig(snap, "review_backlog", {"kind": "task", "id": t["id"]}, "warn",
                            {"headline": f"多次退回：{t.get('title') or ''}", "title": t.get("title") or "", "task_id": t["id"],
                             "reworks": reworks, "body": f"这个任务已被退回 {reworks} 次，可能需要重新对齐验收标准。",
                             "link": proactive._link(snap, "task", t["id"])},
                            f"rework:{t['id']}", [("open_review", {"task_id": t["id"]})]))
    return out


@rule("member_silent")
def member_silent(snap):
    """成员手上有进行中的任务，但 X 天内（默认 2 天）没有任何提交、确认或发言。文案保持中性。"""
    limit = float(snap["settings"]["silent_days"]) * 86400
    out = []
    for m in snap["members"]:
        doing = [t for t in snap["tasks"] if t.get("assignee") == m["id"] and t["status"] == "doing"]
        if not doing:
            continue
        last = max([float(snap["activity"].get(m["id"]) or 0), float(m.get("created_at") or 0)] +
                   [float(t.get("started_at") or 0) for t in doing])
        quiet = snap["now"] - last
        if quiet <= limit:
            continue
        days = int(quiet // 86400)
        out.append(_sig(snap, "member_silent", {"kind": "member", "id": m["id"]}, "info",
                        {"headline": f"{m['name']} 近期没有进展记录", "member_id": m["id"], "task_id": doing[0]["id"], "days": days,
                         "assignee": m["id"], "status": "doing", "title": doing[0].get("title") or "",
                         "body": f"手上有 {len(doing)} 个进行中的任务，最近 {days} 天没有新的提交、确认或发言。可能在线下推进，可以问问是否需要帮助。",
                         "remind": f"最近在忙「{doing[0].get('title') or ''}」吗？方便时同步一下进展，需要帮助也可以直接说。",
                         "link": proactive._link(snap, "task", doing[0]["id"])},
                        m["id"], [("remind_owner", {"task_id": doing[0]["id"]})]))
    return out


@rule("deadline_near")
def deadline_near(snap):
    """限时项目距截止 72 / 24 / 6 小时，仍有未完成的关键任务（关键路径上的任务）。每个时间点提醒一次。"""
    pc = snap["project_conf"]
    if not pc.get("timed") or not pc.get("deadline_ts"):
        return []
    left = float(pc["deadline_ts"]) - snap["now"]
    mark = next((h for h in DEADLINE_MARKS if 0 < left <= h * HOURS), None)
    _, chain = critical_path(snap)
    if not mark or not chain:
        return []
    by_id = {t["id"]: t for t in snap["tasks"]}
    head = by_id[chain[0]]
    return [_sig(snap, "deadline_near", {"kind": "project", "id": snap["project"]}, {6: "high", 24: "warn"}.get(mark, "info"),
                 {"headline": f"距截止不到 {mark} 小时", "mark": mark, "tasks": chain, "task_id": head["id"], "title": head.get("title") or "",
                  "body": f"还有 {len(chain)} 个关键任务未完成，截止时间 {_when(float(pc['deadline_ts']))}。",
                  "link": proactive._link(snap, "task", head["id"])},
                 f"h{mark}")]


# ---------------- 团队级规则：费用异常 ----------------
@rule("cost_anomaly")
def cost_anomaly(snap):
    """用量达到预算的 80%（总预算、每日、每周）；某成员本周用量是团队中位数的 3 倍以上；TokenDance 余额不足或需要重新授权。"""
    if "cost" not in snap:
        return []
    c, conf, out = snap["cost"], snap["settings"], []
    pct = float(conf["budget_pct"]) / 100
    for key, used, total, label in (("budget", c["spent"], c["total"], "总预算"), ("daily", c["today"], float(conf["daily_budget_cny"]), "今日预算"),
                                    ("weekly", c["week"], float(conf["weekly_budget_cny"]), "本周预算")):
        if total > 0 and used >= pct * total:
            out.append(_sig(snap, "cost_anomaly", {"kind": "cost", "id": key}, "high" if used >= total else "warn",
                            {"headline": f"费用提醒：已用{label}的 {round(used / total * 100)}%", "used": round(used, 2), "total": round(total, 2),
                             "body": f"已用 {round(used, 2)} 元 / {label} {round(total, 2)} 元。", "link": "/app#team-settings/usage"},
                            key, [("open_topup", {})]))
    week = {mid: v for mid, v in c["members_week"].items() if v > 0}
    if len(week) >= 3:
        median = statistics.median(week.values())
        names = {m["id"]: m["name"] for m in snap["members"]}
        for mid, v in week.items():
            if median > 0 and v >= float(conf["member_cost_factor"]) * median and v >= 1:
                out.append(_sig(snap, "cost_anomaly", {"kind": "cost", "id": f"member:{mid}"}, "warn",
                                {"headline": f"用量偏高：{names.get(mid, '成员')}", "member_id": mid, "used": round(v, 2), "median": round(median, 2),
                                 "body": f"本周用量 {round(v, 2)} 元，是团队中位数（{round(median, 2)} 元）的 {round(v / median, 1)} 倍。",
                                 "link": "/app#team-settings/usage"},
                                f"member:{mid}", [("open_topup", {})]))
    td = c.get("tokendance") or {}
    floor = float(conf["tokendance_min_balance"])
    if td.get("error"):
        out.append(_sig(snap, "cost_anomaly", {"kind": "cost", "id": "tokendance"}, "high",
                        {"headline": "TokenDance 需要处理", "body": "TokenDance 余额不足或授权已失效，请到团队设置 → 模型账户重新授权或充值。",
                         "link": "/app#team-settings/model"}, "tokendance", [("open_topup", {})]))
    elif floor > 0 and td.get("balance") is not None and float(td["balance"]) < floor:
        out.append(_sig(snap, "cost_anomaly", {"kind": "cost", "id": "tokendance"}, "warn",
                        {"headline": "TokenDance 余额偏低", "balance": td["balance"],
                         "body": f"余额 {td['balance']} 元，低于设定的 {floor:g} 元。", "link": "/app#team-settings/model"},
                        "tokendance", [("open_topup", {})]))
    return out


proactive.TEAM_RULES.add("cost_anomaly")


# ---------------- 快照补充 ----------------
def extend_snapshot(snap):
    """给项目快照补上雷达规则需要的数据（只读）。"""
    now = snap["now"]
    with store.project_scope(snap["project"]):
        cfg = store.conf()
        snap["project_conf"] = {"deadline_ts": cfg.get("deadline_ts"), "timed": bool(cfg.get("timed"))}
        snap["status_events"] = store.rows("SELECT task_id,kind,ts FROM events WHERE task_id IS NOT NULL "
                                           "AND kind IN ('todo','doing','review','done','blocked') ORDER BY id")
        snap["contracts"] = store.rows("SELECT id,task_id,title,state,created FROM contracts WHERE state='proposed'")
        activity = {}
        for sql in ("SELECT member_id AS m, MAX(ts) AS ts FROM events WHERE member_id IS NOT NULL GROUP BY member_id",
                    "SELECT member_id AS m, MAX(ts) AS ts FROM messages WHERE member_id IS NOT NULL GROUP BY member_id",
                    "SELECT agreed_by AS m, MAX(agreed_ts) AS ts FROM contracts WHERE agreed_by IS NOT NULL GROUP BY agreed_by",
                    "SELECT created_by AS m, MAX(created) AS ts FROM contracts WHERE created_by IS NOT NULL GROUP BY created_by"):
            for r in store.rows(sql):
                activity[r["m"]] = max(float(r["ts"] or 0), activity.get(r["m"], 0.0))
        snap["activity"] = activity
        paused = {(r["member_id"], r["node"]) for r in store.rows("SELECT member_id,node FROM executor_controls WHERE paused=1")}
        snap["online"] = {r["member_id"] for r in store.rows("SELECT member_id,node FROM agent_runtime WHERE accepting=1 AND seen>?", (now - 90,))
                          if (r["member_id"], r["node"]) not in paused and (r["member_id"], "") not in paused}
    with store.project_scope("default"):
        snap["members"] = store.rows("SELECT id,name,role,created_at FROM members WHERE role IN ('admin','member') ORDER BY id")
    return snap


def _local_day_start(now):
    t = time.localtime(now)
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))


def extend_team_snapshot(snap):
    """团队级快照：预算与用量（usage、members 是团队共享表）、TokenDance 最近一次读取到的状态。"""
    import budget
    now = snap["now"]
    with store.project_scope("default"):
        s = budget.summary()
        today = _local_day_start(now)
        week = today - time.localtime(now).tm_wday * 86400
        sums = store.row("SELECT COALESCE(SUM(CASE WHEN ts>=? THEN cost ELSE 0 END),0) AS d,"
                         "COALESCE(SUM(CASE WHEN ts>=? THEN cost ELSE 0 END),0) AS w FROM usage WHERE payer IS NULL", (today, week))
        per = {r["member_id"]: float(r["c"] or 0) for r in store.rows(
            "SELECT member_id, SUM(cost) AS c FROM usage WHERE ts>=? AND payer IS NULL GROUP BY member_id", (week,))}
        health = store.conf().get("tokendance_health") or {}
    snap["cost"] = {"spent": float(s["spent"] or 0), "total": float(s["total"] or 0), "today": float(sums["d"]), "week": float(sums["w"]),
                    "members_week": per, "tokendance": health if isinstance(health, dict) else {}}
    return snap


proactive.SNAPSHOT_HOOKS.append(extend_snapshot)
proactive.TEAM_SNAPSHOT_HOOKS.append(extend_team_snapshot)


# ---------------- 接口 ----------------
def _is_lead():
    import projects
    return g.me["role"] == "admin" or g.me["id"] == projects.owner_id()


RANK = {"high": 3, "warn": 2, "info": 1}


def _my_notification(sid):
    with store.project_scope("default"):
        r = store.row("SELECT id FROM notifications WHERE member_id=? AND (signal_id=? OR items LIKE ?) ORDER BY id DESC LIMIT 1",
                      (g.me["id"], sid, f'%"signal": {int(sid)},%'))
    return r["id"] if r else None


@bp.get("/api/radar")
@member_required()
def radar():
    """首屏项目雷达：当前项目与团队级（费用）的 open 风险信号中最严重的 3 条。只给管理员和团队所有者。"""
    if not _is_lead():
        return fail("项目雷达只对团队所有者和管理员开放", 403)
    import actions
    project = store.project_id()
    rows = [s for s in proactive.open_signals(project) if s["type"] in notify.TYPES and set(s["audience"]) & set(AUDIENCE)]
    if project != "default":
        rows += [s for s in proactive.open_signals("default") if s["type"] in proactive.TEAM_RULES]
    rows.sort(key=lambda s: (RANK.get(s["severity"], 0), s["updated_at"] or 0), reverse=True)
    items = []
    for s in rows[:3]:
        headline, body = notify._text(SimpleNamespace(type=s["type"], evidence=s["evidence"]))
        primary = next((a for a in s["actions"] if a.get("name") in actions.ACTIONS), None)
        spec = actions.ACTIONS.get((primary or {}).get("name"), {})
        items.append({"signal": s["id"], "type": s["type"], "severity": s["severity"], "title": headline, "body": body,
                      "link": s["evidence"].get("link", ""), "notification": _my_notification(s["id"]),
                      "action": {"name": primary["name"], "label": spec.get("label", "")} if primary and actions._allowed(spec) else None})
    return ok(items=items, total=len(rows))


@bp.get("/api/proactive/settings")
@member_required(admin=True)
def settings_get():
    conf = proactive.settings()
    return ok(settings={k: conf[k] for k in THRESHOLDS},
              fields=[{"key": k, "label": v[3], "min": v[1], "max": v[2]} for k, v in THRESHOLDS.items()])


@bp.post("/api/proactive/settings")
@member_required(admin=True)
def settings_set():
    d = request.get_json(silent=True) or {}
    clean = {}
    for k, v in d.items():
        if k not in THRESHOLDS:
            return fail(f"不支持的阈值：{k}")
        lo, hi = THRESHOLDS[k][1], THRESHOLDS[k][2]
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not lo <= v <= hi:
            return fail(f"「{THRESHOLDS[k][3]}」应在 {lo:g} 到 {hi:g} 之间")
        clean[k] = v
    with store.project_scope("default"):
        own = store.conf().get("proactive") or {}
        store.set_cfg("proactive", {**(own if isinstance(own, dict) else {}), **clean})
    import humans
    humans.audit("proactive.settings", "proactive", clean)
    proactive.evaluate_team(store.team_id())   # 立即按新阈值重新评估，雷达与提醒马上反映
    conf = proactive.settings()
    return ok(settings={k: conf[k] for k in THRESHOLDS})


def _record_tokendance(info):
    """tokendance.status 读取到的余额与错误记到团队配置，供费用规则离线读取（评估时不访问网络）。"""
    try:
        balance = float(info["balance"]) if info.get("balance") not in (None, "") else None
    except (TypeError, ValueError):
        balance = None
    with store.project_scope("default"):
        store.set_cfg("tokendance_health", {"balance": balance, "error": bool(info.get("error")), "at": time.time()})

