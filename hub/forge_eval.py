"""Direction 4 & 3.1.0: Forge Eval-Driven Memory metrics, paired ON/OFF evaluation, governance, and SKILL.md Market."""
import json
import re
import secrets
import time

from flask import Blueprint, Response, g, request

import forge
import forge_paired
import humans
import store
from auth import fail, member_required, ok

bp = Blueprint("forge_eval", __name__)


def _slug(text, fallback):
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:40].rstrip("-")
    return s or f"forge-{fallback[:8]}"


def evaluate_strategies():
    """Compute quantitative eval metrics (pass rate, reuse count, ROI score) for each Forge strategy."""
    f = forge.engine()
    snap = f.snapshot()
    reuse_stats = {}
    with f.db() as c:
        for r in c.execute("SELECT asset, outcome FROM forge_reuse WHERE scope=?", (f.scope,)):
            slot = reuse_stats.setdefault(r["asset"], {"passes": 0, "fails": 0})
            if r["outcome"] == "checks_passed":
                slot["passes"] += 1
            else:
                slot["fails"] += 1

    evaluated = []
    for a in snap["assets"]:
        ev_pass = sum(1 for e in a["evidence"] if e.get("outcome") == "checks_passed")
        ev_fail = sum(1 for e in a["evidence"] if e.get("outcome") != "checks_passed")
        rs = reuse_stats.get(a["id"], {"passes": 0, "fails": 0})
        passes = ev_pass + rs["passes"]
        fails = ev_fail + rs["fails"]
        trials = passes + fails
        pass_rate = round(passes / trials, 3) if trials else 0.0
        quality = (a.get("quality") or {}).get("index", 0)
        roi = round(pass_rate * quality * (1 + 0.15 * rs["passes"]), 2)
        if a["state"] == "quarantined":
            rec = "quarantined"
        elif trials >= 3 and pass_rate < 0.5:
            rec = "quarantine"
        elif pass_rate >= 0.8 and quality >= 70 and a["stages"].get("admitted"):
            rec = "promote"
        else:
            rec = "keep"
        evaluated.append({
            "id": a["id"],
            "title": (a.get("strategy") or {}).get("title") or a["id"][:12],
            "intent": (a.get("strategy") or {}).get("intent") or "general",
            "state": a["state"],
            "admitted": bool(a["stages"].get("admitted")),
            "quality_index": quality,
            "trials": trials,
            "passes": passes,
            "fails": fails,
            "reuse_passes": rs["passes"],
            "pass_rate": pass_rate,
            "roi_score": roi,
            "recommendation": rec,
        })
    evaluated.sort(key=lambda x: (-x["roi_score"], -x["pass_rate"], x["id"]))
    return evaluated


def render_skill_md(asset, *, release_metadata=None):
    """Render a verified Forge strategy as a standard SKILL.md package."""
    st = asset.get("strategy") or {}
    title = st.get("title") or asset["id"][:12]
    name = _slug(title, asset["id"])
    summary = " ".join(str(st.get("summary") or st.get("when") or title).split())[:200] or name
    signals = st.get("signals") or []
    when = st.get("when") or ""
    preconditions = st.get("preconditions") or []
    steps = st.get("steps") or []
    checks = st.get("validation") or st.get("checks") or st.get("verification") or []
    boundaries = st.get("limits") or st.get("boundaries") or []

    def _as_list(v):
        if not v:
            return []
        return v if isinstance(v, list) else [str(v)]

    lines = [
        "---",
        f"name: {name}",
        f"description: {json.dumps(summary, ensure_ascii=False)}",
    ]
    if release_metadata:
        lines.extend(["metadata:", *[
            f"  {key}: {json.dumps(str(value), ensure_ascii=False)}" for key, value in release_metadata.items()
        ]])
    lines += [
        "---",
        "",
        f"# {title}",
        "",
        f"> Exported from TeamAgent Forge 3.0 (`{asset['id']}`, quality index: {(asset.get('quality') or {}).get('index', 0)})",
        "",
    ]
    if when:
        lines += ["## When to Apply", str(when), ""]
    if signals:
        lines += ["## Trigger Signals", *[f"- `{s}`" for s in _as_list(signals)], ""]
    if preconditions:
        lines += ["## Preconditions", *[f"- {p}" for p in _as_list(preconditions)], ""]
    if steps:
        lines += ["## Ordered Steps", *[f"{i}. {s}" for i, s in enumerate(_as_list(steps), 1)], ""]
    if checks:
        lines += ["## Verification Checklist", *[f"- [ ] {c}" for c in _as_list(checks)], ""]
    if boundaries:
        lines += ["## Boundaries & Non-Goals", *[f"- {b}" for b in _as_list(boundaries)], ""]
    return "\n".join(lines).strip() + "\n"


