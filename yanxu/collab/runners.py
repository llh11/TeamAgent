"""Direction 3: Cloud-Edge Hybrid Runner Pool & Research Reproducible Container Manifest."""
import base64
import binascii
import hashlib
import json
import re
import secrets
import tempfile
import time
import zipfile

from flask import Blueprint, g, jsonify, request, send_file

import humans
import paper_work
import papers
import repo
import object_blobs
import store
from auth import fail, member_required, ok
from humans.assets import _blob

bp = Blueprint("runners", __name__)

RUNNER_TTL = 90
_LOCAL_TRIGGERS = re.compile(r"\b(gpu|cuda|nvidia|local[-_ ]?only|intranet|private[-_ ]?data)\b|私有数据|内网|本地显卡|本地算力", re.I)


def _runner_view(r, now):
    caps = json.loads(r["capabilities"] or "[]") if isinstance(r["capabilities"], str) else (r["capabilities"] or [])
    meta = json.loads(r["meta"] or "{}") if isinstance(r.get("meta"), str) else (r.get("meta") or {})
    online = (now - (r["last_seen"] or 0)) < RUNNER_TTL and r["status"] not in ("offline", "disabled")
    accepting = bool(meta.get("accepting_jobs", True)) and r["status"] == "ready"
    return {
        "id": r["id"],
        "kind": r["kind"],
        "label": r["label"],
        "capabilities": caps,
        "status": r["status"] if (now - (r["last_seen"] or 0)) < RUNNER_TTL or r["status"] in ("paused", "disabled") else "offline",
        "online": online,
        "max_slots": r["max_slots"],
        "active_slots": r["active_slots"],
        "available_slots": max(0, (r["max_slots"] or 1) - (r["active_slots"] or 0)) if (online and accepting) else 0,
        "last_seen": r["last_seen"],
        "allowed_projects": meta.get("allowed_projects") or [],
        "image": meta.get("image") or "python:3.12-slim",
        "managed": bool(meta.get("managed")),
        "accepting_jobs": accepting,
        "paused": r["status"] == "paused",
        "disabled": r["status"] == "disabled" or not meta.get("accepting_jobs", True),
        "data_location": meta.get("data_location") or ("local-host" if r["kind"] == "local" else "managed-default"),
        "network_policy": meta.get("network_policy") or "egress-restricted",
        "model_route": meta.get("model_route") or "platform-relay",
        "approved_task_kinds": meta.get("approved_task_kinds") or ["cpu_repro_verify"],
        "max_cost_cny": float(meta.get("max_cost_cny") or 0),
        "spent_cost_cny": round(float(meta.get("spent_cost_cny") or 0), 4),
        "max_memory_mb": int(meta.get("max_memory_mb") or 0),
        "max_timeout_sec": int(meta.get("max_timeout_sec") or 0),
        "ops_owner": meta.get("ops_owner") or "",
        "rate_cpu_cny_per_cpu_hour": float(meta.get("rate_cpu_cny_per_cpu_hour") or 0),
        "rate_mem_cny_per_gb_hour": float(meta.get("rate_mem_cny_per_gb_hour") or 0),
    }


@bp.get("/api/runners")
@member_required()
def runners_list():
    now = time.time()
    with store.project_scope("default"):
        rows = store.rows("SELECT * FROM runner_nodes ORDER BY kind, id")
    items = [_runner_view(r, now) for r in rows]
    import runner_nodes
    for it in items:
        it["node_key"] = runner_nodes.key_status(it["id"])
    summary = {
        "cloud_online": sum(1 for x in items if x["kind"] == "cloud" and x["online"]),
        "local_online": sum(1 for x in items if x["kind"] == "local" and x["online"]),
        "total_available_slots": sum(x["available_slots"] for x in items),
    }
    return ok(runners=items, summary=summary)


@bp.post("/api/runners/register")
@member_required(admin=True)
def runners_register():
    d = request.get_json(silent=True) or {}
    rid = re.sub(r"[^A-Za-z0-9._-]", "", str(d.get("id") or ""))[:64]
    kind = str(d.get("kind") or "cloud").strip().lower()
    if not rid:
        return fail("请提供托管执行器 ID")
    if kind not in ("cloud", "local"):
        return fail("托管执行器类型仅支持 cloud 或 local")
    label = str(d.get("label") or rid).strip()[:120]
    caps = [str(x).strip().lower()[:40] for x in (d.get("capabilities") or []) if str(x).strip()][:20]
    try:
        max_slots = max(1, min(32, int(d.get("max_slots") or 2)))
    except (ValueError, TypeError):
        return fail("max_slots 必须是整数", 400)
    now = time.time()
    with store.project_scope("default"):
        store.run(
            "INSERT INTO runner_nodes(id, kind, label, capabilities, status, max_slots, active_slots, last_seen, meta) "
            "VALUES(?,?,?,?, 'ready', ?, 0, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET kind=excluded.kind, label=excluded.label, capabilities=excluded.capabilities, "
            "status='ready', max_slots=excluded.max_slots, last_seen=excluded.last_seen, meta=excluded.meta",
            (rid, kind, label, json.dumps(caps, ensure_ascii=False), max_slots, now, json.dumps(d.get("meta") or {}, ensure_ascii=False)[:4000]),
        )
        saved = store.row("SELECT * FROM runner_nodes WHERE id=?", (rid,))
    humans.audit("runner.register", f"runner:{rid}", {"kind": kind, "capabilities": caps, "max_slots": max_slots})
    return ok(runner=_runner_view(saved, now))


@bp.post("/api/runners/heartbeat")
@member_required()
def runners_heartbeat():
    d = request.get_json(silent=True) or {}
    rid = str(d.get("id") or "").strip()[:64]
    pid = store.project_id()
    is_admin = g.me.get("role") == "admin"
    import runner_nodes
    if rid and runner_nodes.credential_required(rid):
        return fail("该节点已启用独立节点凭证，心跳必须使用 rn_ 节点密钥（/api/runner-node/heartbeat）", 403,
                    reason_code="node_credential_required", runner_id=rid)
    with store.project_scope("default"):
        row = store.row("SELECT * FROM runner_nodes WHERE id=?", (rid,))
        if not row:
            return fail("托管执行器未注册", 404)
        meta = _jload(row.get("meta"), {})
        allowed = meta.get("allowed_projects") or []
        if not is_admin:
            if meta.get("managed"):
                return fail("仅管理员或节点运维方可执行受管节点心跳", 403, reason_code="runner_heartbeat_forbidden")
            owner_id = meta.get("owner_member_id")
            if owner_id is not None and owner_id != g.me["id"]:
                return fail("无权向非本人所属托管执行器节点发送心跳", 403, reason_code="runner_heartbeat_forbidden")
            if allowed and pid not in allowed:
                return fail(f"当前项目 ({pid}) 未获准操作托管执行器节点 {rid}", 403, reason_code="runner_heartbeat_forbidden")
        admin_locked = row["status"] in ("paused", "disabled") or (meta.get("accepting_jobs", True) is False)
        if admin_locked and not is_admin:
            return fail(
                f"节点 {rid} 当前处于管理员管控状态（{row['status']}），禁止通过心跳覆盖",
                403,
                reason_code="runner_admin_locked",
                runner_status=row["status"],
            )
        req_status = str(d.get("status") or "ready").strip().lower()
        if req_status not in ("ready", "busy", "draining", "offline"):
            req_status = "ready"
        # 槽位由领取/回传/确认终止在服务端记账；只有管理员（运维）可以通过心跳校正，成员心跳不能清空占用槽位
        active = row["active_slots"]
        if is_admin and d.get("active_slots") is not None:
            try:
                active = max(0, min(row["max_slots"], int(d.get("active_slots"))))
            except (ValueError, TypeError):
                return fail("active_slots 必须是整数", 400)
        now = time.time()
        next_status = row["status"] if admin_locked else req_status
        store.run("UPDATE runner_nodes SET status=?, active_slots=?, last_seen=? WHERE id=?", (next_status, active, now, rid))
        updated = store.row("SELECT * FROM runner_nodes WHERE id=?", (rid,))
    return ok(runner=_runner_view(updated, now))


