"""TeamAgent 2.8.0 最小试点测量与对照工具：复用已有任务/运行/审核/交付/计费记录，保留分子分母与缺失态。"""
import csv
from datetime import datetime, timezone
import io
import json
import math
import statistics
import time

from flask import Blueprint, Response, g, request

import humans
import store
from auth import fail, member_required, ok

bp = Blueprint("pilot", __name__)

DEFAULT_TARGETS = {
    "cycle_improvement_target_pct": 20.0,
    "unit_cost_reduction_target_pct": 15.0,
    "hourly_rate_cny": 120.0,
    "min_sample_per_arm": 20,
    "min_teams_for_expand": 2,
}


def _targets():
    raw = store.conf().get("pilot_targets")
    out = dict(DEFAULT_TARGETS)
    if isinstance(raw, dict):
        for k in DEFAULT_TARGETS:
            if k in raw and raw[k] is not None:
                out[k] = float(raw[k]) if isinstance(DEFAULT_TARGETS[k], float) else int(raw[k])
    return out


def _week_key(ts, explicit=""):
    if explicit and str(explicit).strip():
        return str(explicit).strip()[:16]
    if ts is None:
        return ""
    dt = datetime.fromtimestamp(float(ts), tz=timezone.utc)
    iso = dt.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def _opt_bool(v):
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v) if v in (0, 1) else None
    s = str(v).strip().lower()
    if s in ("1", "true", "yes"):
        return True
    if s in ("0", "false", "no"):
        return False
    return None


def _opt_float(v):
    if v is None or v == "":
        return None
    try:
        val = float(v)
        return val if math.isfinite(val) else None
    except (TypeError, ValueError):
        return None


def _record_cost_cny(rec, hourly_rate):
    """Return (total_cny, breakdown, missing_fields) without fabricating missing costs as zero."""
    missing = []
    model_c = _opt_float(rec.get("model_cost_cny"))
    comp_c = _opt_float(rec.get("compute_cost_cny"))
    rev_m = _opt_float(rec.get("human_review_min"))
    wait_m = _opt_float(rec.get("wait_min"))
    rb_m = _opt_float(rec.get("rollback_min"))
    for k, val in (("model_cost_cny", model_c), ("compute_cost_cny", comp_c),
                   ("human_review_min", rev_m), ("wait_min", wait_m), ("rollback_min", rb_m)):
        if val is None:
            missing.append(k)
    human_min = (rev_m or 0.0) + (wait_m or 0.0) + (rb_m or 0.0)
    human_c = round(human_min / 60.0 * hourly_rate, 4)
    total = round((model_c or 0.0) + (comp_c or 0.0) + human_c, 4)
    return total, {
        "model_cost_cny": model_c,
        "compute_cost_cny": comp_c,
        "human_review_min": rev_m,
        "wait_min": wait_m,
        "rollback_min": rb_m,
        "human_cost_cny": human_c,
    }, missing


def _deduplicate(records):
    """Deduplicate records sharing the same non-empty dedup_key (keep latest by id/created_at)."""
    by_key = {}
    out = []
    duplicates_dropped = 0
    for rec in records:
        dk = str(rec.get("dedup_key") or "").strip()
        if not dk:
            out.append(rec)
            continue
        if dk in by_key:
            duplicates_dropped += 1
        by_key[dk] = rec
    out.extend(by_key.values())
    return out, duplicates_dropped