@bp.get("/api/engine/eval")
@member_required()
def engine_eval():
    items = evaluate_strategies()
    summary = {
        "total": len(items),
        "promote_candidates": sum(1 for x in items if x["recommendation"] == "promote"),
        "quarantine_candidates": sum(1 for x in items if x["recommendation"] == "quarantine"),
        "avg_pass_rate": round(sum(x["pass_rate"] for x in items) / len(items), 3) if items else 0.0,
    }
    return ok(strategies=items, summary=summary)


@bp.post("/api/engine/eval/prune")
@member_required(admin=True)
def engine_eval_prune():
    import math
    import commons
    d = request.get_json(silent=True) or {}
    try:
        min_trials = max(1, int(d.get("min_trials") or 3))
        min_pass_rate = float(d.get("min_pass_rate") if d.get("min_pass_rate") is not None else 0.5)
    except (ValueError, TypeError):
        return fail("参数格式无效", 400)
    if not math.isfinite(min_pass_rate) or min_pass_rate < 0 or min_pass_rate > 1:
        return fail("min_pass_rate 必须是 0 到 1 之间的有限数字", 400)
    f = forge.engine()
    tl = commons.team_library()
    pruned = []
    for item in evaluate_strategies():
        if item["state"] != "quarantined" and item["trials"] >= min_trials and item["pass_rate"] < min_pass_rate:
            f.review(item["id"], "quarantined", str(g.me["id"]))
            try:
                tl.review(item["id"], "quarantined", str(g.me["id"]))
            except Exception:
                pass
            try:
                commons.withdraw_source(item["id"])
            except Exception:
                pass
            pruned.append(item["id"])
    if pruned:
        humans.audit("forge.eval_prune", "forge", {"pruned": pruned, "min_trials": min_trials, "min_pass_rate": min_pass_rate})
    return ok(pruned=pruned, count=len(pruned))


@bp.get("/api/engine/skills")
@member_required()
def engine_skills_list():
    """Organization Skill Market: list admitted Forge strategies exportable as SKILL.md."""
    metrics = {x["id"]: x for x in evaluate_strategies()}
    skills = []
    for a in forge.engine().snapshot()["assets"]:
        if a["state"] == "quarantined":
            continue
        st = a.get("strategy") or {}
        m = metrics.get(a["id"], {})
        skills.append({
            "id": a["id"],
            "slug": _slug(st.get("title"), a["id"]),
            "title": st.get("title") or a["id"][:12],
            "summary": st.get("summary") or "",
            "admitted": bool(a["stages"].get("admitted")),
            "quality_index": m.get("quality_index", 0),
            "pass_rate": m.get("pass_rate", 0.0),
            "roi_score": m.get("roi_score", 0.0),
            "skill_md_url": f"/api/engine/skills/{a['id']}/SKILL.md",
        })
    skills.sort(key=lambda x: (-x["roi_score"], -x["quality_index"]))
    return ok(skills=skills)


@bp.get("/api/engine/skills/<aid>/SKILL.md")
@member_required()
def engine_skill_download(aid):
    match = next((a for a in forge.engine().snapshot()["assets"] if a["id"] == aid), None)
    if not match:
        return fail("策略不存在", 404)
    if match["state"] == "quarantined":
        return fail("该策略已被隔离，不能导出为 Skill", 409)
    md = render_skill_md(match)
    return Response(
        md,
        mimetype="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'inline; filename="SKILL.md"', "Cache-Control": "no-store"},
    )


# --- TeamAgent 3.1.0: Paired Forge ON/OFF Controlled Evaluation & Governance ---