def route_task(task_text, *, prefer_local=False, project_id=None):
    """Route a task between local edge runners (GPU/private data) and 7x24 cloud runners."""
    now = time.time()
    pid = project_id or store.project_id()
    needs_local = bool(prefer_local or _LOCAL_TRIGGERS.search(task_text or ""))
    with store.project_scope("default"):
        rows = store.rows("SELECT * FROM runner_nodes ORDER BY id")
    runners = [_runner_view(r, now) for r in rows]
    online = [
        r for r in runners
        if r["online"]
        and r["status"] == "ready"
        and r["accepting_jobs"]
        and r["available_slots"] > 0
        and (not r["allowed_projects"] or pid in r["allowed_projects"])
    ]
    if needs_local:
        local = [r for r in online if r["kind"] == "local"]
        if local:
            chosen = max(local, key=lambda r: r["available_slots"])
            return {"target": "local", "runner": chosen, "reason": "任务涉及 GPU/私有数据/内网环境，建议使用本地算力节点"}
        return {"target": "local", "runner": None, "reason": "任务需要本地算力/内网节点，当前无在线本地托管执行器"}
    cloud = [r for r in online if r["kind"] == "cloud"]
    if cloud:
        chosen = max(cloud, key=lambda r: r["available_slots"])
        return {"target": "cloud", "runner": chosen, "reason": "常规任务可考虑使用可用的云端托管执行器"}
    local = [r for r in online if r["kind"] == "local"]
    if local:
        chosen = max(local, key=lambda r: r["available_slots"])
        return {"target": "local", "runner": chosen, "reason": "云端托管执行器空闲不足，建议使用在线本地节点"}
    return {"target": "local", "runner": None, "reason": "暂无在线托管执行器"}


@bp.post("/api/runners/route")
@member_required()
def runners_route():
    d = request.get_json(silent=True) or {}
    text = f"{d.get('title', '')} {d.get('detail', '')} {' '.join(d.get('tags') or [])}"
    decision = route_task(text, prefer_local=bool(d.get("prefer_local")))
    decision["dispatch_state"] = "recommended"
    decision["dispatch_label"] = "推荐"
    return ok(**decision)


def _jload(raw, default):
    if isinstance(raw, (dict, list)):
        return raw
    try:
        v = json.loads(raw or "")
        return v if isinstance(v, type(default)) else default
    except (TypeError, ValueError):
        return default


ACTIVE_JOB_STATES = ("claimed", "running", "running_confirmed", "cancelling")


def _job_view(row, *, redact=False):
    if not row:
        return None
    v = dict(row)
    v.pop("claim_token", None)
    for k, d in (("workspace_snapshot", {}), ("inputs", []), ("outputs", []), ("data_scope", {}), ("limits", {}), ("artifact_digests", {})):
        v[k] = _jload(v.get(k), d)
    v["dispatch_state"] = ("assigned_awaiting_start" if v["state"] == "claimed"
                           else "assigned_and_running" if v["state"] in ACTIVE_JOB_STATES else v["state"])
    v["dispatch_label"] = {
        "claimed": "已分配，等待执行端确认启动",
        "running": "已分配并执行",
        "running_confirmed": "已分配并执行",
        "cancelling": "停止中（待执行端确认）",
        "cancelled_confirmed": "已确认终止",
        "completed": "已完成交付", "stopped": "已人工停止", "interrupted_recoverable": "中断待恢复",
        "isolation_unavailable": "隔离环境不可用", "failed": "执行失败", "timed_out": "执行超时",
        "limit_exceeded": "超出资源限额",
    }.get(v["state"], v["state"])
    ds = v["data_scope"] if isinstance(v["data_scope"], dict) else {}
    v["actual_location"] = ds.get("actual_location") or f"runner:{v.get('runner_id', '')}"
    v["data_location"] = ds.get("data_location") or ""
    v["model_route"] = ds.get("model_route") or ""
    v["task_kind"] = ds.get("task_kind") or "cpu_repro_verify"
    v["cost_cny"] = float(ds.get("cost_cny") or 0.0)
    v["cost_source"] = ds.get("cost_source") or ""
    req_at, conf_at = v.get("cancel_requested_at"), v.get("cancel_confirmed_at")
    v["cancel_latency_sec"] = round(float(conf_at) - float(req_at), 3) if req_at and conf_at else None
    v["resource"] = ds.get("resource") or {}
    if redact:
        v["command"] = "[redacted]"
        v["inputs_count"] = len(v["inputs"])
        v["inputs"] = []
        v["workspace_snapshot"] = {}
        redacted_ds = dict(ds)
        redacted_ds["input_assets_count"] = len(ds.get("input_assets") or [])
        for k in ("input_assets", "logs", "owns"):
            redacted_ds.pop(k, None)
        v["data_scope"] = redacted_ds
        v["redacted"] = True
    return v


@bp.get("/api/runners/jobs")
@member_required()
def runner_jobs_list():
    pid = store.project_id()
    is_admin = g.me.get("role") == "admin"
    rows = store.rows("SELECT * FROM runner_jobs WHERE project_id=? ORDER BY id DESC LIMIT 100", (pid,))
    jobs = [_job_view(r, redact=(not is_admin and r.get("claimed_by") != g.me["id"])) for r in rows]
    return ok(jobs=jobs)


def _err(msg, code=400, **extra):
    return code, dict(ok=False, error=msg, **extra)


@bp.post("/api/runners/jobs/claim")
@member_required()
def runner_job_claim():
    """在获准项目内领取验证/计算任务并登记工作区快照、输入输出、敏感数据范围与资源上限。"""
    status, body = claim_job(g.me, request.get_json(silent=True) or {})
    return jsonify(body), status