def compute_arm_metrics(records, targets=None):
    """Compute exact, hand-calculable metrics preserving numerator, denominator, and missing status."""
    cfg = dict(DEFAULT_TARGETS, **(targets or {}))
    hourly = float(cfg["hourly_rate_cny"])
    deduped, dup_dropped = _deduplicate(records)

    # 1. Primary metric: Weekly distinct teams with >=1 qualified independent delivery
    week_teams = {}
    team_qualified_counts = {}
    for r in deduped:
        if r.get("qualified"):
            wk = _week_key(r.get("delivered_at") or r.get("approved_at") or r.get("created_at"), r.get("week_key") or "")
            tl = str(r.get("team_label") or "unknown")
            if wk:
                week_teams.setdefault(wk, set()).add(tl)
            team_qualified_counts[tl] = team_qualified_counts.get(tl, 0) + 1
    weekly_series = {wk: len(ts) for wk, ts in sorted(week_teams.items())}
    all_teams = {str(r.get("team_label") or "unknown") for r in deduped}
    teams_with_2nd = sorted(t for t, cnt in team_qualified_counts.items() if cnt >= 2)
    latest_week = max(weekly_series) if weekly_series else ""

    # 2. First-pass rate: numerator = first_pass==True & qualified==True, denominator = all attempts with first_pass!=None (includes failed samples!)
    fp_num, fp_den, fp_miss = 0, 0, 0
    for r in deduped:
        fp = _opt_bool(r.get("first_pass"))
        if fp is None:
            fp_miss += 1
        else:
            fp_den += 1
            if fp and r.get("qualified"):
                fp_num += 1

    # 3. Confirm -> Human Approve cycle time (hours) over qualified records
    cycle_hours = []
    cycle_miss = 0
    for r in deduped:
        if not r.get("qualified"):
            continue
        c_ts = _opt_float(r.get("confirmed_at"))
        a_ts = _opt_float(r.get("approved_at"))
        if c_ts is not None and a_ts is not None and a_ts >= c_ts:
            cycle_hours.append((a_ts - c_ts) / 3600.0)
        else:
            cycle_miss += 1

    # 4. 14-day rework rate over qualified deliveries
    rw_num, rw_den, rw_miss = 0, 0, 0
    for r in deduped:
        if not r.get("qualified"):
            continue
        rw = _opt_bool(r.get("rework_within_14d"))
        if rw is None:
            rw_miss += 1
        else:
            rw_den += 1
            if rw:
                rw_num += 1

    # 5. Research repro passed count
    rep_num, rep_den, rep_miss = 0, 0, 0
    for r in deduped:
        if r.get("track") != "research":
            continue
        rp = _opt_bool(r.get("repro_passed"))
        if rp is None:
            rep_miss += 1
        else:
            rep_den += 1
            if rp:
                rep_num += 1

    # 6. Total cost per qualified deliverable (numerator includes ALL attempts' costs incl. failures; denominator = qualified count)
    qual_count = sum(1 for r in deduped if r.get("qualified"))
    total_cost = 0.0
    model_sum = 0.0
    compute_sum = 0.0
    human_sum = 0.0
    cost_missing_records = 0
    for r in deduped:
        tc, brk, miss = _record_cost_cny(r, hourly)
        total_cost += tc
        model_sum += brk["model_cost_cny"] or 0.0
        compute_sum += brk["compute_cost_cny"] or 0.0
        human_sum += brk["human_cost_cny"] or 0.0
        if miss:
            cost_missing_records += 1

    failure_reasons = {}
    for r in deduped:
        if not r.get("qualified") and r.get("failure_reason"):
            fr = str(r["failure_reason"])[:80]
            failure_reasons[fr] = failure_reasons.get(fr, 0) + 1

    return {
        "total_records_raw": len(records),
        "total_records_deduped": len(deduped),
        "duplicates_dropped": dup_dropped,
        "qualified_deliveries": qual_count,
        "failed_attempts": len(deduped) - qual_count,
        "weekly_independent_teams": {
            "value": weekly_series.get(latest_week, 0) if latest_week else 0,
            "latest_week": latest_week,
            "by_week": weekly_series,
            "numerator": len(team_qualified_counts),
            "denominator": len(all_teams),
            "missing_count": sum(not r.get("team_label") for r in deduped),
            "teams_with_second_delivery": teams_with_2nd,
            "second_delivery_team_count": len(teams_with_2nd),
            "expand_recommended": len(teams_with_2nd) >= int(cfg["min_teams_for_expand"]),
        },
        "first_pass_rate": {
            "value": round(fp_num / fp_den, 4) if fp_den else None,
            "numerator": fp_num,
            "denominator": fp_den,
            "missing_count": fp_miss,
        },
        "confirm_to_approve_hours": {
            "mean": round(sum(cycle_hours) / len(cycle_hours), 4) if cycle_hours else None,
            "median": round(statistics.median(cycle_hours), 4) if cycle_hours else None,
            "numerator": round(sum(cycle_hours), 4),
            "denominator": len(cycle_hours),
            "missing_count": cycle_miss,
            "unit": "hours",
        },
        "rework_14d_rate": {
            "value": round(rw_num / rw_den, 4) if rw_den else None,
            "numerator": rw_num,
            "denominator": rw_den,
            "missing_count": rw_miss,
        },
        "research_repro_passed": {
            "value": rep_num,
            "numerator": rep_num,
            "denominator": rep_den,
            "missing_count": rep_miss,
        },
        "cost_per_qualified_cny": {
            "value": round(total_cost / qual_count, 4) if qual_count else None,
            "numerator": round(total_cost, 4),
            "denominator": qual_count,
            "missing_count": cost_missing_records,
            "breakdown": {
                "model_cost_cny": round(model_sum, 4),
                "compute_cost_cny": round(compute_sum, 4),
                "human_cost_cny": round(human_sum, 4),
            },
            "unit": "CNY",
        },
        "failure_reasons": failure_reasons,
    }


MIN_CONCLUSION_SAMPLE = 20
INSUFFICIENT = "样本不足，不给出结论"


