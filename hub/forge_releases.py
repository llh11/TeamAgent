"""Versioned team-only distribution of approved live Forge strategies."""

import hashlib
import json
import math
import re
import secrets
import time

import forge
import forge_eval
import humans
import projects
import store
from auth import fail, member_required, ok
from flask import Blueprint, Response, g, request

bp = Blueprint("forge_releases", __name__)
SETTINGS_KEY = "forge_v4_releases"
DIGEST = re.compile(r"[a-f0-9]{64}")


def releases():
    return store.read_project_setting(SETTINGS_KEY, {})


def active_releases():
    project = projects.current()
    if not project or project["state"] != "active":
        return []
    active = [release for release in releases().values()
              if release["active"] and release["team_id"] == store.team_id()]
    if not active:
        return []
    eligible = {asset["id"] for asset in forge.engine().snapshot()["assets"] if asset["state"] != "quarantined"}
    return [release for release in active if release["strategy_id"] in eligible]


def prompt_name(release):
    return "teamagent-forge-" + release["id"]


def prompt(release):
    return {
        "name": prompt_name(release),
        "description": release["applicability"],
    }


@bp.post("/api/engine/releases/evaluations")
@member_required(admin=True, mcp=False)
def pre_register():
    import repo

    if not projects.execution_allowed(g.me["id"]):
        return fail("当前项目处于只读状态", 409)
    data = request.get_json(silent=True) or {}
    samples = data.get("samples")
    if not isinstance(samples, list) or not 6 <= len(samples) <= 20:
        return fail("预登记 6 至 20 个冻结盲测样本")
    asset = next((item for item in forge.engine().snapshot()["assets"] if item["id"] == data.get("strategy_id")), None)
    if not asset or asset["state"] == "quarantined":
        return fail("策略不存在或已隔离", 409)
    runner = str(data.get("runner_id") or "")
    from runner_nodes import key_status

    if not key_status(runner).get("active"):
        return fail("请选择已签发有效独立节点凭证的 Runner", 422)
    try:
        budget = float(data["budget_cny"])
        if not math.isfinite(budget) or budget <= 0:
            raise ValueError("Invalid budget")
    except (KeyError, TypeError, ValueError):
        return fail("请填写整个盲测批次的正数预算")
    frozen = {r["path"]: {"rev": r["rev"], "sha": r["sha"]} for r in repo.tree()}
    plan = []
    seen = set()
    for sample in samples:
        if not isinstance(sample, dict) or not isinstance(sample.get("paths"), list):
            return fail("请为每个样本填写冻结输入路径")
        paths = sample["paths"]
        command = str(sample.get("command") or "").strip()
        outputs = sample.get("outputs")
        if (not paths or len(paths) > 40 or any(not isinstance(p, str) or p not in frozen for p in paths)
                or not command or len(command) > 1000 or not isinstance(outputs, list) or not outputs
                or any(not isinstance(p, str) or repo.clean_path(p) != p for p in outputs)):
            return fail("样本输入、验收命令或产物清单无效")
        key = (tuple(sorted(set(paths))), command)
        if key in seen or "teamagent-forge-strategy.json" in paths:
            return fail("盲测样本须独立，且不得占用策略文件路径")
        seen.add(key)
        plan.append({"files": {p: frozen[p] for p in sorted(set(paths))}, "command": command, "outputs": outputs})
    strategy = json.dumps(asset["strategy"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    bid = secrets.token_hex(16)
    summary = {"evidence_source": "managed_runner", "strategy_sha256": hashlib.sha256(strategy.encode()).hexdigest(),
               "strategy": strategy, "plan": plan, "runner_id": runner}
    store.run(
        "INSERT INTO forge_eval_batches(id,strategy_id,strategy_version,sample_version,model_version,env_id,budget_cny,"
        "order_mode,seed,rules_json,verdict,summary_json,governance_state,created_by,created_at) "
        "VALUES(?,?,?,'frozen-blind','runner','managed',?,'random',0,'{}','running',?,'candidate',?,?)",
        (bid, asset["id"], str(data.get("version") or "1")[:40], budget,
         json.dumps(summary, ensure_ascii=False), g.me["id"], time.time()),
    )
    humans.audit("forge.v4_blind_plan", f"forge:{bid}", {"samples": len(plan), "strategy_sha256": summary["strategy_sha256"]})
    return ok(batch_id=bid, sample_count=len(plan))


def _batch(batch_id):
    row = store.row("SELECT * FROM forge_eval_batches WHERE id=?", (batch_id,))
    if row and json.loads(row["summary_json"] or "{}").get("evidence_source") == "managed_runner":
        return row
    return None


def _evaluated_jobs(batch_id):
    rows = store.rows(
        "SELECT id,state,exit_code,data_scope,artifact_digests FROM runner_jobs "
        "WHERE project_id=? AND JSON_UNQUOTE(JSON_EXTRACT(data_scope,'$.eval_run.batch_id'))=? ORDER BY id",
        (store.project_id(), batch_id),
    )
    return {json.loads(r["data_scope"])["eval_run"]["run_id"]: r for r in rows}


@bp.post("/api/engine/releases/evaluations/<batch_id>/claim")
@member_required(mcp=False)
def claim_evaluation(batch_id):
    import runners

    if not projects.execution_allowed(g.me["id"]):
        return fail("当前项目处于只读状态", 409)
    batch = _batch(batch_id)
    if not batch or batch["verdict"] != "running":
        return fail("无可领取的对应盲测批次", 404)
    summary = json.loads(batch["summary_json"])
    jobs = _evaluated_jobs(batch_id)
    pending = [(i, arm) for i in range(len(summary["plan"])) for arm in ("off", "on") if f"{i}:{arm}" not in jobs]
    if not pending:
        return ok(job=None)
    i, arm = secrets.choice(pending)
    sample = summary["plan"][i]
    options = {"runner_id": summary["runner_id"], "command": sample["command"], "mode": "isolated",
               "outputs": sample["outputs"], "task_kind": "cpu_repro_verify"}
    context = {"batch_id": batch_id, "run_id": f"{i}:{arm}", "arm": arm,
               "frozen_files": sample["files"], "strategy": summary["strategy"] if arm == "on" else ""}
    status, result = runners.claim_job(g.me, options, eval_context=context)
    if status != 200:
        from flask import jsonify
        return jsonify(result), status
    return ok(job_id=result["job"]["id"])


@bp.post("/api/engine/releases/evaluations/<batch_id>/finish")
@member_required(admin=True, mcp=False)
def finalize_evaluation(batch_id):
    if not projects.execution_allowed(g.me["id"]):
        return fail("当前项目处于只读状态", 409)
    batch = _batch(batch_id)
    if not batch or batch["verdict"] != "running":
        return fail("无待结算盲测批次", 404)
    summary = json.loads(batch["summary_json"])
    jobs = _evaluated_jobs(batch_id)
    pairs = []
    cost = 0.0
    passing = True
    for i in range(len(summary["plan"])):
        pair = {arm: jobs.get(f"{i}:{arm}") for arm in ("off", "on")}
        for job in pair.values():
            if not job or job["state"] in ("claimed", "running", "running_confirmed", "cancelling"):
                return fail("等待所有冻结配对作业结束", 409)
            ds = json.loads(job["data_scope"])
            if ds.get("cost_source") not in ("metered", "reported"):
                return fail("缺少实际算力计量", 422)
            cost += ds["cost_cny"]
        passing = passing and pair["on"]["state"] == "completed" and pair["on"]["exit_code"] == 0
        pairs.append({arm: job["id"] for arm, job in pair.items()})
    summary.update(runner_job_pairs=pairs, actual_compute_cost_cny=cost)
    verdict = "pass_candidate_for_trial" if passing and cost <= batch["budget_cny"] else "reject_live_trial"
    store.run("UPDATE forge_eval_batches SET verdict=?,summary_json=? WHERE id=? AND verdict='running'",
              (verdict, json.dumps(summary, ensure_ascii=False), batch_id))
    humans.audit("forge.v4_blind_result", f"forge:{batch_id}", {"verdict": verdict, "pairs": len(pairs), "compute_cost_cny": cost})
    return ok(batch_id=batch_id, verdict=verdict, pairs=len(pairs), compute_cost_cny=cost)


def _live_pairs(db, batch):
    summary = json.loads(batch["summary_json"] or "{}")
    pairs = summary.get("runner_job_pairs")
    if summary.get("evidence_source") != "managed_runner" or not isinstance(pairs, list) or len(pairs) < 6:
        raise ValueError("需要至少 6 组由受管执行器记录的真实盲测配对")
    checked = []
    used = set()
    for pair in pairs:
        ids = (pair.get("off"), pair.get("on"))
        if any(type(jid) is not int or jid in used for jid in ids) or ids[0] == ids[1]:
            raise ValueError("盲测试用证据包含重复或无效作业编号")
        used.update(ids)
        jobs = [db.execute(
            "SELECT task_id,mode,state,exit_code,workspace_snapshot,artifact_digests,data_scope,finished_at,claimed_by "
            "FROM runner_jobs WHERE id=? AND project_id=?", (jid, store.project_id()),
        ).fetchone() for jid in ids]
        if not all(jobs):
            raise ValueError("盲测作业缺失或不属于此项目")
        off, on = jobs
        if not off["workspace_snapshot"] or off["workspace_snapshot"] != on["workspace_snapshot"]:
            raise ValueError("盲测配对须基于同一冻结工作区")
        for label, job in zip(("off", "on"), jobs):
            ds = json.loads(job["data_scope"] or "{}")
            link = ds.get("eval_run") or {}
            hashes = json.loads(job["artifact_digests"] or "{}")
            if (job["task_id"] != 0 or job["mode"] != "isolated" or not job["finished_at"]
                    or job["claimed_by"] == g.me["id"] or link.get("batch_id") != batch["id"]
                    or link.get("arm") != label or not hashes
                    or any(not DIGEST.fullmatch(str(value)) for value in hashes.values())):
                raise ValueError("真实配对须有冻结输入、不同审核人与执行者、明确组别和产物 SHA-256")
        if on["state"] != "completed" or on["exit_code"] != 0:
            raise ValueError("Forge ON 组存在未通过的验收作业")
        checked.append({"off": ids[0], "on": ids[1]})
    return checked


@bp.get("/api/engine/releases")
@member_required()
def list_releases():
    return ok(releases=[{k: v for k, v in release.items() if k != "markdown"} for release in active_releases()])


@bp.post("/api/engine/releases")
@member_required(admin=True, mcp=False)
def approve_release():
    if not projects.execution_allowed(g.me["id"]):
        return fail("当前项目处于只读状态", 409)
    body = request.get_json(silent=True) or {}
    batch_id = str(body.get("batch_id") or "")[:120]
    applicability = str(body.get("applicability") or "").strip()[:500]
    if len(applicability) < 10:
        return fail("请明确填写试用场景及不适用边界")
    with store.tx() as db:
        batch = db.execute("SELECT * FROM forge_eval_batches WHERE id=?", (batch_id,)).fetchone()
        if not batch or batch["verdict"] != "pass_candidate_for_trial":
            return fail("评测未通过试用门槛", 409)
        if batch["created_by"] == g.me["id"]:
            return fail("请由独立审核人批准试用", 403)
        try:
            evidence = _live_pairs(db, batch)
        except ValueError as error:
            return fail(str(error), 422)
        asset = next((a for a in forge.engine().snapshot()["assets"] if a["id"] == batch["strategy_id"]), None)
        if not asset or asset["state"] == "quarantined":
            return fail("策略不存在或已隔离", 409)
        strategy_bytes = json.dumps(asset["strategy"], sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
        digest = hashlib.sha256(strategy_bytes).hexdigest()
        captured = json.loads(batch["summary_json"]).get("strategy_sha256")
        if digest != captured:
            return fail("策略内容已变更，请重新执行真实评测", 409)
        records = store.get_cfg_in_tx(db, SETTINGS_KEY, {}, for_update=True)
        ident = hashlib.sha256(f"{batch_id}:{digest}".encode()).hexdigest()[:20]
        if ident in records:
            return fail("该盲测批次已生成试用版本", 409)
        prior_id = None
        for prior in records.values():
            if prior["strategy_id"] == asset["id"] and prior["team_id"] == store.team_id() and prior["active"]:
                prior["active"] = False
                prior_id = prior["id"]
        md = forge_eval.render_skill_md(asset, release_metadata={
            "teamagent-release": ident,
            "teamagent-version": batch["strategy_version"],
            "teamagent-strategy-sha256": digest,
        }).replace("Exported from TeamAgent Forge 3.0", "Exported from TeamAgent Forge 4.0")
        release = {
            "id": ident, "version": batch["strategy_version"], "team_id": store.team_id(),
            "strategy_id": asset["id"], "strategy_sha256": digest, "applicability": applicability,
            "batch_id": batch_id, "evidence": evidence, "approved_by": g.me["id"], "approved_at": time.time(),
            "markdown": md + f"\n## Trial applicability\n\n{applicability}\n", "active": True,
            "previous_release_id": prior_id,
        }
        records[ident] = release
        store.set_cfg_in_tx(db, SETTINGS_KEY, records)
    humans.audit("forge.v4_trial_approved", f"forge:{ident}", {"batch_id": batch_id, "strategy_sha256": digest})
    return ok(release={k: v for k, v in release.items() if k != "markdown"})


@bp.get("/api/engine/releases/<ident>/SKILL.md")
@member_required()
def download_release(ident):
    release = next((row for row in active_releases() if row["id"] == ident), None)
    if not release:
        return fail("试用版本不存在或已撤回", 404)
    return Response(release["markdown"], mimetype="text/markdown", headers={
        "Content-Disposition": 'attachment; filename="SKILL.md"', "Cache-Control": "no-store",
    })


@bp.post("/api/engine/releases/<ident>/rollback")
@member_required(admin=True, mcp=False)
def rollback(ident):
    if not projects.execution_allowed(g.me["id"]):
        return fail("当前项目处于只读状态", 409)
    with store.tx() as db:
        records = store.get_cfg_in_tx(db, SETTINGS_KEY, {}, for_update=True)
        release = records.get(ident)
        if not release or not release["active"] or release["team_id"] != store.team_id():
            return fail("没有可撤回的当前试用版本", 404)
        release["active"] = False
        release["revoked_by"] = g.me["id"]
        release["revoked_at"] = time.time()
        prior = records.get(release.get("previous_release_id"))
        restored = None
        if (prior and not prior.get("revoked_at") and prior["team_id"] == release["team_id"]
                and prior["strategy_id"] == release["strategy_id"]):
            eligible = {asset["id"] for asset in forge.engine().snapshot()["assets"] if asset["state"] != "quarantined"}
            if prior["strategy_id"] in eligible:
                prior["active"] = True
                restored = prior["id"]
        store.set_cfg_in_tx(db, SETTINGS_KEY, records)
    humans.audit("forge.v4_trial_rollback", f"forge:{ident}", {
        "strategy_sha256": release["strategy_sha256"], "restored_release_id": restored,
    })
    return ok(release_id=ident, restored_release_id=restored)