def _upsert_governance(strategy_id, new_state, batch_id="", approved_team=None, share_authorized=None,
                       share_applicability=None, actor_id=None, note=""):
    now = time.time()
    existing = store.row("SELECT * FROM forge_strategy_governance WHERE strategy_id=?", (strategy_id,))
    prev_state = existing["state"] if existing else "candidate"
    history = []
    if existing and existing.get("history_json"):
        try:
            history = json.loads(existing["history_json"])
        except Exception:
            history = []
    history.append({
        "ts": now,
        "from": prev_state,
        "to": new_state,
        "batch_id": batch_id or (existing["last_batch_id"] if existing else ""),
        "actor_id": actor_id,
        "note": note,
    })
    sa = (1 if share_authorized else 0) if share_authorized is not None else (existing["share_authorized"] if existing else 0)
    sapp = share_applicability if share_applicability is not None else (existing["share_applicability"] if existing else "")
    team_val = approved_team if approved_team is not None else (existing["approved_team"] if existing else "")
    b_val = batch_id or (existing["last_batch_id"] if existing else "")
    with store.tx() as db:
        db.execute(
            "INSERT INTO forge_strategy_governance(strategy_id,state,prev_state,last_batch_id,approved_team,"
            "share_authorized,share_applicability,updated_by,updated_at,history_json) VALUES(?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(strategy_id) DO UPDATE SET state=excluded.state,prev_state=excluded.prev_state,"
            "last_batch_id=excluded.last_batch_id,approved_team=excluded.approved_team,"
            "share_authorized=excluded.share_authorized,share_applicability=excluded.share_applicability,"
            "updated_by=excluded.updated_by,updated_at=excluded.updated_at,history_json=excluded.history_json",
            (strategy_id, new_state, prev_state, b_val, team_val, sa, sapp, actor_id, now,
             json.dumps(history[-50:], ensure_ascii=False)),
        )
    return store.row("SELECT * FROM forge_strategy_governance WHERE strategy_id=?", (strategy_id,))


@bp.get("/api/engine/eval/samples")
@member_required()
def engine_eval_samples():
    samples = [
        {"task_id": s["task_id"], "split": s["split"], "category": s["category"], "title": s["title"]}
        for s in forge_paired.CONTROLLED_SAMPLES
    ]
    return ok(
        sample_version=forge_paired.SAMPLE_VERSION,
        total=len(samples),
        tuning_count=sum(1 for s in samples if s["split"] == "tuning"),
        blind_count=sum(1 for s in samples if s["split"] == "blind"),
        rules=forge_paired.DEFAULT_EVAL_RULES,
        limitations=forge_paired.SAMPLE_LIMITATIONS,
        samples=samples,
    )


@bp.post("/api/engine/eval/batches")
@member_required()
def engine_eval_run_batch():
    d = request.get_json(silent=True) or {}
    strategy_id = str(d.get("strategy_id") or "candidate-default").strip()[:80]
    strategy_version = str(d.get("strategy_version") or "v1.0").strip()[:40]
    sample_version = str(d.get("sample_version") or forge_paired.SAMPLE_VERSION).strip()[:40]
    model_version = str(d.get("model_version") or "fixed-local-eval-v1").strip()[:80]
    env_id = str(d.get("env_id") or "teamagent-eval-env-py312").strip()[:80]
    order_mode = str(d.get("order_mode") or "alternating").strip()
    if order_mode not in ("alternating", "random"):
        return fail("order_mode 仅支持 alternating 或 random", 400)
    profile = str(d.get("profile") or "default").strip()
    if profile not in ("default", "check_regression", "cost_degradation"):
        return fail("profile 仅支持 default / check_regression / cost_degradation", 400)
    try:
        budget_cny = float(d.get("budget_cny") if d.get("budget_cny") is not None else 5.0)
        seed = int(d.get("seed") if d.get("seed") is not None else 42)
        max_blind = int(d["max_blind_tasks"]) if d.get("max_blind_tasks") is not None else None
    except (ValueError, TypeError):
        return fail("budget_cny / seed / max_blind_tasks 参数无效", 400)
    if budget_cny <= 0:
        return fail("budget_cny 必须大于 0", 400)

    rules_override = d.get("rules") if isinstance(d.get("rules"), dict) else None
    summary, runs = forge_paired.evaluate_paired_batch(
        strategy_id=strategy_id,
        strategy_version=strategy_version,
        sample_version=sample_version,
        model_version=model_version,
        env_id=env_id,
        budget_cny=budget_cny,
        order_mode=order_mode,
        seed=seed,
        executor=f"member:{g.me['id']}:{g.me['name']}",
        profile=profile,
        rules_override=rules_override,
        max_blind_tasks=max_blind,
    )
    batch_id = f"fev-{int(time.time())}-{secrets.token_hex(4)}"
    now = time.time()
    gov_state = "quarantined" if summary["verdict"] == "reject_check_regression" else "candidate"
    with store.tx() as db:
        db.execute(
            "INSERT INTO forge_eval_batches(id,strategy_id,strategy_version,sample_version,model_version,env_id,"
            "budget_cny,order_mode,seed,rules_json,verdict,summary_json,governance_state,created_by,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                batch_id, strategy_id, strategy_version, sample_version, model_version, env_id,
                budget_cny, order_mode, seed, json.dumps(summary["rules"], ensure_ascii=False),
                summary["verdict"], json.dumps(summary, ensure_ascii=False), gov_state, g.me["id"], now,
            ),
        )
        for r in runs:
            db.execute(
                "INSERT INTO forge_eval_runs(batch_id,task_id,split,category,mode,run_order,strategy_id,"
                "strategy_version,sample_version,executor,model_version,env_id,budget_cny,exit_code,"
                "artifact_sha256,duration_sec,review_sec,rework_count,cost_cny,severe_error,check_detail,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    batch_id, r["task_id"], r["split"], r["category"], r["mode"], r["run_order"],
                    r["strategy_id"], r["strategy_version"], r["sample_version"], r["executor"],
                    r["model_version"], r["env_id"], r["budget_cny"], r["exit_code"],
                    r["artifact_sha256"], r["duration_sec"], r["review_sec"], r["rework_count"],
                    r["cost_cny"], r["severe_error"], r["check_detail"], r["created_at"],
                ),
            )
    gov = _upsert_governance(
        strategy_id, gov_state, batch_id=batch_id, actor_id=g.me["id"],
        note=f"配对评测完成 ({summary['verdict']})",
    )
    humans.audit("forge.paired_eval_run", "forge", {
        "batch_id": batch_id, "strategy_id": strategy_id, "strategy_version": strategy_version,
        "sample_version": sample_version, "verdict": summary["verdict"],
    })
    md = forge_paired.render_markdown_report(batch_id, summary, runs)
    return ok(batch_id=batch_id, summary=summary, runs=runs, governance=gov, markdown=md)