def compute_pilot_report(
    records,
    targets=None,
    *,
    view_mode="real_pilot",
    coverage_counts=None,
    major_incidents=0,
):
    """Compare baseline vs teamagent arms with strict real-pilot isolation and multi-gate expansion verdict."""
    cfg = dict(DEFAULT_TARGETS, **(targets or {}))
    if view_mode == "real_pilot":
        scoped = [r for r in records if r.get("source") == "real_pilot" and bool(r.get("authorized"))]
    elif view_mode == "synthetic_demo":
        scoped = [r for r in records if r.get("source") == "synthetic_demo"]
    else:
        scoped = list(records)

    base_recs = [r for r in scoped if r.get("arm") == "baseline"]
    ta_recs = [r for r in scoped if r.get("arm") == "teamagent"]
    base_m = compute_arm_metrics(base_recs, cfg)
    ta_m = compute_arm_metrics(ta_recs, cfg)

    b_cyc = base_m["confirm_to_approve_hours"]["mean"]
    t_cyc = ta_m["confirm_to_approve_hours"]["mean"]
    cyc_imp_pct = round((b_cyc - t_cyc) / b_cyc * 100.0, 2) if (b_cyc and t_cyc is not None and b_cyc > 0) else None

    b_cost = base_m["cost_per_qualified_cny"]["value"]
    t_cost = ta_m["cost_per_qualified_cny"]["value"]
    cost_red_pct = round((b_cost - t_cost) / b_cost * 100.0, 2) if (b_cost and t_cost is not None and b_cost > 0) else None

    # 结论门槛不低于 MIN_CONCLUSION_SAMPLE：管理员调低样本门槛也不会让 1 对 1 的样本产出"改善 X%"
    min_n = max(MIN_CONCLUSION_SAMPLE, int(cfg["min_sample_per_arm"]))
    sample_sufficient = base_m["qualified_deliveries"] >= min_n and ta_m["qualified_deliveries"] >= min_n
    if not sample_sufficient:
        cyc_imp_pct = None
        cost_red_pct = None

    # Quality & rework non-regression check
    b_fp = base_m["first_pass_rate"]["value"]
    t_fp = ta_m["first_pass_rate"]["value"]
    fp_ok = True if (b_fp is None or t_fp is None) else (t_fp >= b_fp)
    b_rw = base_m["rework_14d_rate"]["value"]
    t_rw = ta_m["rework_14d_rate"]["value"]
    rw_ok = True if (b_rw is None or t_rw is None) else (t_rw <= b_rw)
    quality_non_regressed = fp_ok and rw_ok

    # Count major permission/data incidents (explicit parameter + record-level flags)
    rec_incidents = sum(
        1 for r in scoped
        if r.get("major_incident") or str(r.get("failure_reason") or "").strip().lower() in (
            "permission_breach", "data_leak", "security_incident", "unauthorized_access",
        )
    )
    incident_count = int(major_incidents or 0) + rec_incidents
    teams_ready = ta_m["weekly_independent_teams"]["second_delivery_team_count"] >= int(cfg["min_teams_for_expand"])

    if view_mode != "real_pilot":
        expand_recommended = False
        expand_decision = "演练/口径验算视图不输出正式扩大建议（样本不足，不给出结论）"
    elif not sample_sufficient:
        expand_recommended = False
        expand_decision = INSUFFICIENT
    elif incident_count > 0:
        expand_recommended = False
        expand_decision = f"存在 {incident_count} 起重大权限/数据事件，暂不扩大"
    elif not quality_non_regressed:
        expand_recommended = False
        expand_decision = "质量或返工指标出现退化，暂不扩大"
    elif not teams_ready:
        expand_recommended = False
        expand_decision = "二次独立交付团队数未达标，继续观察"
    else:
        expand_recommended = True
        expand_decision = "满足全部扩点门禁，建议扩大试点"

    # Keep arm-level weekly_independent_teams.expand_recommended consistent with gated verdict
    ta_m["weekly_independent_teams"]["expand_recommended"] = expand_recommended

    # Breakdown by (track, task_type, difficulty)
    buckets = {}
    for r in scoped:
        k = f"{r.get('track', '')}|{r.get('task_type', '')}|{r.get('difficulty', 'medium')}"
        buckets.setdefault(k, {"track": r.get("track", ""), "task_type": r.get("task_type", ""),
                               "difficulty": r.get("difficulty", "medium"), "baseline": [], "teamagent": []})
        if r.get("arm") in ("baseline", "teamagent"):
            buckets[k][r["arm"]].append(r)
    by_slice = []
    for v in buckets.values() if sample_sufficient else ():
        bm = compute_arm_metrics(v["baseline"], cfg)
        tm = compute_arm_metrics(v["teamagent"], cfg)
        by_slice.append({
            "track": v["track"], "task_type": v["task_type"], "difficulty": v["difficulty"],
            "baseline_qualified": bm["qualified_deliveries"], "teamagent_qualified": tm["qualified_deliveries"],
            "baseline_cycle_h": bm["confirm_to_approve_hours"]["mean"], "teamagent_cycle_h": tm["confirm_to_approve_hours"]["mean"],
            "baseline_unit_cost": bm["cost_per_qualified_cny"]["value"], "teamagent_unit_cost": tm["cost_per_qualified_cny"]["value"],
        })

    if coverage_counts is not None:
        real_cnt = coverage_counts.get("real_pilot_authorized", 0)
        unauth_cnt = coverage_counts.get("real_pilot_unauthorized", 0)
        synth_cnt = coverage_counts.get("synthetic_demo", 0)
    else:
        real_cnt = sum(1 for r in records if r.get("source") == "real_pilot" and bool(r.get("authorized")))
        unauth_cnt = sum(1 for r in records if r.get("source") == "real_pilot" and not bool(r.get("authorized")))
        synth_cnt = sum(1 for r in records if r.get("source") == "synthetic_demo")
    return {
        "view_mode": view_mode,
        "targets": cfg,
        "coverage": {
            "real_pilot_records": real_cnt,
            "unauthorized_real_records": unauth_cnt,
            "synthetic_demo_records": synth_cnt,
            "real_pilot_status": "已收集" if real_cnt > 0 else "待收集（当前无已授权真实试点数据）",
            "sample_sufficient": sample_sufficient,
            "conclusion_scope": (
                "满足最小样本量，可做试点趋势判断"
                if sample_sufficient
                else f"{INSUFFICIENT}（每组需 ≥{min_n} 份已授权合格交付）"
            ),
        },
        "baseline": base_m,
        "teamagent": ta_m,
        "comparison": {
            "cycle_improvement_pct": cyc_imp_pct,
            "cycle_target_met": bool(sample_sufficient and cyc_imp_pct is not None and cyc_imp_pct >= cfg["cycle_improvement_target_pct"]),
            "unit_cost_reduction_pct": cost_red_pct,
            "unit_cost_target_met": bool(sample_sufficient and cost_red_pct is not None and cost_red_pct >= cfg["unit_cost_reduction_target_pct"]),
            "quality_non_regressed": quality_non_regressed,
            "major_incidents": incident_count,
            "expand_recommended": expand_recommended,
            "expand_decision": expand_decision,
        },
        "by_slice": by_slice,
    }


def _task_usage_cost_map():
    """Attribute usage costs strictly by task_id / request_id so multiple deliveries never double-count team totals."""
    import re
    by_task = {}
    seen_req = set()
    project_id = store.project_id()
    tasks = {t["id"]: t for t in store.rows("SELECT id,assignee,created_at FROM tasks")}
    for u in store.rows("SELECT id,cost,path,request_id,ts,member_id,billing_status FROM usage"):
        req_id = str(u.get("request_id") or "").strip()
        if req_id:
            if req_id in seen_req:
                continue
            seen_req.add(req_id)
        cost = _opt_float(u.get("cost"))
        if cost is None or u["billing_status"] in ("estimated", "pending", "unpriced"):
            continue
        path = str(u.get("path") or "")
        if path.startswith("/projects/") and not path.startswith(f"/projects/{project_id}/"):
            continue
        blob = f"{path} {req_id}"
        m = re.search(r"(?:task[:_=-]|/tasks/)(\d+)\b", blob, re.I)
        if not m:
            continue
        tid = int(m.group(1))
        task = tasks.get(tid)
        if not task or (not path.startswith("/projects/") and (
            u["member_id"] != task["assignee"] or (u["ts"] or 0) < (task["created_at"] or 0)
        )):
            continue
        by_task[tid] = round(by_task.get(tid, 0.0) + cost, 4)
    return by_task


def _task_compute_cost_map(pid):
    """Aggregate actual runner_jobs compute cost per task_id without double-counting."""
    by_task = {}
    for rj in store.rows("SELECT task_id,data_scope FROM runner_jobs WHERE project_id=? AND finished_at IS NOT NULL", (pid,)):
        try:
            ds = json.loads(rj.get("data_scope") or "{}")
        except (TypeError, ValueError):
            ds = {}
        c = _opt_float(ds.get("cost_cny"))
        if c is not None and ds.get("cost_source") != "estimate":
            tid = int(rj["task_id"])
            by_task[tid] = round(by_task.get(tid, 0.0) + c, 4)
    return by_task