def claim_job(member, d, eval_context=None):
    """Claim a Runner job for `member`; returns (http_status, json_body).

    eval_context (3.4.0, Forge live paired replay) = {"batch_id", "run_id", "frozen_files": {path: {rev, sha}}}.
    Such jobs are stored with task_id=0: no task lease and no repo write-back, the workspace is the frozen snapshot.
    """
    rid = str(d.get("runner_id") or "").strip()[:64]
    tid = d.get("task_id")
    cmd = str(d.get("command") or "").strip()[:1000]
    mode = str(d.get("mode") or "isolated").strip().lower()
    if mode not in ("isolated", "host"):
        return _err("mode 仅支持 isolated 或显式 host")
    if eval_context:
        tid = 0
    if not rid or not isinstance(tid, int) or not cmd:
        return _err("请提供 runner_id、task_id 和 command")

    pid = store.project_id()
    now = time.time()
    # 校验敏感输入资产范围（受限资料须获得当前用户与项目授权）
    data_scope = d.get("data_scope") if isinstance(d.get("data_scope"), dict) else {}
    input_assets = [int(x) for x in (data_scope.get("input_assets") or []) if str(x).isdigit()]
    for aid in input_assets:
        asset = humans.get_asset(aid)
        if not asset or not humans._can_access_asset(asset):
            return _err(f"无权访问敏感输入资料 #{aid}", 403, next_step="请联系资料上传者或管理员授权后再领取执行")

    raw_limits = d.get("limits") if isinstance(d.get("limits"), dict) else {}
    try:
        cpus_val = float(raw_limits.get("cpus") or 1.0)
        if not (0.1 <= cpus_val <= 32.0):
            return _err("limits.cpus 必须在 0.1 到 32 之间")
    except (TypeError, ValueError):
        return _err("limits.cpus 格式无效")
    limits = {
        "cpus": f"{cpus_val:g}",
        "memory_mb": max(64, min(8192, int(raw_limits.get("memory_mb") or 512))),
        "timeout_sec": max(1, min(600, int(raw_limits.get("timeout_sec") or 60))),
        "max_output_bytes": max(1024, min(50 * 1024 * 1024, int(raw_limits.get("max_output_bytes") or 5 * 1024 * 1024))),
    }

    with store.tx() as db:
        if eval_context and db.execute(
            "SELECT id FROM runner_jobs WHERE project_id=? "
            "AND JSON_UNQUOTE(JSON_EXTRACT(data_scope,'$.eval_run.batch_id'))=? "
            "AND JSON_UNQUOTE(JSON_EXTRACT(data_scope,'$.eval_run.run_id'))=? LIMIT 1",
            (pid, eval_context["batch_id"], eval_context["run_id"]),
        ).fetchone():
            return _err("该评测分组已被领取", 409, reason_code="evaluation_claimed")
        rtbl = store.shared_table(db, "runner_nodes")
        rrow = db.execute(f"SELECT * FROM {rtbl} WHERE id=?", (rid,)).fetchone()
        if not rrow:
            return _err("托管执行器节点不存在或未注册", 404, next_step="请先在本地注册并启动托管执行器节点")
        rv = _runner_view(dict(rrow), now)
        if rv["paused"]:
            return _err("托管执行器节点当前已暂停接单", 503, reason_code="runner_paused", runner_status=rv["status"],
                        next_step="请等待管理员恢复该节点后再领取执行")
        if rv["disabled"]:
            return _err("托管执行器节点已停用接单", 409, reason_code="runner_disabled", runner_status=rv["status"],
                        next_step="请切换至其他获准节点或本地节点执行")
        if not rv["online"] or rv["status"] != "ready":
            return _err("托管执行器节点当前不可用或已离线", 503, runner_status=rv["status"],
                        next_step="请检查本地托管执行器心跳状态，或显式切换为宿主机模式执行")
        if rv["available_slots"] <= 0:
            return _err("托管执行器并发槽位已满，请稍后重试", 409, next_step="等待当前运行任务完成或释放槽位")
        allowed = rv["allowed_projects"]
        if allowed and pid not in allowed:
            return _err(f"当前项目 ({pid}) 未获准使用托管执行器节点 {rid}", 403,
                        next_step="请由项目管理员在托管执行器注册配置中授权本项目")
        if eval_context:
            t = {"title": str(d.get("title") or "forge-live-eval"), "detail": "", "owns": "[]"}
        else:
            t = db.execute("SELECT * FROM tasks WHERE id=? AND status!='cancelled'", (tid,)).fetchone()
            if not t:
                return _err("任务不存在或已取消", 404)

        # 3.2.0 受管节点边界：本地限定任务保持本地执行，不可离开本机
        local_only = bool(d.get("local_only") or data_scope.get("local_only") or _LOCAL_TRIGGERS.search(f"{t['title']} {t['detail']} {cmd}"))
        if (rv["managed"] or rv["kind"] == "cloud") and local_only:
            return _err(
                "本地限定或含私有/内网敏感数据的任务不可离开本机，必须保持在本地执行",
                403,
                reason_code="local_only_required",
                actual_location="local-required",
                next_step="请选择本地托管执行器节点或本地宿主机执行该任务",
            )
        task_kind = str(d.get("task_kind") or "cpu_repro_verify").strip()[:60]
        if rv["managed"] and rv["approved_task_kinds"] and task_kind not in rv["approved_task_kinds"]:
            return _err(
                f"任务类型 {task_kind} 未获准在受管节点 {rid} 上执行",
                403,
                reason_code="task_kind_not_approved",
                approved_task_kinds=rv["approved_task_kinds"],
            )
        if rv["max_memory_mb"] > 0 and limits["memory_mb"] > rv["max_memory_mb"]:
            return _err(
                f"请求内存 ({limits['memory_mb']} MB) 超过受管节点上限 ({rv['max_memory_mb']} MB)",
                403,
                reason_code="resource_limit_exceeded",
            )
        if rv["max_timeout_sec"] > 0 and limits["timeout_sec"] > rv["max_timeout_sec"]:
            return _err(
                f"请求超时 ({limits['timeout_sec']} s) 超过受管节点上限 ({rv['max_timeout_sec']} s)",
                403,
                reason_code="resource_limit_exceeded",
            )
        try:
            est_cost = max(0.0, float(d.get("estimated_cost_cny") or 0.0))
        except (ValueError, TypeError):
            est_cost = 0.0
        if rv["max_cost_cny"] > 0 and (rv["spent_cost_cny"] + est_cost) > rv["max_cost_cny"]:
            return _err(
                f"超出受管节点成本上限（已用 ¥{rv['spent_cost_cny']} + 预计 ¥{est_cost} > 上限 ¥{rv['max_cost_cny']}）",
                403,
                reason_code="cost_limit_exceeded",
                spent_cost_cny=rv["spent_cost_cny"],
                max_cost_cny=rv["max_cost_cny"],
            )

        # 并发领取守卫：同一项目同一任务同时只允许一个活跃 Runner 作业
        active_job = None if eval_context else db.execute(
            "SELECT id, runner_id FROM runner_jobs WHERE project_id=? AND task_id=? "
            "AND state IN ('claimed','running','running_confirmed','cancelling')",
            (pid, tid),
        ).fetchone()
        if active_job:
            return _err(f"任务 #{tid} 已被托管执行器 {active_job['runner_id']} 领取执行中（作业 #{active_job['id']}）", 409,
                        active_job_id=active_job["id"])

        import task_lifecycle
        claim_token = "rclaim_" + secrets.token_hex(16)
        if not eval_context:
            try:
                task_lifecycle.claim_task_in_tx(
                    db, tid, member,
                    node=f"runner:{rid}", run=claim_token, source="runner",
                    allow_takeover=False, require_live_heartbeat=False, now=now,
                )
            except task_lifecycle.LifecycleError as e:
                return _err(e.message, e.status, **(dict(reason_code=e.reason_code) if e.reason_code else {}), **e.extra)

        owns = _jload(t["owns"], [])
        if eval_context:
            snapshot = {str(k): {"rev": int(v["rev"]), "sha": str(v["sha"])} for k, v in (eval_context.get("frozen_files") or {}).items()}
        else:
            ws_files = db.execute("SELECT path, rev, sha FROM files WHERE deleted=0 ORDER BY path").fetchall()
            snapshot = {f["path"]: {"rev": f["rev"], "sha": f["sha"]} for f in ws_files if not owns or repo.owns_ok(f["path"], owns)}
        if (rv.get("managed") or rv.get("kind") == "cloud") and mode != "isolated":
            return _err("受管或云端执行节点仅允许 isolated 隔离模式", 403)
        req_image = str(d.get("image") or "").strip()
        default_image = str(rv.get("image") or "python:3.12-slim").strip()
        if req_image:
            import re as _re
            if not _re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/:@-]{0,119}", req_image):
                return _err("容器镜像名称格式无效", 400)
            if (rv.get("managed") or rv.get("kind") == "cloud") and req_image != default_image and member.get("role") != "admin":
                return _err("仅团队管理员可在受管节点上指定自定义容器镜像", 403)
        image = (req_image or default_image)[:120]
        outputs = [str(x)[:200] for x in (d.get("outputs") or [])][:40]
        inputs = [str(x)[:200] for x in (d.get("inputs") or [])][:40]
        model_route = str(d.get("model_route") or rv["model_route"] or "platform-relay").strip()[:80]
        actual_location = f"{rv['kind']}:{rid}@{rv['data_location']}"
        job_data_scope = {
            "input_assets": input_assets,
            "owns": owns,
            "actual_location": actual_location,
            "data_location": rv["data_location"],
            "network_policy": rv["network_policy"],
            "model_route": model_route,
            "task_kind": task_kind,
            "local_only": local_only,
            "estimated_cost_cny": est_cost,
            "cost_cny": 0.0,
        }
        if eval_context:
            job_data_scope["eval_run"] = {
                "batch_id": str(eval_context.get("batch_id") or ""), "run_id": eval_context.get("run_id"),
                "arm": eval_context.get("arm"), "strategy": eval_context.get("strategy", ""),
            }
        jid = db.execute(
            "INSERT INTO runner_jobs(runner_id,project_id,task_id,claim_token,mode,image,state,command,"
            "workspace_snapshot,inputs,outputs,data_scope,limits,output_dir,claimed_by,started_at,updated_at,created_at) "
            "VALUES(?,?,?,?,?,?,'claimed',?,?,?,?,?,?,?,?,?,?,?)",
            (rid, pid, tid, claim_token, mode, image, cmd, json.dumps(snapshot, ensure_ascii=False),
             json.dumps(inputs, ensure_ascii=False), json.dumps(outputs, ensure_ascii=False),
             json.dumps(job_data_scope, ensure_ascii=False),
             json.dumps(limits, ensure_ascii=False), f".runner-out/job-{tid}", member["id"], now, now, now),
        ).lastrowid
        db.execute(f"UPDATE {rtbl} SET active_slots=active_slots+1 WHERE id=?", (rid,))
        job = _job_view(dict(db.execute("SELECT * FROM runner_jobs WHERE id=?", (jid,)).fetchone()))
    store.event(member["id"], "runner_claim", f"作业 #{jid} 在 {actual_location}（模型路由 {model_route}）开始执行任务 #{tid}", tid or None)
    humans.audit("runner.job.claim", f"task:{tid}", {
        "job_id": jid, "runner_id": rid, "mode": mode, "image": image,
        "actual_location": actual_location, "model_route": model_route, "task_kind": task_kind,
    })
    return 200, dict(ok=True, job=job, claim_token=claim_token)


@bp.post("/api/runners/jobs/<int:jid>/confirm-start")
@member_required()
def runner_job_confirm_start(jid):
    """执行端确认已启动作业：claimed -> running_confirmed。受管/云端节点必须改用节点凭证。"""
    d = request.get_json(silent=True) or {}
    pid = store.project_id()
    if (blocked := _member_path_blocked(pid, jid)):
        return jsonify(blocked[1]), blocked[0]
    status, body = confirm_start_core(pid, jid, str(d.get("claim_token") or "").strip())
    return jsonify(body), status