@bp.get("/api/engine/eval/batches")
@member_required()
def engine_eval_list_batches():
    rows = store.rows(
        "SELECT id,strategy_id,strategy_version,sample_version,model_version,env_id,budget_cny,"
        "order_mode,seed,verdict,governance_state,approved_team,reviewed_by,reviewed_at,created_at "
        "FROM forge_eval_batches ORDER BY created_at DESC LIMIT 30"
    )
    return ok(batches=rows)


@bp.get("/api/engine/eval/batches/<batch_id>")
@member_required()
def engine_eval_get_batch(batch_id):
    row = store.row("SELECT * FROM forge_eval_batches WHERE id=?", (batch_id,))
    if not row:
        return fail("评测批次不存在", 404)
    runs = store.rows("SELECT * FROM forge_eval_runs WHERE batch_id=? ORDER BY id ASC", (batch_id,))
    summary = json.loads(row["summary_json"] or "{}")
    if summary.get("evidence_source") == "managed_runner":
        public = {k: v for k, v in summary.items() if k in {"evidence_source", "strategy_sha256", "actual_compute_cost_cny"}}
        batch = {k: v for k, v in row.items() if k not in {"summary_json", "rules_json"}}
        return ok(batch=batch, summary=public, runs=[], governance=None, markdown="")
    gov = store.row("SELECT * FROM forge_strategy_governance WHERE strategy_id=?", (row["strategy_id"],))
    md = forge_paired.render_markdown_report(batch_id, summary, runs)
    return ok(batch=row, summary=summary, runs=runs, governance=gov, markdown=md)