def collect_existing_records():
    """Reuse existing tasks, git_delivery_records, and task-scoped usage/runner costs without double-counting."""
    pid = store.project_id()
    rows = [dict(r) for r in store.rows("SELECT * FROM pilot_records WHERE project_id=? ORDER BY id ASC", (pid,))]
    have_refs = {r.get("task_ref") for r in rows if r.get("task_ref")}
    model_by_task = _task_usage_cost_map()
    compute_by_task = _task_compute_cost_map(pid)
    attributed_tasks = set()
    git_authorized = 1 if bool(store.conf().get("pilot_git_authorized")) else 0

    # Reuse Git delivery records not yet in pilot_records; do NOT auto-mark unauthorized deliveries as authorized=1
    for gd in store.rows("SELECT * FROM git_delivery_records WHERE project_id=? ORDER BY id ASC", (pid,)):
        ref = f"git_delivery:{gd['id']}"
        if ref in have_refs:
            continue
        tid = int(gd["task_id"])
        t = store.row("SELECT created_at,confirmed_at FROM tasks WHERE id=?", (tid,))
        review_events = store.rows(
            "SELECT msg FROM events WHERE task_id=? AND kind='agent_review' AND ts<=? ORDER BY id", (tid, gd["created_at"]),
        )
        verdicts = [event["msg"].partition("：")[2] for event in review_events
                    if event["msg"] and event["msg"].startswith(("结构化必验项核验：", "独立 Agent 审核："))]
        first_pass = int(verdicts[0].startswith("通过")) if verdicts else None
        try:
            costs = json.loads(gd.get("record_json") or "{}").get("cost_summary") or {}
        except (ValueError, AttributeError):
            costs = {}
        # Attribute each task's model/compute cost at most once across deliveries
        if tid not in attributed_tasks:
            m_cost = model_by_task.get(tid, costs.get("model_cost_cny"))
            c_cost = compute_by_task.get(tid, costs.get("compute_cost_cny"))
            attributed_tasks.add(tid)
        else:
            m_cost = 0.0 if tid in model_by_task else None
            c_cost = 0.0 if tid in compute_by_task else None
        rows.append({
            "project_id": pid, "team_label": f"team-{store.team_id()}", "track": "dev", "arm": "teamagent",
            "task_type": "git_feature", "difficulty": "medium", "task_ref": ref, "source": "real_pilot",
            "dedup_key": ref, "week_key": _week_key(gd["created_at"]),
            "confirmed_at": (t["confirmed_at"] or t["created_at"]) if t else gd["created_at"],
            "approved_at": gd["signoff_at"] or gd["created_at"], "delivered_at": gd["created_at"],
            "qualified": 1, "first_pass": first_pass,
            "rework_within_14d": None, "rework_count": 0, "repro_passed": None,
            "independent_reuse": 1 if (gd["delivery_seq"] or 1) >= 2 else 0,
            "failure_reason": "", "model_cost_cny": m_cost,
            "compute_cost_cny": c_cost, "human_review_min": costs.get("human_review_min"),
            "wait_min": costs.get("wait_min"), "rollback_min": costs.get("rollback_min"),
            "existing_ai_tools": "", "authorized": git_authorized, "created_at": gd["created_at"],
        })
    return rows


