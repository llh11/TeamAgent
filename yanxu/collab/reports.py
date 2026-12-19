"""AI 效能与贡献报告（第 22 步）。

只陈述数据：不评分、不排名、不做“AI 用得太多”之类的价值判断。无法确定的数据标为“未知”并说明原因；样本不足（少于 MIN_SAMPLE）显示“样本不足”。
数据来源：任务与状态日志（events）、提交与修订（file_history）、人工任务与提交（human_tasks / human_submissions）、
约定（contracts）、Relay 用量（usage，按 path 关联到任务）。
统计口径（METRIC_BASIS）：
- 交付周期：Agent 任务与人工任务从创建到验收通过（状态变为已完成）的小时数，取中位数；
- 一次通过率：已完成的 Agent 任务中，没有发生过“待验收 → 进行中/待开始”退回的比例；返工次数为这类退回的平均次数；
- 本地助手完成占比：已完成的 Agent 任务数 ÷（已完成的 Agent 任务数 + 已完成的人工任务数）；
- 每个通过验收的任务平均费用：统计范围内的模型费用 ÷ 已完成任务数（团队范围用全部用量，项目范围只用关联到该项目任务的用量）；
- 各模型对比：按用量记录关联到的任务统计每个模型的花费、调用次数，以及用过该模型的已完成任务的一次通过率。
人工修改比例：只在人工任务的提交来源（human / agent）可以区分、且样本足够时给出 = 人工提交数 ÷ 全部提交数；否则“未知”。
导出：Markdown、Word（docx）、PDF，另有「AI 使用说明」格式。docx / PDF 由本模块直接生成（无第三方依赖）：
docx 指定东亚字体；PDF 使用 Adobe-GB1 预置字体 STSong-Light（UniGB-UCS2-H 编码 + ToUnicode），中文可显示、可复制。
权限：团队所有者和管理员导出本团队报告；普通成员只能导出自己的部分；组织老板只导出组织报告，
员工个人明细默认只到团队聚合，团队设置允许时才显示到个人。每次导出都记审计。
"""
from __future__ import annotations

import datetime as dt
import io
import json
import statistics
import time
import zipfile
from xml.sax.saxutils import escape as xesc

from flask import Blueprint, Response, g, request

import store
from auth import fail, member_required, ok

bp = Blueprint("reports", __name__)
MIN_SAMPLE = 5
WEEKS = 8
UNKNOWN = "未知"
FEW = "样本不足"
DONE_STATES = ("todo", "doing", "review", "done", "blocked")
METRIC_BASIS = {
    "cycle_hours": "交付周期：从任务创建到验收通过的小时数（中位数），含 Agent 任务与人工任务。",
    "first_pass_rate": "一次通过率：已完成的 Agent 任务中没有被退回过（待验收 → 进行中/待开始）的比例。",
    "rework_avg": "返工次数：已完成的 Agent 任务平均被退回的次数。",
    "agent_share": "本地助手完成占比：已完成的 Agent 任务 ÷（已完成的 Agent 任务 + 已完成的人工任务）。",
    "cost_per_accepted": "每个通过验收的任务平均费用（元）：范围内模型费用 ÷ 已完成任务数。",
}
METRIC_NAMES = {"cycle_hours": "交付周期（小时，中位数）", "first_pass_rate": "一次通过率（%）", "rework_avg": "平均返工次数",
                "agent_share": "本地助手完成占比（%）", "cost_per_accepted": "每个通过验收的任务平均费用（元）"}


def _week(ts):
    d = dt.date.fromtimestamp(float(ts))
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def _json(raw, default):
    try:
        v = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return default
    return v if isinstance(v, type(default)) else default