def confirm_start_core(pid, jid, claim_token, *, node_id=None):
    now = time.time()
    with store.project_scope(pid), store.tx() as db:
        row = db.execute("SELECT * FROM runner_jobs WHERE id=? AND project_id=?", (jid, pid)).fetchone()
        if not row:
            return _err("托管执行器作业不存在", 404)
        if node_id and row["runner_id"] != node_id:
            return _err("该作业不属于当前节点", 403, reason_code="job_not_on_node")
        if not claim_token or row["claim_token"] != claim_token:
            return _err("租约令牌无效或已过期", 409, reason_code="stale_lease")
        if row["task_id"]:
            lease = db.execute("SELECT run FROM task_leases WHERE task_id=?", (row["task_id"],)).fetchone()
            if not lease or lease["run"] != claim_token:
                return _err("任务租约已失效，禁止确认启动", 409, reason_code="stale_lease")
        if row["state"] == "running_confirmed":
            return 200, dict(ok=True, job=_job_view(dict(row)))
        if row["state"] not in ("claimed", "running"):
            return _err(f"作业当前状态为 {row['state']}，不可确认启动", 409, reason_code="stale_lease")
        db.execute(
            "UPDATE runner_jobs SET state='running_confirmed', started_at=?, updated_at=? WHERE id=?",
            (now, now, jid),
        )
        job = _job_view(dict(db.execute("SELECT * FROM runner_jobs WHERE id=?", (jid,)).fetchone()))
    return 200, dict(ok=True, job=job)


def _member_path_blocked(pid, jid):
    """受管节点（已签发凭证）的执行端动作只能走节点凭证，成员 Token 一律拒绝。"""
    import runner_nodes
    with store.project_scope(pid):
        row = store.row("SELECT runner_id, claimed_by FROM runner_jobs WHERE id=? AND project_id=?", (jid, pid))
    if row and runner_nodes.credential_required(row["runner_id"]):
        return 403, dict(ok=False, error="该节点已启用独立节点凭证，执行端动作必须使用 rn_ 节点密钥",
                         reason_code="node_credential_required", runner_id=row["runner_id"])
    if row and row.get("claimed_by") != g.me["id"]:
        return 403, dict(ok=False, error="只有领取该作业的成员能以执行端身份确认启动、回传或确认终止",
                         reason_code="not_job_claimer")
    return None


def _finite(v, lo=0.0, hi=1e12):
    import math
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(x):
        return None
    return min(hi, max(lo, x))


NODE_STATES = ("completed", "failed", "stopped", "cancelled_confirmed", "timed_out", "limit_exceeded", "isolation_unavailable")


@bp.post("/api/runners/jobs/<int:jid>/complete")
@member_required()
def runner_job_complete(jid):
    """回传隔离输出：幂等去重、租约校验、原文件权限与版本快照核验后写回，并记录退出码与成果校验值。"""
    pid = store.project_id()
    if (blocked := _member_path_blocked(pid, jid)):
        return jsonify(blocked[1]), blocked[0]
    status, body = complete_core(pid, jid, request.get_json(silent=True) or {}, g.me)
    return jsonify(body), status


def _metered_cost(meta, limits, wall_ms):
    """按管理员配置的单价计算算力费用（按预留 CPU/内存 × 墙钟时间计费）。未配置单价返回 None。"""
    r_cpu = _finite(meta.get("rate_cpu_cny_per_cpu_hour")) or 0.0
    r_mem = _finite(meta.get("rate_mem_cny_per_gb_hour")) or 0.0
    if r_cpu <= 0 and r_mem <= 0:
        return None
    hours = (wall_ms or 0.0) / 3_600_000.0
    cpus = _finite(limits.get("cpus"), 0.0, 128.0) or 1.0
    mem_gb = (_finite(limits.get("memory_mb"), 0.0, 1e6) or 0.0) / 1024.0
    return round(hours * (cpus * r_cpu + mem_gb * r_mem), 6)