def build_synthetic_rehearsal_records(project_id="default"):
    """Deterministic, hand-calculable synthetic rehearsal dataset (2 research groups + 1 dev team)."""
    # Base epoch: 2026-12-01T00:00:00Z (ISO week 2026-W49)
    t0 = 1796083200.0
    H = 3600.0
    return [
        # --- Baseline arm (existing workflow, existing AI tools allowed) ---
        # R1 baseline: 10h cycle, model 20 + compute 10 + (60+120+60=240m -> 4h*120=480) = 510 CNY
        dict(project_id=project_id, team_label="res-group-A", track="research", arm="baseline", task_type="cpu_experiment",
             difficulty="medium", task_ref="syn-b1", source="synthetic_demo", dedup_key="syn-b1", week_key="2026-W49",
             confirmed_at=t0, approved_at=t0 + 10 * H, delivered_at=t0 + 10 * H, qualified=1, first_pass=1,
             rework_within_14d=0, rework_count=0, repro_passed=1, independent_reuse=0, failure_reason="",
             model_cost_cny=20.0, compute_cost_cny=10.0, human_review_min=60.0, wait_min=120.0, rollback_min=60.0,
             existing_ai_tools="ChatGPT + 本地脚本", authorized=1, note="合成对照样例-科研A"),
        # R2 baseline: 10h cycle, rework=1, model 20 + compute 10 + (60+120+60=240m -> 480) = 510 CNY
        dict(project_id=project_id, team_label="res-group-B", track="research", arm="baseline", task_type="cpu_experiment",
             difficulty="medium", task_ref="syn-b2", source="synthetic_demo", dedup_key="syn-b2", week_key="2026-W49",
             confirmed_at=t0, approved_at=t0 + 10 * H, delivered_at=t0 + 10 * H, qualified=1, first_pass=0,
             rework_within_14d=1, rework_count=1, repro_passed=0, independent_reuse=0, failure_reason="",
             model_cost_cny=20.0, compute_cost_cny=10.0, human_review_min=60.0, wait_min=120.0, rollback_min=60.0,
             existing_ai_tools="Copilot", authorized=1, note="合成对照样例-科研B"),
        # Dev baseline: 10h cycle, model 20 + compute 10 + (60+120+60=240m -> 480) = 510 CNY
        dict(project_id=project_id, team_label="dev-team-C", track="dev", arm="baseline", task_type="git_feature",
             difficulty="medium", task_ref="syn-b3", source="synthetic_demo", dedup_key="syn-b3", week_key="2026-W49",
             confirmed_at=t0, approved_at=t0 + 10 * H, delivered_at=t0 + 10 * H, qualified=1, first_pass=1,
             rework_within_14d=0, rework_count=0, repro_passed=None, independent_reuse=0, failure_reason="",
             model_cost_cny=20.0, compute_cost_cny=10.0, human_review_min=60.0, wait_min=120.0, rollback_min=60.0,
             existing_ai_tools="Cursor", authorized=1, note="合成对照样例-研发C"),
        # --- TeamAgent arm (includes 1 duplicate, 1 failed attempt, and 2 teams with 2nd independent delivery!) ---
        # R1 TA #1: 6h cycle, model 15 + compute 5 + (30+30+0=60m -> 120) = 140 CNY
        dict(project_id=project_id, team_label="res-group-A", track="research", arm="teamagent", task_type="cpu_experiment",
             difficulty="medium", task_ref="syn-t1", source="synthetic_demo", dedup_key="syn-t1", week_key="2026-W49",
             confirmed_at=t0, approved_at=t0 + 6 * H, delivered_at=t0 + 6 * H, qualified=1, first_pass=1,
             rework_within_14d=0, rework_count=0, repro_passed=1, independent_reuse=0, failure_reason="",
             model_cost_cny=15.0, compute_cost_cny=5.0, human_review_min=30.0, wait_min=30.0, rollback_min=0.0,
             existing_ai_tools="", authorized=1, note="合成演练-科研A首次交付"),
        # Duplicate of syn-t1 (MUST be deduplicated!)
        dict(project_id=project_id, team_label="res-group-A", track="research", arm="teamagent", task_type="cpu_experiment",
             difficulty="medium", task_ref="syn-t1", source="synthetic_demo", dedup_key="syn-t1", week_key="2026-W49",
             confirmed_at=t0, approved_at=t0 + 6 * H, delivered_at=t0 + 6 * H, qualified=1, first_pass=1,
             rework_within_14d=0, rework_count=0, repro_passed=1, independent_reuse=0, failure_reason="",
             model_cost_cny=15.0, compute_cost_cny=5.0, human_review_min=30.0, wait_min=30.0, rollback_min=0.0,
             existing_ai_tools="", authorized=1, note="重复投递样例-应被去重"),
        # R1 TA #2 (2nd independent delivery): 6h cycle, cost 140 CNY
        dict(project_id=project_id, team_label="res-group-A", track="research", arm="teamagent", task_type="cpu_experiment",
             difficulty="medium", task_ref="syn-t2", source="synthetic_demo", dedup_key="syn-t2", week_key="2026-W49",
             confirmed_at=t0 + 24 * H, approved_at=t0 + 30 * H, delivered_at=t0 + 30 * H, qualified=1, first_pass=1,
             rework_within_14d=0, rework_count=0, repro_passed=1, independent_reuse=1, failure_reason="",
             model_cost_cny=15.0, compute_cost_cny=5.0, human_review_min=30.0, wait_min=30.0, rollback_min=0.0,
             existing_ai_tools="", authorized=1, note="合成演练-科研A第二次独立交付"),
        # R2 TA failed attempt: qualified=0, first_pass=0, cost 10+5+(15+15+0=30m->60)=75 CNY (counts in first_pass denom & total cost num!)
        dict(project_id=project_id, team_label="res-group-B", track="research", arm="teamagent", task_type="cpu_experiment",
             difficulty="medium", task_ref="syn-t3-fail", source="synthetic_demo", dedup_key="syn-t3-fail", week_key="2026-W49",
             confirmed_at=t0, approved_at=None, delivered_at=None, qualified=0, first_pass=0,
             rework_within_14d=None, rework_count=0, repro_passed=0, independent_reuse=0, failure_reason="data_mismatch",
             model_cost_cny=10.0, compute_cost_cny=5.0, human_review_min=15.0, wait_min=15.0, rollback_min=0.0,
             existing_ai_tools="", authorized=1, note="合成演练-失败样本"),
        # Dev C TA #1: 8h cycle, rework=1, cost 20+5+(30+30+30=90m->180)=205 CNY
        dict(project_id=project_id, team_label="dev-team-C", track="dev", arm="teamagent", task_type="git_feature",
             difficulty="medium", task_ref="syn-t4", source="synthetic_demo", dedup_key="syn-t4", week_key="2026-W49",
             confirmed_at=t0, approved_at=t0 + 8 * H, delivered_at=t0 + 8 * H, qualified=1, first_pass=0,
             rework_within_14d=1, rework_count=1, repro_passed=None, independent_reuse=0, failure_reason="",
             model_cost_cny=20.0, compute_cost_cny=5.0, human_review_min=30.0, wait_min=30.0, rollback_min=30.0,
             existing_ai_tools="", authorized=1, note="合成演练-研发C首次交付"),
        # Dev C TA #2 (2nd independent delivery): 4h cycle, cost 15+5+(30+0+0=30m->60)=80 CNY
        dict(project_id=project_id, team_label="dev-team-C", track="dev", arm="teamagent", task_type="git_feature",
             difficulty="medium", task_ref="syn-t5", source="synthetic_demo", dedup_key="syn-t5", week_key="2026-W49",
             confirmed_at=t0 + 24 * H, approved_at=t0 + 28 * H, delivered_at=t0 + 28 * H, qualified=1, first_pass=1,
             rework_within_14d=0, rework_count=0, repro_passed=None, independent_reuse=1, failure_reason="",
             model_cost_cny=15.0, compute_cost_cny=5.0, human_review_min=30.0, wait_min=0.0, rollback_min=0.0,
             existing_ai_tools="", authorized=1, note="合成演练-研发C第二次独立交付"),
    ]


def _coverage_counts(all_records):
    return {
        "real_pilot_authorized": sum(1 for r in all_records if r.get("source") == "real_pilot" and bool(r.get("authorized"))),
        "real_pilot_unauthorized": sum(1 for r in all_records if r.get("source") == "real_pilot" and not bool(r.get("authorized"))),
        "synthetic_demo": sum(1 for r in all_records if r.get("source") == "synthetic_demo"),
    }


def _major_incident_count():
    row = store.row(
        "SELECT COUNT(*) n FROM audit_log WHERE project=? AND kind IN "
        "('security.incident','security.data_leak','security.permission_breach')",
        (store.project_id(),),
    )
    return int((row or {}).get("n") or 0)