# ---------------- 原始数据（只读） ----------------
def project_rows(pid, pname):
    """一个项目的任务事实：每个 Agent 任务的退回次数、完成时间；人工任务；按任务关联的用量。"""
    with store.project_scope(pid):
        tasks = store.rows("SELECT id,title,assignee,status,created_at,finished_at,skill FROM tasks WHERE status!='cancelled'")
        ev = store.rows("SELECT task_id,kind FROM events WHERE task_id IS NOT NULL AND kind IN ('todo','doing','review','done','blocked') ORDER BY id")
        humans = store.rows("SELECT id,assignee,status,created,finished FROM human_tasks WHERE status!='cancelled'")
        subs = store.rows("SELECT member_id,origin FROM human_submissions")
        contracts = store.rows("SELECT agreed_by FROM contracts WHERE agreed_by IS NOT NULL AND state IN ('agreed','superseded','done')")
        commits = store.rows("SELECT author,rev FROM file_history WHERE author IS NOT NULL")
        prs = store.rows("SELECT task_id,url,state FROM git_task_links WHERE kind='pr' AND url!='' ORDER BY updated")   # 第 26 步：外部 PR / MR
        selfrep = store.rows("SELECT member_id,task_id,client,tool,model,stage,no_ai,ts FROM ai_self_reports ORDER BY id")   # 第 27 步
    last, rework = {}, {}
    for e in ev:
        prev = last.get(e["task_id"])
        if prev == "review" and e["kind"] in ("doing", "todo"):
            rework[e["task_id"]] = rework.get(e["task_id"], 0) + 1
        last[e["task_id"]] = e["kind"]
    with store.project_scope("default"):
        use = store.rows("SELECT member_id,model,cost,path,ts FROM usage WHERE path LIKE ?", (f"/projects/{pid}/tasks/%",))
    task_models = {}
    for u in use:
        try:
            tid = int(u["path"].split("/")[4])
        except (IndexError, ValueError):
            continue
        task_models.setdefault(tid, set()).add(u["model"] or UNKNOWN)
    for t in tasks:
        t["rework"] = rework.get(t["id"], 0)
        t["project"], t["project_name"] = pid, pname
        t["models"] = sorted(task_models.get(t["id"], ()))
        t["prs"] = [{"url": p["url"], "state": p["state"]} for p in prs if p["task_id"] == t["id"]]
    titles = {t["id"]: t["title"] for t in tasks}
    for s in selfrep:
        s["task"], s["project_name"] = titles.get(s["task_id"], f"#{s['task_id']}"), pname
    return {"tasks": tasks, "humans": humans, "subs": subs, "contracts": contracts, "commits": commits, "usage": use,
            "self_reports": selfrep}


def team_rows(projects_filter=None):
    import projects
    out = {"projects": [], "tasks": [], "humans": [], "subs": [], "contracts": [], "commits": [], "task_usage": [], "self_reports": []}
    for p in projects.listing():
        if projects_filter is not None and p["id"] not in projects_filter:
            continue
        r = project_rows(p["id"], p["name"])
        out["projects"].append({"id": p["id"], "name": p["name"]})
        for k in ("tasks", "humans", "subs", "contracts", "commits", "self_reports"):
            out[k] += r[k]
        out["task_usage"] += r["usage"]
    with store.project_scope("default"):
        out["usage"] = store.rows("SELECT member_id,model,cost,path,ts FROM usage")
        out["members"] = store.rows("SELECT id,name,role FROM members WHERE role IN ('admin','member')")
        out["team_name"] = store.conf().get("team_name") or store.conf().get("project_name") or "团队"
    return out


# ---------------- 指标 ----------------
def _metric(value, n, fmt=lambda v: v):
    return {"value": fmt(value) if n >= MIN_SAMPLE and value is not None else FEW, "samples": n}


def metrics(tasks, humans, usage_cost):
    done = [t for t in tasks if t["status"] == "done" and t["finished_at"]]
    hdone = [h for h in humans if h["status"] == "done" and h["finished"]]
    cycles = [(float(t["finished_at"]) - float(t["created_at"] or t["finished_at"])) / 3600 for t in done] + \
             [(float(h["finished"]) - float(h["created"] or h["finished"])) / 3600 for h in hdone]
    first = sum(1 for t in done if not t["rework"])
    n_done = len(done) + len(hdone)
    return {
        "cycle_hours": _metric(statistics.median(cycles) if cycles else None, len(cycles), lambda v: round(v, 1)),
        "first_pass_rate": _metric(first * 100 / len(done) if done else None, len(done), lambda v: round(v)),
        "rework_avg": _metric(sum(t["rework"] for t in done) / len(done) if done else None, len(done), lambda v: round(v, 2)),
        "agent_share": _metric(len(done) * 100 / n_done if n_done else None, n_done, lambda v: round(v)),
        "cost_per_accepted": _metric(usage_cost / n_done if n_done else None, n_done, lambda v: round(v, 2)),
    }