@bp.post("/api/engine/eval/batches/<batch_id>/decision")
@member_required(admin=True)
def engine_eval_batch_decision(batch_id):
    row = store.row("SELECT * FROM forge_eval_batches WHERE id=?", (batch_id,))
    if not row:
        return fail("评测批次不存在", 404)
    if json.loads(row["summary_json"] or "{}").get("evidence_source") == "managed_runner":
        return fail("受管盲测批次须通过版本化发布入口批准", 409)
    d = request.get_json(silent=True) or {}
    decision = str(d.get("decision") or "").strip()
    if decision not in ("approve_trial", "keep_candidate", "quarantine"):
        return fail("decision 仅支持 approve_trial / keep_candidate / quarantine", 400)
    note = str(d.get("note") or "").strip()[:300]
    if decision == "approve_trial":
        # 非受管批次都是内置样例：耗时、人审与费用来自预设公式，只能用于回归与验算，不参与试用准入
        return fail("内置样例评测只用于回归与验算，不能作为试用准入依据；请在受管执行器上完成真实盲测，再通过版本化发布入口批准", 409,
                    reason_code="builtin_samples_not_admissible")
    if decision == "keep_candidate":
        approved_team = ""
        new_state = "candidate"
    else:
        approved_team = ""
        new_state = "quarantined"
        try:
            forge.engine().review(row["strategy_id"], "quarantined", str(g.me["id"]))
        except Exception:
            pass
    now = time.time()
    with store.tx() as db:
        db.execute(
            "UPDATE forge_eval_batches SET governance_state=?, approved_team=?, reviewed_by=?, reviewed_at=? WHERE id=?",
            (new_state, approved_team, g.me["id"], now, batch_id),
        )
    gov = _upsert_governance(
        row["strategy_id"], new_state, batch_id=batch_id, approved_team=approved_team,
        actor_id=g.me["id"], note=note or f"人审决定: {decision}",
    )
    humans.audit("forge.paired_eval_decision", "forge", {
        "batch_id": batch_id, "strategy_id": row["strategy_id"], "decision": decision,
        "approved_team": approved_team,
    })
    return ok(batch_id=batch_id, decision=decision, governance=gov)


@bp.post("/api/engine/eval/strategies/<strategy_id>/rollback")
@member_required(admin=True)
def engine_eval_strategy_rollback(strategy_id):
    import commons
    existing = store.row("SELECT * FROM forge_strategy_governance WHERE strategy_id=?", (strategy_id,))
    d = request.get_json(silent=True) or {}
    target_state = str(d.get("target_state") or (existing["prev_state"] if existing and existing["prev_state"] != existing["state"] else "candidate")).strip()
    if target_state not in ("candidate", "quarantined"):
        target_state = "candidate"
    reason = str(d.get("reason") or "管理员手动撤销/回退策略").strip()[:300]
    try:
        commons.withdraw_source(strategy_id)
    except Exception:
        pass
    if target_state == "quarantined":
        try:
            forge.engine().review(strategy_id, "quarantined", str(g.me["id"]))
        except Exception:
            pass
    gov = _upsert_governance(
        strategy_id, target_state, approved_team="", share_authorized=False, share_applicability="",
        actor_id=g.me["id"], note=f"撤销/回退: {reason}",
    )
    humans.audit("forge.strategy_rollback", "forge", {
        "strategy_id": strategy_id, "target_state": target_state, "reason": reason,
    })
    return ok(strategy_id=strategy_id, governance=gov)


@bp.post("/api/engine/eval/strategies/<strategy_id>/share")
@member_required(admin=True)
def engine_eval_strategy_share(strategy_id):
    d = request.get_json(silent=True) or {}
    if not d.get("authorized"):
        return fail("团队之外的分享必须提供明确授权 (authorized=true)", 403)
    applicability = str(d.get("applicability_note") or "").strip()
    if len(applicability) < 10:
        return fail("跨团队分享必须填写至少 10 字的真实适用性说明 (applicability_note)", 422)
    gov = store.row("SELECT * FROM forge_strategy_governance WHERE strategy_id=?", (strategy_id,))
    if not gov or gov["state"] not in ("trial", "admitted"):
        return fail("策略未通过盲测与人审试用准入，禁止跨团队分享", 422)
    batch = store.row("SELECT verdict, summary_json FROM forge_eval_batches WHERE id=?", (gov["last_batch_id"],))
    if batch and json.loads(batch["summary_json"] or "{}").get("evidence_source") != "managed_runner":
        return fail("该策略的评测依据是内置样例，只能用于回归与验算，不能据此跨团队分享", 422,
                    reason_code="builtin_samples_not_admissible")
    if not batch or batch["verdict"] != "pass_candidate_for_trial":
        return fail("关联评测批次未通过准入规则，禁止跨团队分享", 422)
    updated = _upsert_governance(
        strategy_id, gov["state"], share_authorized=True, share_applicability=applicability[:500],
        actor_id=g.me["id"], note="明确授权跨团队分享",
    )
    humans.audit("forge.strategy_share", "forge", {
        "strategy_id": strategy_id, "applicability_note": applicability[:200],
    })
    return ok(strategy_id=strategy_id, governance=updated)