@bp.get("/api/pilot/metrics")
@member_required()
def pilot_metrics_get():
    source = (request.args.get("source") or "real_pilot").strip().lower()
    if source not in ("real_pilot", "synthetic_demo"):
        source = "real_pilot"
    track = (request.args.get("track") or "all").strip().lower()
    all_records = collect_existing_records()
    cov_counts = _coverage_counts(all_records)
    if source == "real_pilot":
        records = [r for r in all_records if r.get("source") == "real_pilot" and bool(r.get("authorized"))]
    else:
        records = [r for r in all_records if r.get("source") == "synthetic_demo"]
    if track in ("research", "dev"):
        records = [r for r in records if r.get("track") == track]
    report = compute_pilot_report(
        [r for r in _apply_study_rules(records, _study_config()) if not r["censored"]],
        _targets(),
        view_mode=source,
        coverage_counts=cov_counts,
        major_incidents=_major_incident_count(),
    )
    return ok(report=report, record_count=len(records))


@bp.post("/api/pilot/records")
@member_required()
def pilot_record_add():
    import projects
    if (projects.current() or {}).get("state") != "active":
        return fail("当前项目处于只读状态", 409)
    d = request.get_json(silent=True) or {}
    source = str(d.get("source") or "real_pilot").strip().lower()
    if source not in ("real_pilot", "synthetic_demo"):
        return fail("source 只能是 real_pilot 或 synthetic_demo")
    if source == "real_pilot" and d.get("authorized") is not True:
        return fail("真实试点记录必须显式确认已获得团队数据授权（authorized: true）", 403)
    cfg = _study_config()
    tags = {cfg[f"{name}_tag"]: name for name in ("baseline", "teamagent")}
    task_tag = d.get("task_tag")
    if task_tag is not None and (not isinstance(task_tag, str) or task_tag not in tags):
        return fail("task_tag 须匹配当前试点分组标签")
    arm = str(d.get("arm") or tags.get(task_tag) or "teamagent").strip().lower()
    if task_tag and tags[task_tag] != arm:
        return fail("任务标签与试点分组不一致")
    track = str(d.get("track") or "dev").strip().lower()
    if arm not in ("baseline", "teamagent") or track not in ("research", "dev"):
        return fail("arm 只能是 baseline/teamagent，track 只能是 research/dev")
    flags = ("qualified", "first_pass", "rework_within_14d", "repro_passed", "independent_reuse")
    if any(d.get(key) not in (None, "") and _opt_bool(d[key]) is None for key in flags):
        return fail("样本结果请填写是、否或待采集")
    numeric = ("confirmed_at", "approved_at", "delivered_at", "model_cost_cny", "compute_cost_cny",
               "human_review_min", "wait_min", "rollback_min")
    if any((value := _opt_float(d[key])) is None or value < 0 or
           (key.endswith("_at") and value > 253402300799)
           for key in numeric if d.get(key) not in (None, "")):
        return fail("时间、金额和工时须填写有效的非负数")
    try:
        rework_count = max(0, int(d.get("rework_count") or 0))
    except (ValueError, TypeError):
        return fail("返工次数须为整数")
    team_label = str(d.get("team_label") or f"team-{store.team_id()}").strip()[:80]
    now = time.time()
    rid = store.run(
        "INSERT INTO pilot_records(project_id,team_label,track,arm,task_type,difficulty,task_ref,source,dedup_key,"
        "week_key,confirmed_at,approved_at,delivered_at,qualified,first_pass,rework_within_14d,rework_count,"
        "repro_passed,independent_reuse,failure_reason,model_cost_cny,compute_cost_cny,human_review_min,"
        "wait_min,rollback_min,existing_ai_tools,authorized,note,created_by,created_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (store.project_id(), team_label, track, arm, str(d.get("task_type") or "")[:60],
         str(d.get("difficulty") or "medium")[:20], str(d.get("task_ref") or "")[:80], source,
         str(d.get("dedup_key") or "")[:120], _week_key(_opt_float(d.get("delivered_at")) or now, d.get("week_key") or ""),
         _opt_float(d.get("confirmed_at")), _opt_float(d.get("approved_at")), _opt_float(d.get("delivered_at")),
         int(bool(_opt_bool(d.get("qualified")))),
         None if _opt_bool(d.get("first_pass")) is None else int(bool(_opt_bool(d.get("first_pass")))),
         None if _opt_bool(d.get("rework_within_14d")) is None else int(bool(_opt_bool(d.get("rework_within_14d")))),
         rework_count,
         None if _opt_bool(d.get("repro_passed")) is None else int(bool(_opt_bool(d.get("repro_passed")))),
         int(bool(_opt_bool(d.get("independent_reuse")))), str(d.get("failure_reason") or "")[:120],
         _opt_float(d.get("model_cost_cny")), _opt_float(d.get("compute_cost_cny")),
         _opt_float(d.get("human_review_min")), _opt_float(d.get("wait_min")), _opt_float(d.get("rollback_min")),
         str(d.get("existing_ai_tools") or "")[:200], 1, str(d.get("note") or "")[:400], g.me["id"], now),
    )
    humans.audit("pilot.record", f"pilot:{rid}", {"source": source, "arm": arm, "track": track, "qualified": bool(_opt_bool(d.get("qualified")))})
    return ok(id=rid)


DEFAULT_STUDY_CONFIG = {
    "baseline_tag": "pilot:baseline",
    "teamagent_tag": "pilot:teamagent",
    "min_sample_per_arm": 20,
    "censoring_rule": "exclude_open_over_14d_or_prestart_cancelled",
    "censoring_max_open_days": 14,
    "anomaly_categories": [
        "upstream_model_outage",
        "requirement_scope_change",
        "env_dependency_failure",
        "data_mismatch",
        "permission_or_security_event",
    ],
}
_CENSORING_RULES = {
    "none", "exclude_open_over_14d", "exclude_open_over_14d_or_prestart_cancelled",
}


def _apply_study_rules(records, cfg):
    cutoff = time.time() - 86400 * cfg["censoring_max_open_days"]
    out = []
    for raw in records:
        r = dict(raw)
        reason = r.get("failure_reason") or ""
        rule = cfg["censoring_rule"]
        censor = ""
        if rule in _CENSORING_RULES - {"none"} and r.get("source") == "real_pilot" and not r.get("qualified"):
            if reason == "prestart_cancelled" and rule.endswith("or_prestart_cancelled") and not r.get("confirmed_at"):
                censor = "prestart_cancelled"
            elif not reason and not r.get("approved_at") and not r.get("delivered_at"):
                started = _opt_float(r.get("confirmed_at")) or _opt_float(r.get("created_at"))
                if started is not None and started < cutoff:
                    censor = "open_past_cutoff"
        r.update(
            task_tag=cfg.get(f"{r.get('arm')}_tag", ""),
            censored=bool(censor),
            censor_reason=censor,
            anomaly_category=reason if reason in cfg["anomaly_categories"] else ("other" if reason else ""),
        )
        out.append(r)
    return out