def weekly(tasks, humans, usage, now, weeks=WEEKS):
    out = []
    start = now - weeks * 7 * 86400
    for i in range(weeks):
        a, b = start + i * 7 * 86400, start + (i + 1) * 7 * 86400
        ts = [t for t in tasks if t["finished_at"] and a <= float(t["finished_at"]) < b]
        hs = [h for h in humans if h["finished"] and a <= float(h["finished"]) < b]
        cost = sum(float(u["cost"] or 0) for u in usage if a <= float(u["ts"] or 0) < b)
        m = metrics(ts, hs, cost)
        out.append({"week": _week(a), **{k: v["value"] for k, v in m.items()}})
    return out


def model_table(tasks, usage):
    by = {}
    for u in usage:
        x = by.setdefault(u["model"] or UNKNOWN, {"model": u["model"] or UNKNOWN, "calls": 0, "cost": 0.0})
        x["calls"] += 1
        x["cost"] += float(u["cost"] or 0)
    for m, x in by.items():
        used = [t for t in tasks if t["status"] == "done" and m in t["models"]]
        x["cost"] = round(x["cost"], 2)
        x["first_pass_rate"] = _metric(sum(1 for t in used if not t["rework"]) * 100 / len(used) if used else None, len(used), round)["value"]
        x["samples"] = len(used)
    return sorted(by.values(), key=lambda x: -x["cost"])


def member_part(mid, d):
    """一个成员的部分：只统计数据，不评价。"""
    tasks = [t for t in d["tasks"] if t["assignee"] == mid]
    humans = [h for h in d["humans"] if h["assignee"] == mid]
    use = [u for u in d["usage"] if u["member_id"] == mid]
    subs = [s for s in d["subs"] if s["member_id"] == mid]
    known = [s for s in subs if s.get("origin") in ("human", "agent")]
    if len(known) >= MIN_SAMPLE:
        ratio = {"value": round(sum(1 for s in known if s["origin"] == "human") * 100 / len(known)),
                 "method": "人工任务的提交中，来源为“人工”的提交数 ÷ 全部提交数（Agent 代办提交记为 Agent）。"}
    else:
        ratio = {"value": UNKNOWN, "method": "人工任务提交不足 5 次或无法区分来源；Agent 任务的改动无法可靠拆分人工与 AI，因此不估算。"}
    done = [t for t in tasks if t["status"] == "done"]
    return {"member_id": mid, "tasks": {"done": len(done) + sum(1 for h in humans if h["status"] == "done"),
                                        "in_progress": sum(1 for t in tasks if t["status"] in ("todo", "doing", "review", "blocked")) +
                                        sum(1 for h in humans if h["status"] in ("todo", "doing", "submitted", "rework")),
                                        "reworks": sum(t["rework"] for t in tasks)},
            "contracts_confirmed": sum(1 for c in d["contracts"] if c["agreed_by"] == mid),
            "commits": sum(1 for c in d["commits"] if c["author"] == mid),
            "revisions": sum(1 for c in d["commits"] if c["author"] == mid and int(c["rev"] or 0) > 1),
            "acceptance": {"first_pass": sum(1 for t in done if not t["rework"]), "after_rework": sum(1 for t in done if t["rework"])},
            "ai": {"calls": len(use), "models": sorted({u["model"] or UNKNOWN for u in use}), "cost": round(sum(float(u["cost"] or 0) for u in use), 2)},
            "prs": [dict(p, task=t["title"], project=t["project_name"]) for t in tasks for p in t.get("prs", [])],
            # 第 27 步：外部工具的 AI 使用自述（未经 Relay 记录，报告中标注“自述”）
            "self_reports": [{"task": s["task"], "project": s["project_name"], "client": s["client"], "tool": s["tool"],
                              "model": s["model"], "stage": s["stage"], "no_ai": bool(s["no_ai"])}
                             for s in d.get("self_reports", []) if s["member_id"] == mid],
            "human_edit_ratio": ratio}


