"""第 34 步：智能组织指标。

五项指标按团队或项目、日/周/月统计；口径沿用 pilot.py：正式视图只统计真实数据，
合成/演示项目（项目设置 synthetic_demo=true）单独切换查看。样本不足（< MIN_SAMPLE）时不显示比例。
每个数字都带分子、分母和明细；不做排名和个人绩效打分。
"""
import csv
import io
import time

from flask import Blueprint, Response, request

import store
from auth import fail, member_required, ok

bp = Blueprint("org_metrics", __name__)
MIN_SAMPLE = 5
FEW = "样本不足，继续观察"
NO_DATA = "暂无数据"
PERIODS = {"day": 86400, "week": 7 * 86400, "month": 30 * 86400}
NAMES = {"daa": "日活智能体数", "agent_share": "智能体承担率", "first_pass": "一次验收通过率",
         "rework_rate": "返工率", "per_yuan": "每元产出（任务/元）", "memory_reuse": "组织记忆复用次数"}


def _ratio(num, den, items, pct=True, digits=0):
    if den == 0:
        return {"value": NO_DATA, "num": num, "den": den, "missing": 0, "items": items}
    if den < MIN_SAMPLE:
        return {"value": FEW, "num": num, "den": den, "missing": 0, "items": items}
    v = num * 100 / den if pct else num / den
    return {"value": round(v, digits) if digits else round(v), "num": num, "den": den, "missing": 0, "items": items}


def compute(tasks, actions, cost, refs, since, until):
    """纯函数。tasks: [{id, project, title, status, finished_at, rework, by_agent}]；
    actions: [{agent_id, ts}]；cost: 区间内模型费用（元）；refs: 引用记录列表，None 表示还没有引用记录。"""
    done = [t for t in tasks if t["status"] == "done" and t.get("finished_at") and since <= t["finished_at"] < until]
    ref = lambda t: {"project": t["project"], "task": t["id"], "title": t.get("title", "")}
    days = {}
    for a in actions:
        if since <= a["ts"] < until:
            days.setdefault(int(a["ts"] // 86400), set()).add(a["agent_id"])
    daa_items = [{"day": time.strftime("%Y-%m-%d", time.gmtime(d * 86400)), "agents": len(s)} for d, s in sorted(days.items())]
    daa_val = round(sum(len(s) for s in days.values()) / len(days), 1) if days else NO_DATA
    agent = [t for t in done if t.get("by_agent")]
    first = [t for t in done if not t.get("rework")]
    back = [t for t in done if t.get("rework")]
    out = {
        "daa": {"value": daa_val, "num": sum(len(s) for s in days.values()), "den": len(days), "missing": 0, "items": daa_items},
        "agent_share": _ratio(len(agent), len(done), [ref(t) for t in agent]),
        "first_pass": _ratio(len(first), len(done), [ref(t) for t in first]),
        "rework_rate": _ratio(len(back), len(done), [ref(t) for t in back]),
    }
    if cost <= 0:
        out["per_yuan"] = {"value": NO_DATA, "num": len(done), "den": round(cost, 4), "missing": 0, "items": [ref(t) for t in done]}
    elif len(done) < MIN_SAMPLE:
        out["per_yuan"] = {"value": FEW, "num": len(done), "den": round(cost, 4), "missing": 0, "items": [ref(t) for t in done]}
    else:
        out["per_yuan"] = {"value": round(len(done) / cost, 2), "num": len(done), "den": round(cost, 4), "missing": 0, "items": [ref(t) for t in done]}
    if refs is None:
        out["memory_reuse"] = {"value": NO_DATA, "num": 0, "den": None, "missing": 0, "items": []}
    else:
        r = [x for x in refs if since <= x["ts"] < until]
        out["memory_reuse"] = {"value": len(r) if r else NO_DATA, "num": len(r), "den": None, "missing": 0, "items": r}
    missing = sum(1 for t in done if t.get("finished_at") is None)
    for v in out.values():
        v["missing"] = missing
    return out


def _synthetic(pid):
    with store.project_scope(pid):
        return bool(store.read_project_setting("synthetic_demo", False))


def collect(view="real", project=None):
    import projects, reports, agents
    want_syn = view == "synthetic"
    plist = [p for p in projects.listing() if (project is None or p["id"] == project) and _synthetic(p["id"]) == want_syn]
    c = agents._db()
    try:
        acts = [dict(r) for r in c.execute("SELECT agent_id,project,task_id,ts FROM agent_actions")]
    finally:
        c.close()
    pids = {p["id"] for p in plist}
    agent_tasks = {(a["project"], a["task_id"]) for a in acts if a["task_id"]}
    tasks, cost = [], 0.0
    for p in plist:
        rows = reports.project_rows(p["id"], p["name"])
        for t in rows["tasks"]:
            t["by_agent"] = (p["id"], t["id"]) in agent_tasks
            tasks.append(t)
        cost += sum(float(u["cost"] or 0) for u in rows["usage"])
    refs = memory_refs(pids)
    return tasks, [a for a in acts if a["project"] in pids], cost, refs


def memory_refs(pids):
    """第 35 步建立 memory_refs 表之前返回 None（显示“暂无数据”）。"""
    try:
        with store.project_scope("default"):
            rows = store.rows("SELECT memory_id,project,task_id,kind,ts FROM memory_refs")
    except Exception:
        return None
    return [dict(r) for r in rows if r["project"] in pids]


def to_markdown(m, period, view):
    lines = [f"# 智能组织指标（{ {'day': '日', 'week': '周', 'month': '月'}[period] }，{'合成演示' if view == 'synthetic' else '真实数据'}）", "",
             "| 指标 | 数值 | 分子 | 分母 | 缺失 |", "| --- | --- | --- | --- | --- |"]
    for k, v in m.items():
        lines.append(f"| {NAMES[k]} | {v['value']} | {v['num']} | {'' if v['den'] is None else v['den']} | {v['missing']} |")
    return "\n".join(lines) + "\n"


def to_csv(m):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["指标", "数值", "分子", "分母", "缺失"])
    for k, v in m.items():
        w.writerow([NAMES[k], v["value"], v["num"], "" if v["den"] is None else v["den"], v["missing"]])
    return "﻿" + buf.getvalue()


@bp.get("/api/org-metrics")
@member_required(admin=True)
def org_metrics_api():
    period = request.args.get("period", "week")
    view = request.args.get("view", "real")
    if period not in PERIODS or view not in ("real", "synthetic"):
        return fail("统计周期或视图无效")
    project = request.args.get("project") or None
    now = time.time()
    tasks, acts, cost, refs = collect(view, project)
    m = compute(tasks, acts, cost, refs, now - PERIODS[period], now + 1)
    fmt = request.args.get("format")
    if fmt == "md":
        return Response(to_markdown(m, period, view), mimetype="text/markdown; charset=utf-8",
                        headers={"Content-Disposition": "attachment; filename=org-metrics.md"})
    if fmt == "csv":
        return Response(to_csv(m), mimetype="text/csv; charset=utf-8", headers={"Content-Disposition": "attachment; filename=org-metrics.csv"})
    return ok(period=period, view=view, metrics=m, names=NAMES, min_sample=MIN_SAMPLE)