def complete_core(pid, jid, d, member, *, node_id=None, allow_writeback=True):
    delivery_id = str(d.get("delivery_id") or "").strip()[:120]
    claim_token = str(d.get("claim_token") or "").strip()
    state = str(d.get("state") or "completed").strip().lower()
    allowed_states = set(NODE_STATES) | ({"interrupted_recoverable"} if node_id else set())
    if state not in allowed_states:
        return _err("state 无效")
    exit_code = d.get("exit_code")
    now = time.time()
    metrics_in = d.get("metrics") if isinstance(d.get("metrics"), dict) else {}

    with store.project_scope(pid), store.tx() as db:
        row = db.execute("SELECT * FROM runner_jobs WHERE id=? AND project_id=?", (jid, pid)).fetchone()
        if not row:
            return _err("托管执行器作业不存在", 404)
        if node_id and row["runner_id"] != node_id:
            return _err("该作业不属于当前节点", 403, reason_code="job_not_on_node")
        # 重复回传幂等处理
        if delivery_id and row["delivery_id"] == delivery_id and row["state"] not in ACTIVE_JOB_STATES:
            return 200, dict(ok=True, duplicate=True, job=_job_view(dict(row)))
        if not claim_token or row["claim_token"] != claim_token:
            return _err("租约令牌无效或已过期，拒绝旧执行端写回", 409, reason_code="stale_lease")
        if row["state"] in ("cancelling", "cancelled_confirmed", "stopped", "interrupted_recoverable"):
            return _err(f"作业当前处于 {row['state']} 状态，旧租约禁止写回", 409, reason_code="stale_lease")
        if row["state"] not in ("claimed", "running", "running_confirmed"):
            return _err(f"作业当前状态为 {row['state']}，不可重复提交", 409)
        if state == "completed" and row["state"] != "running_confirmed":
            return _err("执行端尚未确认启动，不能回传完成结果；请先确认启动", 409, reason_code="start_not_confirmed")
        if row["task_id"]:
            lease = db.execute("SELECT run FROM task_leases WHERE task_id=?", (row["task_id"],)).fetchone()
            if not lease or lease["run"] != row["claim_token"]:
                return _err("任务租约已被收回或转移，旧执行端禁止写回", 409, reason_code="stale_lease")

        ds = _jload(row["data_scope"], {})
        t = db.execute("SELECT * FROM tasks WHERE id=?", (row["task_id"],)).fetchone() if row["task_id"] else None
        owns = _jload(t["owns"], []) if t else []
        ws_snap = _jload(row["workspace_snapshot"], {})
        declared_outputs = _jload(row["outputs"], [])
        files_in = d.get("files") or []
        reported_digests = d.get("artifact_digests") if isinstance(d.get("artifact_digests"), dict) else {}
        reported_digests = {str(k)[:300]: str(v)[:80] for k, v in list(reported_digests.items())[:200]}
        written = []
        notes = []

        if files_in and ds.get("local_only"):
            return _err("本地限定任务的成果文件不可离开本机，仅允许回传校验值", 403,
                        reason_code="local_only_upload_forbidden", next_step="请只回传 artifact_digests，不要附带文件内容")
        if files_in and not row["task_id"]:
            return _err("评测作业不写回仓库，请只回传 artifact_digests", 403, reason_code="eval_job_no_writeback")
        if files_in and state == "completed" and not allow_writeback:
            state = "failed"
            notes.append("所属项目已暂停/结束或认领成员已离队：成果文件未写回，请恢复后重新领取")
            files_in = []

        if state == "completed" and files_in:
            # 先完整校验权限、版本与 SHA-256，全部通过再原子写回
            prepared = []
            for item in files_in:
                rel = repo.clean_path(str(item.get("path") or ""))
                if not rel:
                    return _err("包含非法输出文件路径", 400)
                if owns and not repo.owns_ok(rel, owns):
                    return _err(f"输出路径 {rel} 超出任务目录权限 {owns}", 403, next_step="请将输出限定在任务 owns 目录内")
                if declared_outputs and rel not in declared_outputs:
                    return _err(f"输出路径 {rel} 不在登记的输出清单内", 403)
                try:
                    raw = base64.b64decode(item.get("content_b64") or "", validate=True)
                except (binascii.Error, ValueError, TypeError):
                    return _err(f"输出文件 {rel} 的 content_b64 不是合法的 Base64", 400)
                sha = hashlib.sha256(raw).hexdigest()
                exp_sha = str(item.get("sha256") or reported_digests.get(rel) or "").strip()
                if exp_sha and exp_sha != sha:
                    return _err(f"输出文件 {rel} 校验值不匹配", 422)
                try:
                    snap_rev = int((ws_snap.get(rel) or {}).get("rev") or 0)
                except (TypeError, ValueError):
                    return _err(f"文件 {rel} 的快照版本号无效", 422)
                cur = db.execute("SELECT rev FROM files WHERE path=? AND deleted=0", (rel,)).fetchone()
                cur_rev = int(cur["rev"]) if cur else 0
                if cur_rev != snap_rev:
                    return _err(f"文件 {rel} 在执行期间已变更（快照 r{snap_rev} vs 当前 r{cur_rev}），拒绝覆盖写回", 409,
                                conflict={"path": rel, "snapshot_rev": snap_rev, "current_rev": cur_rev},
                                next_step="请拉取最新版本核对后重新运行")
                prepared.append((rel, raw, sha, cur_rev + 1))

            for rel, raw, sha, next_rev in prepared:
                inline = object_blobs.write_repo(raw, sha)
                exists = db.execute("SELECT 1 FROM files WHERE path=?", (rel,)).fetchone()
                if exists:
                    db.execute("UPDATE files SET rev=?, sha=?, size=?, content=?, author=?, task_id=?, updated_at=?, deleted=0 WHERE path=?",
                               (next_rev, sha, len(raw), inline, member["id"], row["task_id"], now, rel))
                else:
                    db.execute("INSERT INTO files(path,rev,sha,size,content,author,task_id,updated_at,deleted) VALUES(?,?,?,?,?,?,?,?,0)",
                               (rel, next_rev, sha, len(raw), inline, member["id"], row["task_id"], now))
                db.execute("INSERT INTO file_history(path,rev,sha,author,task_id,ts,deleted,content) VALUES(?,?,?,?,?,?,0,?)",
                           (rel, next_rev, sha, member["id"], row["task_id"], now, inline))
                reported_digests[rel] = sha
                written.append({"path": rel, "rev": next_rev, "sha256": sha})

        rtbl = store.shared_table(db, "runner_nodes")
        rnode = db.execute(f"SELECT meta FROM {rtbl} WHERE id=?", (row["runner_id"],)).fetchone()
        rmeta = _jload(rnode["meta"], {}) if rnode else {}
        limits = _jload(row["limits"], {})

        # 墙钟时间以服务端时间线为上限，防止执行端虚报；执行端数值只作为不超过上限的计量依据
        began = row["started_at"] or row["created_at"] or now
        server_wall_ms = max(0.0, (now - began) * 1000.0)
        wall_reported = _finite(metrics_in.get("wall_ms"))
        wall_ms = server_wall_ms if wall_reported is None else min(wall_reported, server_wall_ms + 2000.0)
        cpu_seconds = _finite(metrics_in.get("cpu_seconds"))
        peak_mem = _finite(metrics_in.get("peak_memory_mb"))

        metered = _metered_cost(rmeta, limits, wall_ms)
        reported_cost = _finite(d.get("cost_cny"))
        if metered is not None:
            job_cost, cost_source = metered, "metered"
        elif reported_cost is not None:
            job_cost, cost_source = reported_cost, "reported"
        else:
            job_cost, cost_source = (_finite(ds.get("estimated_cost_cny")) or 0.0), "estimate"
        ds["cost_cny"] = round(job_cost, 4)
        ds["cost_source"] = cost_source
        ds["resource"] = {
            "wall_ms": round(wall_ms, 1), "wall_ms_reported": wall_reported, "wall_ms_server": round(server_wall_ms, 1),
            "wall_clamped": bool(wall_reported is not None and wall_reported > server_wall_ms + 2000.0),
            "cpu_seconds": cpu_seconds, "peak_memory_mb": peak_mem,
            "cpu_method": str(metrics_in.get("cpu_method") or "")[:40],
            "reserved_cpus": limits.get("cpus"), "reserved_memory_mb": limits.get("memory_mb"),
        }
        ds["runtime"] = str(d.get("runtime") or "")[:30]
        ds["applied_network"] = str(d.get("applied_network") or "")[:60]
        if d.get("model_cost_cny") is not None:
            ds["model_cost_reported_cny"] = round(_finite(d.get("model_cost_cny")) or 0.0, 6)
        if not ds.get("local_only"):
            logs = {k: str(d.get(k) or "")[:2000] for k in ("stdout_tail", "stderr_tail") if d.get(k)}
            if logs:
                ds["logs"] = logs

        err_text = str(d.get("error") or "")[:400]
        if notes:
            err_text = (err_text + "；" if err_text else "") + "；".join(notes)
        db.execute(
            "UPDATE runner_jobs SET state=?, exit_code=?, artifact_digests=?, data_scope=?, error=?, next_step=?, delivery_id=?, "
            "finished_at=?, updated_at=?, cpu_seconds=?, peak_memory_mb=?, wall_ms=? WHERE id=?",
            (state, exit_code if isinstance(exit_code, int) else None, json.dumps(reported_digests, ensure_ascii=False),
             json.dumps(ds, ensure_ascii=False), err_text[:400], str(d.get("next_step") or "")[:300],
             delivery_id or f"del-{jid}-{int(now)}", now, now, cpu_seconds, peak_mem, round(wall_ms, 1), jid),
        )
        if rnode and job_cost > 0:
            rmeta["spent_cost_cny"] = round(float(rmeta.get("spent_cost_cny") or 0.0) + job_cost, 4)
            db.execute(f"UPDATE {rtbl} SET meta=? WHERE id=?", (json.dumps(rmeta, ensure_ascii=False)[:4000], row["runner_id"]))
        db.execute(f"UPDATE {rtbl} SET active_slots=CASE WHEN active_slots>0 THEN active_slots-1 ELSE 0 END WHERE id=?", (row["runner_id"],))
        if row["task_id"]:
            db.execute("DELETE FROM task_leases WHERE task_id=? AND run=?", (row["task_id"], row["claim_token"]))
        job = _job_view(dict(db.execute("SELECT * FROM runner_jobs WHERE id=?", (jid,)).fetchone()))
        task_for_event = row["task_id"] or None
    with store.project_scope(pid):
        store.event(member["id"], "runner_complete", f"作业 #{jid} 在 {job['actual_location']} 结束 ({state}, cost=¥{job['cost_cny']})", task_for_event)
        humans.audit("runner.job.complete", f"task:{row['task_id']}", {
            "job_id": jid, "state": state, "exit_code": exit_code, "written": len(written),
            "actual_location": job["actual_location"], "cost_cny": job["cost_cny"], "cost_source": cost_source,
            "via": "node_credential" if node_id else "member_token",
        }, member["id"])
    return 200, dict(ok=True, duplicate=False, written=written, job=job)


@bp.post("/api/runners/jobs/<int:jid>/stop")
@member_required()
def runner_job_stop(jid):
    """请求停止正在执行的托管执行器作业：先置为 cancelling 并保留槽位，待执行端确认终止或超时回收后再释放。"""
    import runner_nodes
    now = time.time()
    pid = store.project_id()
    with store.tx() as db:
        row = db.execute("SELECT * FROM runner_jobs WHERE id=? AND project_id=?", (jid, pid)).fetchone()
        if not row:
            return fail("托管执行器作业不存在", 404)
        if g.me.get("role") != "admin" and row["claimed_by"] != g.me["id"]:
            return fail("只有领取该作业的成员或管理员可以停止作业", 403, reason_code="runner_stop_forbidden")
        if row["state"] == "cancelling":
            return ok(cancelling=True, stopped=False, already_cancelling=True, job=_job_view(dict(row)))
        if row["state"] not in ("claimed", "running", "running_confirmed"):
            return ok(already_stopped=True, stopped=True, job=_job_view(dict(row)))
        db.execute(
            "UPDATE runner_jobs SET state='cancelling', cancel_requested_at=?, error='已请求停止，等待执行端确认终止', "
            "next_step='等待执行端确认终止释放槽位，或由管理员在超时后触发恢复', updated_at=? WHERE id=?",
            (now, now, jid),
        )
        runner_nodes.enqueue_cancel_directive(db, row["runner_id"], pid, jid)
        job = _job_view(dict(db.execute("SELECT * FROM runner_jobs WHERE id=?", (jid,)).fetchone()))
    humans.audit("runner.job.stop_requested", f"task:{row['task_id']}", {"job_id": jid, "state": "cancelling"})
    return ok(cancelling=True, stopped=False, job=job)


@bp.post("/api/runners/jobs/<int:jid>/confirm-cancel")
@member_required()
def runner_job_confirm_cancel(jid):
    """执行端确认已终止作业：cancelling -> cancelled_confirmed，释放槽位与任务租约。"""
    pid = store.project_id()
    if (blocked := _member_path_blocked(pid, jid)):
        return jsonify(blocked[1]), blocked[0]
    status, body = confirm_cancel_core(pid, jid, request.get_json(silent=True) or {})
    return jsonify(body), status