def team_report(now=None, member=None):
    """member=None：整个团队；member=<id>：只含该成员自己的部分（普通成员导出时）。"""
    now = float(now if now is not None else time.time())
    d = team_rows()
    names = {m["id"]: m["name"] for m in d["members"]}
    mids = [member] if member else [m["id"] for m in d["members"]]
    parts = [dict(member_part(m, d), name=names.get(m, UNKNOWN)) for m in mids]
    rep = {"kind": "team", "team": d["team_name"], "generated": now, "members": parts, "basis": METRIC_BASIS, "min_sample": MIN_SAMPLE}
    if member:
        return rep
    total_cost = sum(float(u["cost"] or 0) for u in d["usage"])
    rep["team_metrics"] = metrics(d["tasks"], d["humans"], total_cost)
    rep["team_weekly"] = weekly(d["tasks"], d["humans"], d["usage"], now)
    rep["models"] = model_table(d["tasks"], d["task_usage"])
    rep["projects"] = []
    for p in d["projects"]:
        ts = [t for t in d["tasks"] if t["project"] == p["id"]]
        pu = [u for u in d["task_usage"] if u["path"].startswith(f"/projects/{p['id']}/")]
        rep["projects"].append({"id": p["id"], "name": p["name"], "metrics": metrics(ts, [], sum(float(u["cost"] or 0) for u in pu)),
                                "weekly": weekly(ts, [], pu, now)})
    rep["total_cost"] = round(total_cost, 2)
    import policy
    try:
        rep["policy"] = policy.report_info(now)   # 第 24 步：策略生效的时间段与期间的模型分布
    except Exception:   # 策略信息读取失败不影响报告
        rep["policy"] = None
    return rep


def skill_practices(tasks, team_name):
    """可以推广的做法：某类任务（skill）一次通过率，样本足够时才列出；只陈述数据。"""
    by = {}
    for t in tasks:
        if t["status"] == "done" and t.get("skill"):
            by.setdefault(t["skill"], []).append(t)
    out = []
    for skill, ts in by.items():
        if len(ts) >= MIN_SAMPLE:
            rate = round(sum(1 for t in ts if not t["rework"]) * 100 / len(ts))
            out.append({"team": team_name, "skill": skill, "first_pass_rate": rate, "samples": len(ts),
                        "statement": f"{team_name} 的「{skill}」类任务一次通过率 {rate}%（{len(ts)} 个样本）"})
    return out


def org_report(oid, now=None):
    import accounts
    import orgs as org
    now = float(now if now is not None else time.time())
    teams, practices = [], []
    for tid in org.org_teams(oid):
        with store.team_scope(tid):
            rep = team_report(now)
            with store.project_scope("default"):
                share = bool(store.conf().get("report_share_individuals"))
            d = team_rows()
        practices += skill_practices(d["tasks"], rep["team"])
        entry = {"team": rep["team"], "metrics": rep["team_metrics"], "weekly": rep["team_weekly"], "cost": rep["total_cost"],
                 "models": rep["models"], "individuals_shared": share}
        if share:
            entry["members"] = rep["members"]
        else:   # 只到团队层面的聚合
            entry["members_aggregate"] = {"members": len(rep["members"]),
                                          "done": sum(m["tasks"]["done"] for m in rep["members"]),
                                          "in_progress": sum(m["tasks"]["in_progress"] for m in rep["members"]),
                                          "ai_calls": sum(m["ai"]["calls"] for m in rep["members"])}
        teams.append(entry)
    goals = []
    with accounts.registry() as c:
        for gl in org._rows(c, "SELECT id,name FROM goals WHERE org=? AND state='active'", (oid,)):
            links = org._rows(c, "SELECT team,project FROM goal_projects WHERE goal=?", (gl["id"],))
            ts, hs, cost = [], [], 0.0
            for l in links:
                if l["team"] not in org.org_teams(oid):
                    continue
                with store.team_scope(l["team"]):
                    r = project_rows(l["project"], "")
                ts += r["tasks"]
                hs += r["humans"]
                cost += sum(float(u["cost"] or 0) for u in r["usage"])
            goals.append({"name": gl["name"], "metrics": metrics(ts, hs, cost)})
    return {"kind": "org", "generated": now, "teams": teams, "goals": goals, "practices": practices, "basis": METRIC_BASIS,
            "min_sample": MIN_SAMPLE, "total_cost": round(sum(t["cost"] for t in teams), 2)}


# ---------------- 文档模型 → Markdown / docx / PDF ----------------
def _fmt(v):
    return str(v) if v is not None else UNKNOWN


def _metric_rows(m):
    return [[METRIC_NAMES[k], _fmt(m[k]["value"]), str(m[k]["samples"])] for k in METRIC_NAMES]


