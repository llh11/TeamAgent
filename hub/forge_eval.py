"""Direction 4: Forge 3.0 — Eval-Driven Memory metrics, auto-pruning, and SKILL.md Skill Market."""
import re

from flask import Blueprint, Response, g, request

import forge
import humans
from auth import fail, member_required, ok

bp = Blueprint("forge_eval", __name__)


def _slug(text, fallback):
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:40]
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


def render_skill_md(asset):
    """Render a verified Forge strategy as a standard SKILL.md package."""
    st = asset.get("strategy") or {}
    title = st.get("title") or asset["id"][:12]
    name = _slug(title, asset["id"])
    summary = (st.get("summary") or st.get("when") or title).replace("\n", " ").strip()[:200]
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
        f"description: {summary}",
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