def confirm_cancel_core(pid, jid, d, *, node_id=None):
    claim_token = str(d.get("claim_token") or "").strip()
    now = time.time()
    metrics_in = d.get("metrics") if isinstance(d.get("metrics"), dict) else {}
    with store.project_scope(pid), store.tx() as db:
        row = db.execute("SELECT * FROM runner_jobs WHERE id=? AND project_id=?", (jid, pid)).fetchone()
        if not row:
            return _err("托管执行器作业不存在", 404)
        if node_id and row["runner_id"] != node_id:
            return _err("该作业不属于当前节点", 403, reason_code="job_not_on_node")
        if row["state"] == "cancelled_confirmed":
            return 200, dict(ok=True, stopped=True, already_stopped=True, job=_job_view(dict(row)))
        if row["state"] != "cancelling":
            return _err(f"作业当前状态为 {row['state']}，无法确认终止", 409)
        if not claim_token or row["claim_token"] != claim_token:
            return _err("租约令牌无效或已过期", 409, reason_code="stale_lease")
        ex = d.get("exit_code") if isinstance(d.get("exit_code"), int) else -15
        began = row["started_at"] or row["created_at"] or now
        wall = _finite(metrics_in.get("wall_ms"))
        wall = min(wall, (now - began) * 1000.0 + 2000.0) if wall is not None else None
        db.execute(
            "UPDATE runner_jobs SET state='cancelled_confirmed', exit_code=?, error='执行端已确认终止作业', "
            "next_step='可重新领取或切换宿主机模式执行', finished_at=?, updated_at=?, cancel_confirmed_at=?, "
            "cpu_seconds=?, peak_memory_mb=?, wall_ms=? WHERE id=?",
            (ex, now, now, now, _finite(metrics_in.get("cpu_seconds")), _finite(metrics_in.get("peak_memory_mb")), wall, jid),
        )
        rtbl = store.shared_table(db, "runner_nodes")
        db.execute(f"UPDATE {rtbl} SET active_slots=CASE WHEN active_slots>0 THEN active_slots-1 ELSE 0 END WHERE id=?", (row["runner_id"],))
        dtbl = store.shared_table(db, "runner_directives")
        db.execute(f"UPDATE {dtbl} SET acked_at=? WHERE runner_id=? AND job_id=? AND project_id=? AND acked_at IS NULL",
                   (now, row["runner_id"], jid, pid))
        if row["task_id"]:
            db.execute("DELETE FROM task_leases WHERE task_id=? AND run=?", (row["task_id"], row["claim_token"]))
        job = _job_view(dict(db.execute("SELECT * FROM runner_jobs WHERE id=?", (jid,)).fetchone()))
    with store.project_scope(pid):
        humans.audit("runner.job.cancel_confirmed", f"task:{row['task_id']}", {
            "job_id": jid, "cancel_latency_sec": job.get("cancel_latency_sec"),
            "via": "node_credential" if node_id else "member_token"})
    return 200, dict(ok=True, stopped=True, cancelled_confirmed=True, job=job)


@bp.post("/api/runners/jobs/recover")
@member_required()
def runner_jobs_recover():
    """重启恢复：扫描离线托管执行器或超时的遗留运行/停止中作业，释放槽位与租约并标为可恢复或已终止状态。"""
    now = time.time()
    pid = store.project_id()
    recovered = []
    with store.tx() as db:
        rtbl = store.shared_table(db, "runner_nodes")
        dtbl = store.shared_table(db, "runner_directives")
        rows = db.execute(
            "SELECT * FROM runner_jobs WHERE project_id=? AND state IN ('claimed','running','running_confirmed','cancelling')",
            (pid,),
        ).fetchall()
        if g.me.get("role") != "admin":   # 普通成员只能回收自己领取的作业
            mine = [r for r in rows if r["claimed_by"] == g.me["id"]]
            if rows and not mine:
                return fail("只有团队管理员或作业领取人可以回收该作业", 403)
            rows = mine
        for row in rows:
            rnode = db.execute(f"SELECT * FROM {rtbl} WHERE id=?", (row["runner_id"],)).fetchone()
            online = bool(rnode and _runner_view(dict(rnode), now)["online"])
            lim = _jload(row["limits"], {})
            timeout_sec = float(lim.get("timeout_sec") or 60)
            expired = (now - float(row["started_at"] or row["created_at"])) > (timeout_sec + 30)
            if not online or expired:
                next_state = "cancelled_confirmed" if row["state"] == "cancelling" else "interrupted_recoverable"
                reason = "托管执行器离线或重启中断，已释放槽位供重新领取" if not online else "托管执行器作业超期未回传，已释放槽位供重新领取"
                began = float(row["started_at"] or row["created_at"] or now)
                wall = max(0.0, (now - began) * 1000.0)   # 按墙钟时长补记费用
                meta = _jload(rnode["meta"], {}) if rnode and "meta" in rnode.keys() else {}
                cost = _metered_cost(meta, lim, wall)
                ds = _jload(row["data_scope"], {})
                if cost is not None:
                    ds.update(cost_cny=cost, cost_source="recovered_wall_clock")
                    if rnode:
                        meta["spent_cost_cny"] = round(float(meta.get("spent_cost_cny") or 0) + cost, 6)
                        db.execute(f"UPDATE {rtbl} SET meta=? WHERE id=?", (json.dumps(meta, ensure_ascii=False), row["runner_id"]))
                db.execute(
                    "UPDATE runner_jobs SET state=?, error=?, next_step='请确认托管执行器在线后重新领取执行', finished_at=?, updated_at=?, "
                    "wall_ms=?, data_scope=? WHERE id=?",
                    (next_state, reason, now, now, wall, json.dumps(ds, ensure_ascii=False), row["id"]),
                )
                db.execute(f"UPDATE {rtbl} SET active_slots=CASE WHEN active_slots>0 THEN active_slots-1 ELSE 0 END WHERE id=?", (row["runner_id"],))
                db.execute(f"UPDATE {dtbl} SET acked_at=? WHERE runner_id=? AND job_id=? AND project_id=? AND acked_at IS NULL",
                           (now, row["runner_id"], row["id"], pid))
                if row["task_id"]:
                    db.execute("DELETE FROM task_leases WHERE task_id=? AND run=?", (row["task_id"], row["claim_token"]))
                recovered.append(row["id"])
    return ok(recovered=recovered, count=len(recovered))


@bp.post("/api/runners/<rid>/control")
@member_required(admin=True)
def runner_managed_control(rid):
    """3.2.0 受管节点治理：暂停/恢复/停用接单/启用与更新策略（授权项目、数据位置、模型路由、成本与资源上限、运维责任人）。"""
    d = request.get_json(silent=True) or {}
    action = str(d.get("action") or "").strip().lower()
    if action not in ("pause", "resume", "disable", "enable", "update_policy"):
        return fail("action 仅支持 pause / resume / disable / enable / update_policy", 400)
    now = time.time()
    with store.tx() as db:
        rtbl = store.shared_table(db, "runner_nodes")
        row = db.execute(f"SELECT * FROM {rtbl} WHERE id=?", (rid,)).fetchone()
        if not row:
            return fail("托管执行器节点不存在", 404)
        meta = _jload(row["meta"], {})
        status = row["status"]
        last_seen = row["last_seen"]
        if action == "pause":
            status = "paused"
            meta["accepting_jobs"] = False
        elif action == "resume":
            status = "ready"
            meta["accepting_jobs"] = True
            last_seen = now
        elif action == "disable":
            status = "disabled"
            meta["accepting_jobs"] = False
        elif action == "enable":
            status = "ready"
            meta["accepting_jobs"] = True
            last_seen = now
        elif action == "update_policy":
            for key in ("data_location", "network_policy", "model_route", "ops_owner", "image"):
                if key in d and d[key] is not None:
                    meta[key] = str(d[key]).strip()[:120]
            if "managed" in d:
                meta["managed"] = bool(d["managed"])
            if "allowed_projects" in d and isinstance(d["allowed_projects"], list):
                meta["allowed_projects"] = [str(x).strip()[:64] for x in d["allowed_projects"] if str(x).strip()][:50]
            if "approved_task_kinds" in d and isinstance(d["approved_task_kinds"], list):
                meta["approved_task_kinds"] = [str(x).strip()[:60] for x in d["approved_task_kinds"] if str(x).strip()][:20]
            for num_k in ("max_cost_cny", "rate_cpu_cny_per_cpu_hour", "rate_mem_cny_per_gb_hour"):
                if num_k in d and d[num_k] is not None:
                    try:
                        meta[num_k] = max(0.0, float(d[num_k]))
                    except (ValueError, TypeError):
                        return fail(f"{num_k} 格式无效", 400)
            for int_k in ("max_memory_mb", "max_timeout_sec"):
                if int_k in d and d[int_k] is not None:
                    try:
                        meta[int_k] = max(0, int(d[int_k]))
                    except (ValueError, TypeError):
                        return fail(f"{int_k} 格式无效", 400)
        db.execute(
            f"UPDATE {rtbl} SET status=?, last_seen=?, meta=? WHERE id=?",
            (status, last_seen, json.dumps(meta, ensure_ascii=False)[:4000], rid),
        )
        updated = _runner_view(dict(db.execute(f"SELECT * FROM {rtbl} WHERE id=?", (rid,)).fetchone()), now)
    store.event(g.me["id"], "runner_control", f"管理员对节点 {rid} 执行 {action}（状态: {updated['status']}）")
    humans.audit("runner.control", f"runner:{rid}", {"action": action, "status": updated["status"]})
    return ok(runner=updated)