def blocks(rep, kind="report"):
    """报告 → 文档块：('h1'|'h2'|'p', 文本) 或 ('table', 表头, 行)。"""
    when = dt.datetime.fromtimestamp(rep["generated"]).strftime("%Y-%m-%d %H:%M")
    if kind == "ai_usage":
        return ai_usage_blocks(rep, when)
    out = [("h1", f"AI 效能与贡献报告 · {rep.get('team') or '组织'}"), ("p", f"生成时间：{when}。只陈述数据，不评分、不排名。样本少于 {rep['min_sample']} 个时显示“样本不足”。")]
    if rep["kind"] == "team":
        if "team_metrics" in rep:
            out += [("h2", "团队 AI 效能"), ("table", ["指标", "数值", "样本数"], _metric_rows(rep["team_metrics"]))]
            out += [("h2", "按周趋势"), ("table", ["周"] + [METRIC_NAMES[k] for k in METRIC_NAMES],
                                          [[w["week"]] + [_fmt(w[k]) for k in METRIC_NAMES] for w in rep["team_weekly"]])]
            for p in rep["projects"]:
                out += [("h2", f"项目：{p['name']}"), ("table", ["指标", "数值", "样本数"], _metric_rows(p["metrics"]))]
            out += [("h2", "各模型花费与通过率"), ("table", ["模型", "调用次数", "花费（元）", "一次通过率（%）", "样本数"],
                                                [[x["model"], str(x["calls"]), str(x["cost"]), _fmt(x["first_pass_rate"]), str(x["samples"])] for x in rep["models"]])]
        out += [("h2", "成员贡献（按成员汇总，不排名）"),
                ("table", ["成员", "完成", "进行中", "退回次数", "确认约定", "提交", "修订", "一次通过", "退回后通过", "AI 调用", "使用的模型", "花费（元）", "人工修改比例"],
                 [[m["name"], str(m["tasks"]["done"]), str(m["tasks"]["in_progress"]), str(m["tasks"]["reworks"]), str(m["contracts_confirmed"]),
                   str(m["commits"]), str(m["revisions"]), str(m["acceptance"]["first_pass"]), str(m["acceptance"]["after_rework"]),
                   str(m["ai"]["calls"]), "、".join(m["ai"]["models"]) or "无", str(m["ai"]["cost"]), _fmt(m["human_edit_ratio"]["value"])]
                  for m in sorted(rep["members"], key=lambda x: x["member_id"])])]
        out.append(("p", "人工修改比例算法：" + (rep["members"][0]["human_edit_ratio"]["method"] if rep["members"] else "无成员。")))
        out += _self_report_blocks(rep["members"])
        prs = [(m["name"], p) for m in rep["members"] for p in m.get("prs", [])]
        if prs:
            out += [("h2", "外部仓库的 PR / MR（证据）"), ("table", ["成员", "任务", "状态", "链接"],
                                                    [[n, p["task"], "已合并" if p["state"] == "merged" else p["state"], p["url"]] for n, p in prs])]
    else:
        for t in rep["teams"]:
            out += [("h2", f"团队：{t['team']}（费用 {t['cost']} 元）"), ("table", ["指标", "数值", "样本数"], _metric_rows(t["metrics"]))]
            if t["individuals_shared"]:
                out.append(("table", ["成员", "完成", "进行中", "AI 调用", "花费（元）"],
                            [[m["name"], str(m["tasks"]["done"]), str(m["tasks"]["in_progress"]), str(m["ai"]["calls"]), str(m["ai"]["cost"])] for m in t["members"]]))
            else:
                a = t["members_aggregate"]
                out.append(("p", f"成员明细只显示到团队聚合（团队未允许显示个人）：{a['members']} 名成员，完成 {a['done']} 个、进行中 {a['in_progress']} 个任务，AI 调用 {a['ai_calls']} 次。"))
        for gl in rep["goals"]:
            out += [("h2", f"目标：{gl['name']}"), ("table", ["指标", "数值", "样本数"], _metric_rows(gl["metrics"]))]
        out += [("h2", "可以推广的做法（只陈述数据）")] + ([("p", p["statement"]) for p in rep["practices"]] or [("p", FEW + "：还没有样本足够的任务类型。")])
    pol = rep.get("policy")
    if pol:
        allowed = pol["allowed"] if isinstance(pol["allowed"], str) else "、".join(pol["allowed"])
        out += [("h2", "模型与预算策略"), ("p", f"当前允许的模型：{allowed}；月度预算：{pol['monthly_budget'] or '未设置'} 元；达到预算时：{pol['on_full']}。")]
        if pol["periods"]:
            fmt = lambda ts: dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
            out.append(("table", ["生效时间段", "层级", "允许的模型", "期间实际使用（模型：次数 / 元）"],
                        [[f"{fmt(p['from'])} 至 {fmt(p['to'])}", p["scope"], p["allowed"] if isinstance(p["allowed"], str) else "、".join(p["allowed"]),
                          "；".join(f"{x['model']}：{x['n']} 次 / {x['cost']} 元" for x in p["models"]) or "无调用"] for p in pol["periods"]]))
    out += [("h2", "统计口径")] + [("p", v) for v in METRIC_BASIS.values()]
    return out