def _study_config():
    raw = store.conf().get("pilot_study_config")
    out = dict(DEFAULT_STUDY_CONFIG)
    if isinstance(raw, dict):
        for k in ("baseline_tag", "teamagent_tag", "censoring_rule"):
            if k in raw and raw[k]:
                out[k] = str(raw[k]).strip()[:120]
        for k in ("min_sample_per_arm", "censoring_max_open_days"):
            if k in raw and raw[k] is not None:
                try:
                    out[k] = max(1, int(raw[k]))
                except (TypeError, ValueError):
                    pass
        if isinstance(raw.get("anomaly_categories"), list):
            cats = [str(x).strip()[:80] for x in raw["anomaly_categories"] if str(x).strip()][:20]
            out["anomaly_categories"] = cats
    return out


@bp.get("/api/pilot/config")
@member_required()
def pilot_config_get():
    """读取当前项目的真实试点分组标签、样本门槛、截尾规则与异常归因配置。"""
    return ok(config=dict(_study_config(), authorize_git_deliveries=bool(store.conf().get("pilot_git_authorized"))),
              targets=_targets())


@bp.post("/api/pilot/config")
@member_required(admin=True)
def pilot_config_set():
    """配置真实试点对照组/实验组标签、样本门槛（默认 >= 20）、截尾规则与异常归因分类。"""
    d = request.get_json(silent=True) or {}
    cfg = _study_config()
    for k in ("baseline_tag", "teamagent_tag", "censoring_rule"):
        if k in d and d[k] is not None and str(d[k]).strip():
            cfg[k] = str(d[k]).strip()[:120]
    for k in ("min_sample_per_arm", "censoring_max_open_days"):
        if k in d and d[k] is not None:
            try:
                cfg[k] = max(1, int(d[k]))
            except (TypeError, ValueError):
                return fail(f"{k} 必须是正整数", 400)
    if cfg["baseline_tag"] == cfg["teamagent_tag"]:
        return fail("对照组与实验组标签须不同")
    if cfg["censoring_rule"] not in _CENSORING_RULES:
        return fail("不支持的截尾规则")
    if "anomaly_categories" in d:
        if not isinstance(d["anomaly_categories"], list):
            return fail("anomaly_categories 必须是字符串数组", 400)
        cfg["anomaly_categories"] = [str(x).strip()[:80] for x in d["anomaly_categories"] if str(x).strip()][:20]
    if "authorize_git_deliveries" in d and not isinstance(d["authorize_git_deliveries"], bool):
        return fail("请明确确认 Git 交付数据是否获试点授权")
    t = dict(_targets(), min_sample_per_arm=cfg["min_sample_per_arm"])
    with store.tx() as db:
        previous = store.get_cfg_in_tx(db, "pilot_study_config")
        if previous and previous != cfg and (
            db.execute("SELECT id FROM pilot_records WHERE project_id=? AND source='real_pilot' AND authorized=1 LIMIT 1",
                       (store.project_id(),)).fetchone()
            or (store.get_cfg_in_tx(db, "pilot_git_authorized") and
                db.execute("SELECT id FROM git_delivery_records WHERE project_id=? LIMIT 1",
                           (store.project_id(),)).fetchone())
        ):
            return fail("已采集授权试点样本，本轮预先约定的规则已锁定", 409)
        store.set_cfg_in_tx(db, "pilot_study_config", cfg)
        store.set_cfg_in_tx(db, "pilot_targets", t)
        if "authorize_git_deliveries" in d:
            store.set_cfg_in_tx(db, "pilot_git_authorized", d["authorize_git_deliveries"])
    humans.audit("pilot.study_config", "pilot", cfg)
    return ok(config=dict(cfg, authorize_git_deliveries=bool(store.conf().get("pilot_git_authorized"))), targets=t)


@bp.post("/api/pilot/targets")
@member_required(admin=True)
def pilot_targets_set():
    d = request.get_json(silent=True) or {}
    t = _targets()
    for k in DEFAULT_TARGETS:
        if k in d and d[k] is not None:
            try:
                t[k] = float(d[k]) if isinstance(DEFAULT_TARGETS[k], float) else int(d[k])
            except (ValueError, TypeError, OverflowError):
                return fail(f"{k} 必须是有效数字")
            if not math.isfinite(t[k]) or t[k] < 0 or (isinstance(DEFAULT_TARGETS[k], int) and t[k] < 1):
                return fail(f"{k} 超出有效范围")
    with store.tx() as db:
        study = store.get_cfg_in_tx(db, "pilot_study_config")
        if study and t["min_sample_per_arm"] != study["min_sample_per_arm"]:
            return fail("样本门槛请通过试点分组配置调整", 409)
        store.set_cfg_in_tx(db, "pilot_targets", t)
    humans.audit("pilot.targets", "pilot", t)
    return ok(targets=t)


@bp.post("/api/pilot/seed-synthetic")
@member_required(admin=True)
def pilot_seed_synthetic():
    """写入带明确 synthetic_demo 标记的可手算合成演练样例。"""
    pid = store.project_id()
    now = time.time()
    store.run("DELETE FROM pilot_records WHERE project_id=? AND source='synthetic_demo'", (pid,))
    items = build_synthetic_rehearsal_records(pid)
    for it in items:
        store.run(
            "INSERT INTO pilot_records(project_id,team_label,track,arm,task_type,difficulty,task_ref,source,dedup_key,"
            "week_key,confirmed_at,approved_at,delivered_at,qualified,first_pass,rework_within_14d,rework_count,"
            "repro_passed,independent_reuse,failure_reason,model_cost_cny,compute_cost_cny,human_review_min,"
            "wait_min,rollback_min,existing_ai_tools,authorized,note,created_by,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (it["project_id"], it["team_label"], it["track"], it["arm"], it["task_type"], it["difficulty"],
             it["task_ref"], it["source"], it["dedup_key"], it["week_key"], it["confirmed_at"], it["approved_at"],
             it["delivered_at"], it["qualified"], it["first_pass"], it["rework_within_14d"], it["rework_count"],
             it["repro_passed"], it["independent_reuse"], it["failure_reason"], it["model_cost_cny"],
             it["compute_cost_cny"], it["human_review_min"], it["wait_min"], it["rollback_min"],
             it["existing_ai_tools"], it["authorized"], it["note"], g.me["id"], now),
        )
    all_records = collect_existing_records()
    return ok(
        inserted=len(items),
        report=compute_pilot_report(
            all_records,
            _targets(),
            view_mode="synthetic_demo",
            coverage_counts=_coverage_counts(all_records),
            major_incidents=_major_incident_count(),
        ),
    )