def _model_bill_by_task(pid):
    """按任务归集 Hub 账本里的模型费用（只认 /projects/<pid>/tasks/<tid>/ 路径与已计价条目，按 request_id 去重）。"""
    by_task, seen = {}, set()
    for u in store.rows("SELECT cost,path,request_id,billing_status FROM usage"):
        rid = str(u.get("request_id") or "").strip()
        if rid:
            if rid in seen:
                continue
            seen.add(rid)
        if u["billing_status"] in ("estimated", "pending", "unpriced") or u.get("cost") is None:
            continue
        m = re.match(rf"/projects/{re.escape(pid)}/tasks/(\d+)/", str(u.get("path") or ""))
        if m:
            by_task[int(m.group(1))] = by_task.get(int(m.group(1)), 0.0) + float(u["cost"])
    return {k: round(v, 6) for k, v in by_task.items()}


def _reconciliation(pid, jobs, tolerance_cny=0.01):
    """算力账单（Runner 计量）与模型账单（Relay 经 Hub 记入 usage 的条目）逐作业对账。

    只比对 Hub 内部可验证的两侧：Runner 回传的 model_cost_reported 与 usage 账本；
    供应商/中转站外部对账单无法在 Hub 内核实，留给目标宿主机验收。
    """
    model_by_task = _model_bill_by_task(pid)
    items, compute_total, model_total, mismatches, unmetered = [], 0.0, 0.0, 0, 0
    for j in jobs:
        if j["state"] in ACTIVE_JOB_STATES or not j.get("task_id"):
            continue
        compute = float(j["cost_cny"] or 0.0)
        source = j.get("cost_source") or "estimate"
        ledger = model_by_task.get(j["task_id"])
        reported = (j.get("data_scope") or {}).get("model_cost_reported_cny")
        delta = None if (ledger is None or reported is None) else round(float(reported) - ledger, 6)
        status = "no_model_usage"
        if ledger is not None and reported is None:
            status = "ledger_only"
        elif ledger is not None and delta is not None:
            status = "matched" if abs(delta) <= tolerance_cny else "mismatch"
        mismatches += 1 if status == "mismatch" else 0
        unmetered += 1 if source != "metered" else 0
        compute_total += compute
        model_total += ledger or 0.0
        items.append({"job_id": j["id"], "task_id": j["task_id"], "runner_id": j["runner_id"], "state": j["state"],
                      "compute_cost_cny": round(compute, 6), "compute_cost_source": source,
                      "model_cost_ledger_cny": ledger, "model_cost_reported_cny": reported, "delta_cny": delta,
                      "status": status})
    return {
        "tolerance_cny": tolerance_cny,
        "jobs_compared": len(items),
        "compute_total_cny": round(compute_total, 6),
        "model_ledger_total_cny": round(model_total, 6),
        "combined_total_cny": round(compute_total + model_total, 6),
        "mismatch_count": mismatches,
        "unmetered_compute_jobs": unmetered,
        "items": items[:50],
        "external_statement": {
            "verified": False,
            "status": "待目标宿主机验收",
            "note": "供应商/中转站的外部账单无法在 Hub 内核实；需在目标环境导出外部对账单与 usage 账本逐笔比对。",
        },
    }


@bp.get("/api/runners/managed/status")
@member_required()
def runner_managed_status():
    """受管执行健康状态：节点 24h 心跳可用率、取消响应时延、算力/模型账单对账、2.8.0 试点证据摘要与操作记录。"""
    import runner_nodes
    now = time.time()
    pid = store.project_id()
    with store.project_scope("default"):
        rows = store.rows("SELECT * FROM runner_nodes ORDER BY kind, id")
    nodes = [_runner_view(r, now) for r in rows]
    for n in nodes:
        n["node_key"] = runner_nodes.key_status(n["id"])
        n["availability_24h"] = runner_nodes.heartbeat_stats(n["id"], now)
    managed_nodes = [n for n in nodes if n["managed"] or n["kind"] == "cloud"]
    active_jobs = store.rows("SELECT * FROM runner_jobs WHERE project_id=? AND state IN ('claimed','running','running_confirmed','cancelling') ORDER BY id DESC", (pid,))
    recent_jobs = [_job_view(r) for r in store.rows("SELECT * FROM runner_jobs WHERE project_id=? ORDER BY id DESC LIMIT 20", (pid,))]
    window_jobs = [_job_view(r) for r in store.rows(
        "SELECT * FROM runner_jobs WHERE project_id=? AND created_at>? ORDER BY id DESC LIMIT 500", (pid, now - 24 * 3600))]
    op_logs = store.rows(
        "SELECT id, ts, member_id, task_id, kind, msg FROM events "
        "WHERE kind IN ('runner_claim','runner_complete','runner_control') ORDER BY id DESC LIMIT 30"
    )
    # 取消响应时延：已确认终止的作业 cancel_confirmed_at - cancel_requested_at（取最近 24 小时）
    lat = sorted(j["cancel_latency_sec"] for j in window_jobs if j.get("cancel_latency_sec") is not None)
    pending_cancel = [{"job_id": j["id"], "runner_id": j["runner_id"],
                       "waiting_sec": round(now - float(j["cancel_requested_at"]), 1)}
                      for j in (_job_view(r) for r in active_jobs) if j["state"] == "cancelling" and j.get("cancel_requested_at")]
    def _pct(p):
        return round(lat[min(len(lat) - 1, int(len(lat) * p))], 3) if lat else None
    cancel_latency = {
        "window_hours": 24, "confirmed_count": len(lat), "pending_count": len(pending_cancel),
        "p50_sec": _pct(0.5), "p95_sec": _pct(0.95), "max_sec": lat[-1] if lat else None,
        "pending": pending_cancel[:10],
    }
    exec_stats = {
        "window_hours": 24,
        "jobs": len(window_jobs),
        "completed": sum(1 for j in window_jobs if j["state"] == "completed"),
        "failed_or_limited": sum(1 for j in window_jobs if j["state"] in ("failed", "timed_out", "limit_exceeded", "isolation_unavailable")),
        "cancelled": sum(1 for j in window_jobs if j["state"] in ("cancelled_confirmed", "stopped")),
        "interrupted": sum(1 for j in window_jobs if j["state"] == "interrupted_recoverable"),
        "cpu_seconds": round(sum(float((j.get("resource") or {}).get("cpu_seconds") or 0) for j in window_jobs), 3),
    }
    # 2.8.0 试点证据摘要
    pilot_rows = store.rows("SELECT source, arm, qualified, first_pass FROM pilot_records")
    pilot_evidence = {
        "total_records": len(pilot_rows),
        "real_pilot_records": sum(1 for r in pilot_rows if r["source"] == "real_pilot"),
        "synthetic_demo_records": sum(1 for r in pilot_rows if r["source"] != "real_pilot"),
        "qualified_deliveries": sum(1 for r in pilot_rows if r["qualified"]),
    }
    online_managed = sum(1 for n in managed_nodes if n["online"] and n["accepting_jobs"])
    keyed = [n for n in managed_nodes if n["node_key"].get("issued")]
    health = {
        "status": "ok" if online_managed > 0 else ("degraded" if managed_nodes else "unconfigured"),
        "managed_nodes_total": len(managed_nodes),
        "managed_nodes_accepting": online_managed,
        "managed_nodes_with_node_key": sum(1 for n in keyed if n["node_key"].get("active")),
        "active_jobs": len(active_jobs),
        "min_availability_24h": min((n["availability_24h"]["availability"] for n in managed_nodes
                                     if n["availability_24h"]["availability"] is not None), default=None),
        "host_24h_online_verified": False,
        "host_24h_online_note": "待目标宿主机验收：需在目标宿主机连续运行 24 小时后读取此可用率；本字段只统计 Hub 实收心跳。",
    }
    return ok(
        deployment_track="managed_runner",
        health=health,
        pilot_evidence=pilot_evidence,
        nodes=nodes,
        cancel_latency=cancel_latency,
        execution_24h=exec_stats,
        reconciliation=_reconciliation(pid, window_jobs),
        recent_executions=[{
            "job_id": j["id"],
            "task_id": j["task_id"],
            "runner_id": j["runner_id"],
            "actual_location": j["actual_location"],
            "data_location": j["data_location"],
            "model_route": j["model_route"],
            "task_kind": j["task_kind"],
            "cost_cny": j["cost_cny"],
            "cost_source": j.get("cost_source") or "",
            "exit_code": j.get("exit_code"),
            "cancel_latency_sec": j.get("cancel_latency_sec"),
            "state": j["state"],
            "dispatch_label": j["dispatch_label"],
        } for j in recent_jobs],
        operation_logs=op_logs,
    )