def _self_report_blocks(members):
    rows = [[m["name"], s["project"], s["task"], s["client"] or "外部工具",
             "未使用 AI" if s["no_ai"] else s["tool"], "—" if s["no_ai"] else s["model"], s["stage"] or "—", "自述"]
            for m in members for s in m.get("self_reports", [])]
    if not rows:
        return []
    return [("h2", "AI 使用自述（自述）"),
            ("p", "以下内容由成员通过外部 AI 编程工具提交成果时自行填写，未经 Relay 记录，仅作说明，不计入模型调用次数和花费。"),
            ("table", ["成员", "项目", "任务", "客户端", "工具", "模型", "环节", "来源"], rows)]


def ai_usage_blocks(rep, when):
    """「AI 使用说明」：使用的工具和模型、用在哪些环节、人工如何把关、证据清单。"""
    members = rep.get("members") or [m for t in rep.get("teams", []) for m in t.get("members", [])]
    models = sorted({m for x in members for m in x["ai"]["models"]}) or sorted({x["model"] for t in rep.get("teams", [rep]) for x in t.get("models", [])})
    calls = sum(x["ai"]["calls"] for x in members) if members else sum(t.get("members_aggregate", {}).get("ai_calls", 0) for t in rep.get("teams", []))
    selfs = [s for x in members for s in x.get("self_reports", []) if not s["no_ai"]]
    ext = sorted({f"{s['tool']}（{s['model']}）" for s in selfs})
    return [("h1", "AI 使用说明"), ("p", f"生成时间：{when}。本说明用于向客户或合作方说明本项目中 AI 的使用情况。"),
            ("h2", "使用的工具和模型"), ("p", "TeamAgent 协作中台与本地助手（Agent）；模型：" + ("、".join(models) or UNKNOWN) + f"；共 {calls} 次模型调用。"
                                         + ("外部 AI 编程工具（自述）：" + "、".join(ext) + "。" if ext else "")),
            ("h2", "用在哪些环节"), ("p", "任务拆解与规划、Agent 任务的编码与文档起草、独立 Agent 审核、简报与提醒的文字整理。"),
            ("h2", "人工如何把关"), ("p", "任务分工由负责人确认；Agent 产出经独立审核与负责人逐项验收后才算完成；对外动作（提交、认领、发消息）都由成员本人确认。"),
            ("h2", "证据清单"), ("p", "任务状态日志、提交与修订记录（含作者与版本）、审核与验收记录、Relay 模型用量记录（模型、调用次数、费用）"
                                     + ("、成员提交成果时的 AI 使用自述（标注“自述”）" if selfs else "") + "。")] + _self_report_blocks(members)


def to_markdown(bl):
    out = []
    for b in bl:
        if b[0] == "h1":
            out.append(f"# {b[1]}\n")
        elif b[0] == "h2":
            out.append(f"\n## {b[1]}\n")
        elif b[0] == "p":
            out.append(f"{b[1]}\n")
        else:
            out.append("| " + " | ".join(b[1]) + " |\n|" + "---|" * len(b[1]) + "\n" + "".join("| " + " | ".join(c.replace("|", "／") for c in r) + " |\n" for r in b[2]))
    return "\n".join(out)


def _run(text, bold=False, size=None):
    props = '<w:rFonts w:ascii="Arial" w:hAnsi="Arial" w:eastAsia="SimSun"/>' + ("<w:b/>" if bold else "") + (f'<w:sz w:val="{size}"/>' if size else "")
    return f'<w:r><w:rPr>{props}</w:rPr><w:t xml:space="preserve">{xesc(text)}</w:t></w:r>'