@bp.get("/api/pilot/export")
@member_required(admin=True)
def pilot_export():
    """按团队管理员权限导出试点记录与指标核对结果（支持 json / csv / md），默认仅导出已授权真实试点记录。"""
    fmt = (request.args.get("fmt") or "json").strip().lower()
    source = (request.args.get("source") or "real_pilot").strip().lower()
    if source not in ("real_pilot", "synthetic_demo"):
        source = "real_pilot"
    all_records = collect_existing_records()
    cov_counts = _coverage_counts(all_records)
    if source == "real_pilot":
        records = [r for r in all_records if r.get("source") == "real_pilot" and bool(r.get("authorized"))]
    else:
        records = [r for r in all_records if r.get("source") == "synthetic_demo"]
    scfg = _study_config()
    records = _apply_study_rules(records, scfg)
    report = compute_pilot_report(
        [r for r in records if not r["censored"]],
        _targets(),
        view_mode=source,
        coverage_counts=cov_counts,
        major_incidents=_major_incident_count(),
    )
    metric_keys = {
        "weekly_independent_teams": "独立可复核交付团队",
        "first_pass_rate": "首次通过率",
        "confirm_to_approve_hours": "确认到人审通过（小时）",
        "rework_14d_rate": "14 天返工率",
        "research_repro_passed": "科研复跑通过",
        "cost_per_qualified_cny": "每份合格成果成本（CNY）",
    }
    arms = (("baseline", "对照组"), ("teamagent", "实验组"))
    if fmt == "csv":
        buf = io.StringIO()
        cols = ["record_type", "metric", "value", "numerator", "denominator", "missing_count",
                "min_sample_per_arm", "censoring_rule", "censoring_max_open_days",
                "team_label", "track", "arm", "task_tag", "task_type", "difficulty", "task_ref", "source", "dedup_key",
                "week_key", "confirmed_at", "approved_at", "delivered_at", "qualified",
                "first_pass", "rework_within_14d", "repro_passed", "independent_reuse",
                "failure_reason", "model_cost_cny", "compute_cost_cny", "human_review_min", "wait_min",
                "rollback_min", "existing_ai_tools", "censored", "censor_reason", "anomaly_category"]
        w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        def safe_row(row):
            return {k: "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v
                    for k, v in row.items()}

        for arm, _label in arms:
            for metric in metric_keys:
                results = report[arm][metric]
                w.writerow(safe_row(dict(scfg, **results, record_type="metric", metric=metric, arm=arm,
                                         task_tag=scfg[f"{arm}_tag"], source=source) |
                                    {"value": results.get("value", results.get("mean"))}))
        for r in records:
            w.writerow(safe_row(dict(r, record_type="sample")))
        return Response(buf.getvalue(), mimetype="text/csv; charset=utf-8")
    if fmt == "md":
        ta = report["teamagent"]
        ba = report["baseline"]
        cmp = report["comparison"]
        cov = report["coverage"]
        lines = [
            "# TeamAgent 3.3.0 试点对照报告",
            f"- 统计视图：`{report['view_mode']}` · 对照标签：`{scfg['baseline_tag']}` vs 实验标签：`{scfg['teamagent_tag']}`",
            f"- 样本门槛：每组 `>= {scfg['min_sample_per_arm']}` · 截尾规则：`{scfg['censoring_rule']}`（超时 {scfg['censoring_max_open_days']} 天）",
            f"- 真实试点记录：{cov['real_pilot_records']} 条（{cov['real_pilot_status']}）；未授权真实：{cov.get('unauthorized_real_records', 0)} 条；合成演练记录：{cov['synthetic_demo_records']} 条",
            f"- 结论范围：{cov['conclusion_scope']}",
            f"- 扩点建议：{cmp.get('expand_decision', '')}（expand_recommended={'是' if cmp['expand_recommended'] else '否'}）",
            f"- 主指标（每周独立完成≥1次可复核交付团队数）：{ta['weekly_independent_teams']['value']}（二次独立交付团队：{ta['weekly_independent_teams']['second_delivery_team_count']}）",
            f"- 样本数与失败记录：对照 合格 {ba['qualified_deliveries']} / 失败 {ba['failed_attempts']}；接入 合格 {ta['qualified_deliveries']} / 失败 {ta['failed_attempts']}",
            "",
            "| 指标 | 对照组 分子/分母（缺失） | 实验组 分子/分母（缺失） |",
            "| --- | --- | --- |",
        ]
        for metric, label in metric_keys.items():
            values = [report[arm][metric] for arm, _label in arms]
            cells = [f"{v['numerator']}/{v['denominator']}（缺失 {v['missing_count']}）" for v in values]
            lines.append(f"| {label} | {' | '.join(cells)} |")
        lines.extend(["", "## 失败与截尾记录", ""])
        for arm, label in arms:
            for r in records:
                if r["arm"] == arm and (r["censored"] or not r.get("qualified")):
                    ref = r.get("dedup_key") or r.get("task_ref") or r.get("id") or "缺少标识"
                    reason = r["censor_reason"] or r.get("failure_reason") or "缺少失败归因"
                    lines.append(f"- {label} {ref} · {reason} · 归因 {r['anomaly_category'] or '—'}")
        return Response("\n".join(lines) + "\n", mimetype="text/markdown; charset=utf-8")
    return ok(report=report, records=records, study_config=_study_config())