def _repro_inputs(pid, links):
    asset_ids = set()
    for section in store.rows('SELECT materials FROM paper_sections WHERE paper_id=?', (pid,)):
        asset_ids.update(papers._json(section['materials'], []))
    for link in links:
        asset_ids.update(papers._json(link['input_assets'], []))
        for step in papers._json(link['block_steps'], []):
            asset_ids.update(step.get('input_assets') or [])
        if link['kind'] == 'asset':
            asset_ids.add(link['ref_id'])
        if link['kind'] == 'human':
            approved = store.row(
                "SELECT assets FROM human_submissions WHERE task_id=? AND state='approved' ORDER BY id DESC LIMIT 1",
                (link['ref_id'],),
            )
            if approved:
                asset_ids.update(papers._json(approved['assets'], []))
    assets = []
    denied = []
    for aid in sorted(aid for aid in asset_ids if type(aid) is int and aid > 0):
        asset = humans.get_asset(aid)
        if not asset or asset['state'] not in ('shared', 'approved', 'superseded'):
            continue
        if not humans._can_access_asset(asset):
            denied.append({'id': aid, 'name': asset['name']})
            continue
        name = humans._safe_name(asset['name'])
        if name in ('.', '..'):
            name = 'file'
        assets.append(dict(id=aid, name=asset['name'], sha256=asset['sha'], size=asset['size'],
                           mime=asset['mime'], path=f'data/{aid}/{name}'))
    return assets, denied


def _repro_zip(files, manifest, manifest_bytes, dockerfile, ro_crate_bytes=None):
    import paper_repro
    package = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)
    try:
        with zipfile.ZipFile(package, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('Dockerfile', dockerfile)
            archive.writestr('repro-manifest.json', manifest_bytes)
            if ro_crate_bytes:
                archive.writestr('ro-crate-metadata.json', ro_crate_bytes)
            archive.writestr('verify_repro.py', paper_repro.VERIFY_REPRO_PY.encode('utf-8'))
            archive.writestr(
                'REPRODUCE.md',
                '# 论文复现材料（TeamAgent 2.7.0）\n\n'
                '脚本及其他工作产出保存在原论文目录。关联资料在 data/ 下，'
                '其 ZIP 路径和 SHA-256 列在 repro-manifest.json。\n\n'
                '## 干净环境一键复跑校验\n\n'
                '```bash\npython verify_repro.py\n```\n\n'
                '或使用 Docker：\n\n'
                '```bash\ndocker build -t teamagent-repro .\ndocker run --rm teamagent-repro\n```\n',
            )
            for offset in range(0, len(files), 16):
                for file in repo.delivery_files(files[offset:offset+16]):
                    data = file['content'] or b''
                    if hashlib.sha256(data).hexdigest() != file['sha']:
                        raise LookupError('论文产出文件校验失败')
                    archive.writestr(file['path'], data)
            for asset in manifest['data_assets']:
                digest = hashlib.sha256()
                with object_blobs.open_asset(_blob(asset['sha256']), asset['sha256'], asset['size']) as source, archive.open(asset['path'], 'w') as dest:
                    while chunk := source.read(1024 * 1024):
                        digest.update(chunk)
                        dest.write(chunk)
                if digest.hexdigest() != asset['sha256']:
                    raise LookupError('关联资料校验失败')
        size = package.tell()
        package.seek(0)
        response = send_file(package, mimetype='application/zip', as_attachment=True,
                             download_name=f"paper-{manifest['paper_id']}-repro.zip")
        response.content_length = size
        response.headers['Cache-Control'] = 'no-store'
        return response
    except BaseException:
        package.close()
        raise


@bp.get("/api/papers/<int:pid>/repro-bundle")
@member_required()
def paper_repro_bundle(pid, *, metadata_only=False):
    import paper_repro
    paper = papers._paper(pid)
    if not paper:
        return fail("论文不存在", 404)
    import features   # 第 05 段：复现包依赖云端运行节点，research 与 runners 都要开启
    if not features.feature_enabled(store.team_id(), "runners"):
        return fail("需要先开启云端运行节点", 404, reason_code=features.REASON, feature="runners")
    prefix = f'paper/p{pid}/'
    files = [
        file for file in store.rows(
            "SELECT f.path, f.rev, f.sha, f.size FROM files f LEFT JOIN tasks t ON t.id=f.task_id "
            "WHERE f.deleted=0 AND f.path LIKE ? AND (COALESCE(t.review_required,0)=0 OR t.status='done') ORDER BY f.path",
            (prefix + '%',),
        )
        if file['path'].startswith(prefix) and repo.clean_path(file['path']) == file['path']
    ]
    links = paper_work.links(pid)
    assets, denied = _repro_inputs(pid, links)
    if denied:
        return fail(
            '当前论文关联了受限资料，您无权导出包含这些资料的复现包：' + '、'.join(d['name'] for d in denied[:5]),
            403,
            restricted_assets=denied,
            next_step='请联系资料上传者或管理员为您授权受限资料后再下载复现包',
        )
    repro_meta = paper_repro.collect_repro_metadata(pid)
    dep_locks = repro_meta.get('dependency_locks') or []
    dependencies = repro_meta.get('dependencies') or []
    snap_row = store.row('SELECT id,version,digest FROM paper_snapshots WHERE paper_id=? ORDER BY version DESC LIMIT 1', (pid,))
    secs = store.rows('SELECT id, rev, status FROM paper_sections WHERE paper_id=? ORDER BY ord, id', (pid,))
    try:
        docker_lines = ['FROM python:3.12-slim', 'WORKDIR /workspace', 'COPY . /workspace']
        for lk in dep_locks:
            if lk.get('dependencies'):
                docker_lines.append(f"RUN pip install --no-cache-dir -r {lk['path']}")
        docker_lines.append('CMD ["python", "verify_repro.py"]')
        dockerfile = '\n'.join(docker_lines) + '\n'
        manifest = {
            'schema': 'teamagent.repro/1',
            'schema_version': '2.7.0',
            'paper_id': pid,
            'paper_title': paper['title'],
            'generated_at': time.time(),
            'python_version': '3.12',
            'env_id': repro_meta.get('env_id') or '',
            'snapshot_version': snap_row['version'] if snap_row else 0,
            'snapshot_digest': snap_row['digest'] if snap_row else '',
            'section_revs': {str(s['id']): s['rev'] for s in secs},
            'dependencies': dependencies,
            'dependency_locks': dep_locks,
            'experiment': repro_meta.get('experiment') or {},
            'results_summary': {k: (repro_meta.get('results') or {}).get(k) for k in ('n', 'slope', 'intercept', 'mae') if k in (repro_meta.get('results') or {})},
            'code_files': [{'path': f['path'], 'rev': f['rev'], 'sha256': f['sha'], 'size': f['size']} for f in files],
            'data_assets': assets,
            'provenance_links': [
                {k: link[k] for k in ('id', 'kind', 'ref_id', 'category')} for link in links
            ],
        }
        manifest_bytes = json.dumps(manifest, sort_keys=True, ensure_ascii=False).encode('utf-8')
        digest = hashlib.sha256(manifest_bytes).hexdigest()
        include_rocrate = metadata_only or request.args.get('rocrate', '1') != '0'
        ro_crate = paper_repro.build_ro_crate_metadata(pid, manifest) if include_rocrate else None
        if metadata_only:
            return ok(ro_crate=ro_crate) if ro_crate else fail('当前论文缺少可导出的工作流入口，或冻结材料需要重新核对', 409)
        ro_crate_bytes = json.dumps(ro_crate, ensure_ascii=False, indent=2).encode('utf-8') if ro_crate else None
        if request.args.get('download') == '1':
            response = _repro_zip(files, manifest, manifest_bytes, dockerfile, ro_crate_bytes=ro_crate_bytes)
            response.headers['X-TeamAgent-Manifest-SHA256'] = digest
            return response
    except (LookupError, OSError):
        return fail('有论文材料无法读取或已更新，请核对后重新导出', 409)
    return ok(dockerfile=dockerfile, manifest=manifest, manifest_sha256=digest, ro_crate=ro_crate)