def to_docx(bl):
    body = []
    for b in bl:
        if b[0] in ("h1", "h2"):
            body.append(f"<w:p>{_run(b[1], True, 32 if b[0] == 'h1' else 26)}</w:p>")
        elif b[0] == "p":
            body.append(f"<w:p>{_run(b[1])}</w:p>")
        else:
            rows = [b[1]] + b[2]
            cells = "".join("<w:tr>" + "".join(f"<w:tc><w:p>{_run(c, i == 0, 18)}</w:p></w:tc>" for c in r) + "</w:tr>" for i, r in enumerate(rows))
            body.append('<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/><w:tblW w:w="0" w:type="auto"/><w:tblBorders>'
                        + "".join(f'<w:{s} w:val="single" w:sz="4" w:space="0" w:color="999999"/>' for s in ("top", "left", "bottom", "right", "insideH", "insideV"))
                        + f"</w:tblBorders></w:tblPr>{cells}</w:tbl><w:p/>")
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           f'<w:body>{"".join(body)}<w:sectPr><w:pgSz w:w="16838" w:h="11906" w:orient="landscape"/><w:pgMar w:top="1000" w:right="1000" w:bottom="1000" w:left="1000"/></w:sectPr></w:body></w:document>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", doc)
    return buf.getvalue()


def _w(ch, size):
    return size if ord(ch) > 0x2E7F else size * 0.5


def _wrap(text, size, width):
    lines, cur, w = [], "", 0.0
    for ch in text:
        cw = _w(ch, size)
        if w + cw > width and cur:
            lines.append(cur)
            cur, w = "", 0.0
        cur += ch
        w += cw
    return lines + [cur]


def _hex(text):
    return "".join(f"{ord(c):04X}" if ord(c) <= 0xFFFF else "003F" for c in text)


def to_pdf(bl):
    """A4 横向；中文使用 Adobe-GB1 预置字体 STSong-Light（不嵌入），附 ToUnicode 以便复制和检索。"""
    W, H, M = 842, 595, 40
    lines = []
    for b in bl:
        if b[0] in ("h1", "h2"):
            size = 16 if b[0] == "h1" else 13
            lines += [(size, s) for s in _wrap(b[1], size, W - 2 * M)] + [(4, "")]
        elif b[0] == "p":
            lines += [(10, s) for s in _wrap(b[1], 10, W - 2 * M)]
        else:
            for r in [b[1]] + b[2]:
                lines += [(9, s) for s in _wrap(" ｜ ".join(r), 9, W - 2 * M)]
            lines.append((4, ""))
    pages, cur, y = [], [], H - M
    for size, text in lines:
        if y - size * 1.5 < M:
            pages.append(cur)
            cur, y = [], H - M
        y -= size * 1.5
        if text:
            cur.append(f"BT /F1 {size} Tf {M} {y:.1f} Td <{_hex(text)}> Tj ET")
    pages.append(cur)
    objs = []

    def add(body):
        objs.append(body)
        return len(objs)
    tounicode = b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def " \
                b"/CMapName /Adobe-Identity-UCS def /CMapType 2 def 1 begincodespacerange <0000> <FFFF> endcodespacerange " \
                b"1 beginbfrange <0000> <FFFF> <0000> endbfrange endcmap CMapName currentdict /CMap defineresource pop end end"
    cat, pages_id = add(None), add(None)
    desc = add(b"<< /Type /FontDescriptor /FontName /STSong-Light /Flags 6 /FontBBox [-25 -254 1000 880] /ItalicAngle 0 /Ascent 880 "
               b"/Descent -120 /CapHeight 880 /StemV 93 >>")
    cid = add(b"<< /Type /Font /Subtype /CIDFontType0 /BaseFont /STSong-Light /CIDSystemInfo << /Registry (Adobe) /Ordering (GB1) /Supplement 4 >> "
              b"/FontDescriptor " + f"{desc} 0 R".encode() + b" /DW 1000 /W [1 95 500] >>")
    tu = add(b"<< /Length " + str(len(tounicode)).encode() + b" >>\nstream\n" + tounicode + b"\nendstream")
    font = add(b"<< /Type /Font /Subtype /Type0 /BaseFont /STSong-Light-UniGB-UCS2-H /Encoding /UniGB-UCS2-H /DescendantFonts ["
               + f"{cid} 0 R".encode() + b"] /ToUnicode " + f"{tu} 0 R".encode() + b" >>")
    kids = []
    for ops in pages:
        data = "\n".join(ops).encode("ascii")
        content = add(b"<< /Length " + str(len(data)).encode() + b" >>\nstream\n" + data + b"\nendstream")
        kids.append(add(f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {W} {H}] /Resources << /Font << /F1 {font} 0 R >> >> /Contents {content} 0 R >>".encode()))
    objs[cat - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode()
    objs[pages_id - 1] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>".encode()
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets))
    out.write(f"trailer\n<< /Size {len(objs) + 1} /Root {cat} 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


MIME = {"md": ("text/markdown; charset=utf-8", "md"), "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", "docx"),
        "pdf": ("application/pdf", "pdf")}


def render(rep, fmt, kind):
    bl = blocks(rep, kind)
    if fmt == "md":
        return to_markdown(bl).encode("utf-8")
    if fmt == "docx":
        return to_docx(bl)
    return to_pdf(bl)


def _send(data, fmt, name):
    mime, ext = MIME[fmt]
    r = Response(data, mimetype=mime)
    r.headers["Content-Disposition"] = f"attachment; filename=\"report.{ext}\"; filename*=UTF-8''{name}.{ext}"
    return r


def _args():
    fmt = request.args.get("format", "json")
    kind = request.args.get("kind", "report")
    if fmt not in ("json", "md", "docx", "pdf") or kind not in ("report", "ai_usage"):
        raise ValueError("格式应为 json / md / docx / pdf，类型应为 report / ai_usage")
    return fmt, kind


# ---------------- 接口 ----------------
@bp.get("/api/reports/team")
@member_required()
def team_report_api():
    """团队所有者和管理员：整个团队；普通成员：只能自己的部分（指定别人返回 403）。每次导出记审计。"""
    import projects
    try:
        fmt, kind = _args()
    except ValueError as e:
        return fail(str(e))
    lead = g.me["role"] == "admin" or g.me["id"] == projects.owner_id()
    want = request.args.get("member")
    if want not in (None, "") and (not str(want).isdigit() or (int(want) != g.me["id"] and not lead)):
        return fail("普通成员只能导出自己的部分", 403)
    member = int(want) if want not in (None, "") else (None if lead else g.me["id"])
    rep = team_report(member=member)
    with store.project_scope("default"):
        store.run("INSERT INTO report_exports(member_id,scope,target,format,kind,ts) VALUES(?,?,?,?,?,?)",
                  (g.me["id"], "member" if member else "team", str(member or ""), fmt, kind, time.time()))
    if fmt == "json":
        return ok(report=rep)
    return _send(render(rep, fmt, kind), fmt, "AI%E6%95%88%E8%83%BD%E6%8A%A5%E5%91%8A")


@bp.post("/api/reports/settings")
@member_required(admin=True)
def report_settings():
    """团队设置：是否允许组织报告显示到个人。默认不允许。"""
    share = bool((request.get_json(silent=True) or {}).get("share_individuals"))
    with store.project_scope("default"):
        store.set_cfg("report_share_individuals", share)
    store.event(g.me["id"], "settings", "允许组织报告显示成员个人明细" if share else "组织报告只显示团队聚合")
    return ok(share_individuals=share)


@bp.get("/api/reports/settings")
@member_required()
def report_settings_get():
    with store.project_scope("default"):
        return ok(share_individuals=bool(store.conf().get("report_share_individuals")))


@bp.get("/api/orgs/<oid>/report")
def org_report_api(oid):
    import accounts
    import orgs as org
    got, err = org._org_access(oid)
    if err:
        return err
    try:
        fmt, kind = _args()
    except ValueError as e:
        return fail(str(e))
    rep = org._safe(org_report(oid))
    with accounts.registry(True) as c:
        c.execute("INSERT INTO org_report_exports(org,account,format,kind,ts) VALUES(?,?,?,?,?)", (oid, got[2], fmt, kind, time.time()))
    if fmt == "json":
        return ok(report=rep)
    return _send(render(rep, fmt, kind), fmt, "%E7%BB%84%E7%BB%87AI%E6%95%88%E8%83%BD%E6%8A%A5%E5%91%8A")
