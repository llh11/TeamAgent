"""Direction 2: Standard A2A (Agent-to-Agent) Agent Card and JSON-RPC 2.0 task delegation bus."""
import json
import secrets
import time
from datetime import datetime, timezone

from flask import Blueprint, g, jsonify, request

import store
from auth import member_required
from shared.cpclient import current_site_url

bp = Blueprint("a2a", __name__)
SUPPORTED_A2A_PROTOCOLS = ("0.2", "1.0")

_STATE_MAP = {
    "todo": "submitted",
    "doing": "working",
    "blocked": "input-required",
    "review": "input-required",
    "done": "completed",
    "cancelled": "canceled",
}
_STANDARD_METHODS = {"SendMessage": "message/send", "GetTask": "tasks/get", "CancelTask": "tasks/cancel"}
_HANDOFF_EXTENSION = "https://www.teamagents.top/extensions/a2a/task-handoff/v1"
_LIFECYCLE_EVENTS = {
    "a2a_claim": "claimed",
    "mcp_claim": "claimed",
    "a2a_handoff": "executor_confirmed",
    "mcp_submit": "executor_confirmed",
    "human_approved": "human_approved",
}


def _base_url():
    return current_site_url(request.host_url).rstrip("/")


def build_agent_card(protocol_version=None):
    base = _base_url()
    ver = protocol_version if protocol_version in SUPPORTED_A2A_PROTOCOLS else "0.2"
    card = {
        "name": "TeamAgent Control Plane",
        "description": "Multi-agent human-AI collaboration control plane supporting DAG task delegation, structured cross-executor handoff with human review preservation, and verifiable artifact backlinks.",
        "url": f"{base}/a2a",
        "version": "4.0.0" if ver == "1.0" else "3.3.0",
        "protocolVersion": ver,
        "defaultProtocolVersion": "1.0",
        "supportedProtocolVersions": list(SUPPORTED_A2A_PROTOCOLS),
        "interfaces": [
            {"protocolBinding": "JSONRPC", "protocolVersion": "1.0", "url": f"{base}/a2a"},
            {"protocolBinding": "JSONRPC", "protocolVersion": "0.2", "url": f"{base}/a2a"},
        ],
        "capabilities": {
            "streaming": False,
            "pushNotifications": False,
            "stateTransitionHistory": True,
        },
        "methods": ["agent/card", "tasks/send", "message/send", "tasks/claim", "tasks/get", "tasks/cancel", "tasks/handoff"],
        "eventStages": ["claimed", "executor_confirmed", "human_approved"],
        "governance": {
            "humanReviewPreserved": True,
            "idempotencySupported": True,
            "eligibilityEnforced": True,
        },
        "authentication": {"schemes": ["Bearer"]},
        "defaultInputModes": ["text/plain", "application/json"],
        "defaultOutputModes": ["text/plain", "application/json"],
        "skills": [
            {"id": "task-orchestration", "name": "Task Orchestration", "description": "Create, claim, query, and cancel tasks with Bearer authentication and atomic idempotency keys."},
            {"id": "structured-handoff", "name": "Structured Cross-Executor Handoff", "description": "Hand off task deliverables with backlinks and structured receipts while preserving in-hub human review and eligibility rules."},
            {"id": "contract-negotiation", "name": "Contract Negotiation", "description": "Coordinate upstream/downstream task contracts through TeamAgent governance."},
            {"id": "research-verification", "name": "Research Provenance & Verification", "description": "Track verifiable artifact backlinks and review states."},
        ],
    }
    if ver == "0.2":
        return card
    return {
        **{k: card[k] for k in ("name", "description", "version", "defaultInputModes", "defaultOutputModes")},
        "supportedInterfaces": card["interfaces"],
        "capabilities": {
            "extensions": [{
                "uri": _HANDOFF_EXTENSION,
                "description": "Claim and hand off a task using SendMessage with message.metadata.teamagent.",
                "required": False,
                "params": {"actions": ["claim", "handoff"], "eventStages": list(dict.fromkeys(_LIFECYCLE_EVENTS.values()))},
            }],
        },
        "securitySchemes": {"memberBearer": {"httpAuthSecurityScheme": {"scheme": "bearer"}}},
        "securityRequirements": [{"schemes": {"memberBearer": {"list": []}}}],
        "skills": [dict(skill, tags=[skill["id"]]) for skill in card["skills"][:2]],
    }


@bp.get("/.well-known/agent.json")
@bp.get("/.well-known/agent-card.json")
def agent_card():
    req_ver = (request.headers.get("A2A-Version") or request.args.get("A2A-Version")
               or request.args.get("version") or request.headers.get("X-A2A-Protocol-Version") or "").strip()
    default = "1.0" if request.path.endswith("agent-card.json") else "0.2"
    resp = jsonify(build_agent_card(req_ver or default))
    resp.vary.add("A2A-Version")
    resp.vary.add("X-A2A-Protocol-Version")
    resp.headers["Cache-Control"] = "public, max-age=300"
    return resp


def _rpc_ok(req_id, result):
    return jsonify({"jsonrpc": "2.0", "id": req_id, "result": result})


def _rpc_err(req_id, code, message, http_status=200, data=None):
    err = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return jsonify({"jsonrpc": "2.0", "id": req_id, "error": err}), http_status


def _a2a_idem_lookup(scope, key, actor_id):
    if not key:
        return None
    row = store.row(
        "SELECT response_json FROM protocol_idempotency WHERE scope=? AND idempotency_key=? AND actor_id=?",
        (scope, key, actor_id),
    )
    if not row:
        return None
    try:
        cached = json.loads(row["response_json"])
        if isinstance(cached, dict):
            cached["duplicate"] = True
        return cached
    except Exception:
        return None


def _a2a_idem_save(scope, key, actor_id, payload):
    if not key:
        return
    store.run(
        "INSERT OR IGNORE INTO protocol_idempotency(scope,idempotency_key,actor_id,project_id,response_json,created_at) "
        "VALUES(?,?,?,?,?,?)",
        (scope, key, actor_id, store.project_id(), json.dumps(payload, ensure_ascii=False), time.time()),
    )


def _a2a_task_view(row):
    return {
        "id": str(row["id"]),
        "status": {
            "state": _STATE_MAP.get(row["status"], "working"),
            "timestamp": row["finished_at"] or row["started_at"] or row["created_at"],
            "message": row["last_note"] or "",
        },
        "metadata": {
            "title": row["title"],
            "assignee": row["assignee"],
            "progress": row["progress"] or 0,
            "priority": row["priority"],
            "review_required": bool(row.get("review_required")),
        },
    }


def _wire_task(view):
    status = view["status"]
    return {
        "id": view["id"],
        "contextId": f"{store.project_id()}:{view['id']}",
        "status": {
            "state": "TASK_STATE_" + status["state"].replace("-", "_").upper(),
            "timestamp": datetime.fromtimestamp(status["timestamp"], timezone.utc).isoformat().replace("+00:00", "Z"),
        },
        "metadata": {**view["metadata"], "lifecycleEvents": view.get("lifecycle_events", [])},
    }


def _continuation(req_id, params):
    msg = params.get("message")
    if not isinstance(msg, dict) or not isinstance(msg.get("messageId"), str) or not msg["messageId"].strip():
        return None, None, _rpc_err(req_id, -32602, "A2A 1.0 requires messageId")
    if msg.get("role") != "ROLE_USER" or not isinstance(msg.get("parts"), list) or not msg["parts"]:
        return None, None, _rpc_err(req_id, -32602, "A2A 1.0 requires ROLE_USER and message parts")
    if not msg.get("taskId") and not msg.get("contextId"):
        return "message/send", params, None
    tid = msg.get("taskId")
    if not isinstance(tid, str) or not tid.isascii() or not tid.isdecimal():
        return None, None, _rpc_err(req_id, -32602, "Invalid taskId")
    if msg.get("contextId") and msg["contextId"] != f"{store.project_id()}:{tid}":
        return None, None, _rpc_err(req_id, -32001, "Task not found in this context")
    meta = msg.get("metadata")
    handoff = meta.get("teamagent") if isinstance(meta, dict) else None
    if not isinstance(handoff, dict) or handoff.get("action") not in ("claim", "handoff"):
        return None, None, _rpc_err(req_id, -32004, "Select a TeamAgent claim or handoff action")
    action = handoff["action"]
    if action == "handoff" and not handoff.get("leaseRun"):
        return None, None, _rpc_err(req_id, -32602, "Handoff requires the run from the claim receipt")
    return f"tasks/{action}", {
        "task_id": tid, "executor": handoff.get("executor"), "lease_run": handoff.get("leaseRun"),
        "idempotency_key": msg["messageId"], "backlink_url": handoff.get("backlinkUrl"),
        "artifact_refs": handoff.get("artifactRefs"),
        "summary": "\n".join(part["text"] for part in msg["parts"]
                             if isinstance(part, dict) and isinstance(part.get("text"), str)),
    }, None


@bp.post("/a2a")
@member_required()
def a2a_rpc():
    """A2A JSON-RPC 2.0 endpoint for heterogeneous agent delegation."""
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or body.get("jsonrpc") != "2.0":
        return _rpc_err(None, -32600, "Invalid JSON-RPC 2.0 request", 400)
    req_id = body.get("id")
    method = str(body.get("method") or "").strip()
    params = body.get("params") if isinstance(body.get("params"), dict) else {}
    standard_version = request.headers.get("A2A-Version") or request.args.get("A2A-Version")
    version = (standard_version or request.headers.get("X-A2A-Protocol-Version")
               or str(params.get("protocolVersion") or "0.2")).strip()
    if version not in SUPPORTED_A2A_PROTOCOLS:
        return _rpc_err(
            req_id,
            -32009 if standard_version else -32600,
            f"Unsupported A2A protocol version: {version}",
            400,
            data={"code": "unsupported_protocol_version", "received": version, "supported_versions": list(SUPPORTED_A2A_PROTOCOLS)},
        )
    standard = version == "1.0" and method in _STANDARD_METHODS
    if standard:
        method = _STANDARD_METHODS[method]
        if method == "message/send":
            method, params, error = _continuation(req_id, params)
            if error:
                return error

    if method == "agent/card":
        return _rpc_ok(req_id, build_agent_card(version))

    if method in ("tasks/send", "message/send"):
        import projects
        import repo
        import task_lifecycle
        import task_review

        msg = params.get("message") or {}
        if not isinstance(msg, dict):
            return _rpc_err(req_id, -32602, "Invalid message")
        message_id = msg.get("messageId")
        parts = msg.get("parts") if isinstance(msg.get("parts"), list) else []
        texts = [str(p.get("text") or "") for p in parts if isinstance(p, dict) and p.get("text")]
        content = "\n".join(texts).strip()
        meta = params.get("metadata") if isinstance(params.get("metadata"), dict) else {}
        idem_key = str(params.get("idempotency_key") or meta.get("idempotency_key") or (message_id if standard else "") or "").strip()
        title = str(meta.get("title") or (content.splitlines()[0] if content else "")).strip()[:120]
        if not title:
            return _rpc_err(req_id, -32602, "Missing task title or message text")
        owns_raw = meta.get("owns") if isinstance(meta.get("owns"), list) else []
        if not projects.execution_allowed(g.me["id"]):
            return _rpc_err(req_id, -32003, "Project is not active")
        owns = []
        for p in owns_raw:
            cp = repo.clean_path(str(p or "").strip())
            if cp:
                owns.append(cp)
        accept = str(meta.get("accept") or "")[:1000]
        try:
            priority = max(1, min(10, int(meta.get("priority") or 5)))
            assignee = int(meta.get("assignee") or g.me["id"])
            accept_items = task_review.normalize_accept_items(meta.get("accept_items") or [])
        except (ValueError, TypeError):
            return _rpc_err(req_id, -32602, "Invalid priority or assignee")
        if assignee != g.me["id"] and g.me["role"] != "admin":
            return _rpc_err(req_id, -32003, "Only admins can assign tasks to other members")
        if not store.row("SELECT id FROM members WHERE id=? AND role IN ('admin','member')", (assignee,)):
            return _rpc_err(req_id, -32602, "Assignee not found")

        req_payload = {
            "title": title, "content": content[:4000], "assignee": assignee,
            "priority": priority, "owns": owns, "accept": accept,
        }
        if accept_items:
            req_payload["accept_items"] = accept_items

        def _do_send(db):
            now = time.time()
            confirm_state = "pending" if store.conf().get("require_owner_confirm") else "auto"
            tid = db.execute(
                "INSERT INTO tasks(title, detail, assignee, status, priority, est_min, deps, owns, accept, accept_items, created_at, confirm_state) "
                "VALUES(?, ?, ?, 'todo', ?, 30, '[]', ?, ?, ?, ?, ?)",
                (title, content[:4000], assignee, priority, json.dumps(owns, ensure_ascii=False), accept,
                 json.dumps(accept_items, ensure_ascii=False), now, confirm_state),
            ).lastrowid
            db.execute(
                "INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)",
                (now, g.me["id"], tid, "a2a", f"A2A 外部智能体委派任务 #{tid}: {title}"),
            )
            row = db.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
            view = _a2a_task_view(dict(row))
            if idem_key:
                view["idempotency_key"] = idem_key
                view["duplicate"] = False
            return view

        try:
            view, _dup = task_lifecycle.run_idempotent_tx(
                "a2a:tasks/send", idem_key, g.me["id"], req_payload, _do_send,
            )
        except task_lifecycle.LifecycleError as e:
            http_code = 409 if e.reason_code == "idempotency_payload_mismatch" else 200
            return _rpc_err(req_id, -32009, e.message, http_status=http_code, data={"code": e.reason_code, **e.extra})
        return _rpc_ok(req_id, {"task": _wire_task(view)} if standard else view)

    if method == "tasks/claim":
        import task_lifecycle

        tid_raw = params.get("task_id") or params.get("id")
        if not str(tid_raw or "").isdigit():
            return _rpc_err(req_id, -32602, "Invalid task_id")
        tid = int(tid_raw)
        executor_label = str(params.get("executor") or "external-a2a-executor").strip()[:64]
        idem_key = str(params.get("idempotency_key") or "").strip()
        req_payload = {"task_id": tid, "executor": executor_label}

        def _do_claim(db):
            now = time.time()
            res = task_lifecycle.claim_task_in_tx(
                db, tid, g.me,
                node=executor_label, run=secrets.token_hex(24) if standard else idem_key or f"a2a-{int(now)}",
                source="a2a", review=version == "1.0", allow_takeover=False, require_live_heartbeat=False, now=now,
            )
            view = _a2a_task_view(res["task"])
            view["lease"] = res["lease"]
            view["lifecycle_event"] = {
                "stage": "claimed",
                "task_id": str(tid),
                "executor": executor_label,
                "timestamp": now,
            }
            if idem_key:
                view["idempotency_key"] = idem_key
                view["duplicate"] = False
            return view

        try:
            view, _dup = task_lifecycle.run_idempotent_tx(
                "a2a:tasks/claim", idem_key, g.me["id"], req_payload, _do_claim,
            )
        except task_lifecycle.LifecycleError as e:
            http_code = 409 if e.reason_code == "idempotency_payload_mismatch" else 200
            rpc_code = -32001 if e.status == 404 else (-32003 if e.status == 403 else -32002)
            return _rpc_err(req_id, rpc_code, e.message, http_status=http_code, data={"code": e.reason_code, **e.extra})
        if standard:
            task = _wire_task(view)
            task["metadata"]["claim"] = {"run": view["lease"]["run"], "executor": executor_label}
            return _rpc_ok(req_id, {"task": task})
        return _rpc_ok(req_id, view)

    if method == "tasks/handoff":
        import task_lifecycle

        tid_raw = params.get("task_id") or params.get("id")
        if not str(tid_raw or "").isdigit():
            return _rpc_err(req_id, -32602, "Invalid task_id")
        tid = int(tid_raw)
        summary = str(params.get("summary") or "").strip()[:4000]
        if not summary:
            return _rpc_err(req_id, -32602, "Missing handoff summary")
        idem_key = str(params.get("idempotency_key") or "").strip()
        executor_label = str(params.get("executor") or "external-a2a-executor").strip()[:64]
        backlink_url = str(params.get("backlink_url") or "").strip()[:500]
        lease_run = params.get("lease_run")
        refs_raw = params.get("artifact_refs") if isinstance(params.get("artifact_refs"), list) else []
        artifact_refs = [str(r).strip()[:300] for r in refs_raw if str(r or "").strip()][:20]
        req_payload = {
            "task_id": tid, "summary": summary, "executor": executor_label,
            "backlink_url": backlink_url, "artifact_refs": artifact_refs,
        }
        if lease_run:
            req_payload["lease_run"] = lease_run

        def _do_handoff(db):
            now = time.time()
            task = db.execute("SELECT status,assignee FROM tasks WHERE id=? FOR UPDATE", (tid,)).fetchone()
            lease = db.execute("SELECT member_id,node,run FROM task_leases WHERE task_id=?", (tid,)).fetchone()
            if not task:
                raise task_lifecycle.LifecycleError("任务不存在", 404, reason_code="task_not_found")
            if task["assignee"] != g.me["id"] and g.me["role"] != "admin":
                raise task_lifecycle.LifecycleError("只有任务负责人或管理员可以提交成果", 403, reason_code="forbidden")
            if ((version == "1.0" or lease) and
                    (task["status"] != "doing" or not lease or lease["member_id"] != g.me["id"]
                     or lease["node"] != executor_label or (lease_run and lease["run"] != lease_run))):
                raise task_lifecycle.LifecycleError("执行器必须持有该任务的当前领取记录", 409, reason_code="stale_lease")
            note = f"[A2A交接:{executor_label}] {summary[:360]}" + (f" ({backlink_url})" if backlink_url else "")
            ev_msg = (
                f"A2A 跨执行器交接任务 #{tid} (executor={executor_label}): {summary[:160]}"
                + (f" | backlink={backlink_url}" if backlink_url else "")
            )
            delivered_task = task_lifecycle.deliver_for_review_in_tx(
                db, tid, g.me, note=note, source="a2a", event_kind="a2a_handoff", event_msg=ev_msg, now=now,
                event_payload={"executor": executor_label, "summary": summary, "backlink_url": backlink_url,
                               "artifact_refs": artifact_refs, "human_approved": False},
            )
            receipt = {
                "receipt_id": f"a2a-ho-{tid}-{int(now * 1000)}",
                "task_id": str(tid),
                "status": "review",
                "a2a_state": _STATE_MAP["review"],
                "review_required": True,
                "human_review_preserved": True,
                "initiator": {"id": g.me["id"], "name": g.me["name"], "role": g.me["role"]},
                "executor": executor_label,
                "project_id": store.project_id(),
                "summary": summary,
                "backlink_url": backlink_url,
                "artifact_refs": artifact_refs,
                "idempotency_key": idem_key or None,
                "duplicate": False,
                "lifecycle_event": {
                    "stage": "executor_confirmed",
                    "task_id": str(tid),
                    "executor": executor_label,
                    "human_approved": False,
                    "timestamp": now,
                },
                "timestamp": now,
            }
            if standard:
                receipt["task_view"] = _a2a_task_view(delivered_task)
            return receipt

        try:
            receipt, _dup = task_lifecycle.run_idempotent_tx(
                "a2a:tasks/handoff", idem_key, g.me["id"], req_payload, _do_handoff,
            )
        except task_lifecycle.LifecycleError as e:
            http_code = 409 if e.reason_code == "idempotency_payload_mismatch" else 200
            rpc_code = -32001 if e.status == 404 else (-32003 if e.status == 403 else -32002)
            return _rpc_err(req_id, rpc_code, e.message, http_status=http_code, data={"code": e.reason_code, **e.extra})
        if standard:
            task = _wire_task(receipt["task_view"])
            task["metadata"]["handoff"] = receipt["lifecycle_event"]
            return _rpc_ok(req_id, {"task": task})
        return _rpc_ok(req_id, receipt)

    if method == "tasks/get":
        tid = params.get("id")
        if not str(tid or "").isdigit():
            return _rpc_err(req_id, -32602, "Invalid task id")
        row = store.row("SELECT * FROM tasks WHERE id=?", (int(tid),))
        if not row:
            return _rpc_err(req_id, -32001, "Task not found")
        view = _a2a_task_view(row)
        events = store.rows(
            "SELECT id,ts,member_id,kind,msg,payload FROM events WHERE task_id=? "
            "AND kind IN ('a2a_claim','mcp_claim','a2a_handoff','mcp_submit','human_approved') ORDER BY id", (int(tid),),
        )
        view["lifecycle_events"] = [
            {**event, "stage": _LIFECYCLE_EVENTS[event["kind"]], "payload": json.loads(event["payload"] or "{}")}
            for event in events
        ]
        view["lifecycle_stage"] = view["lifecycle_events"][-1]["stage"] if events else row["status"]
        return _rpc_ok(req_id, _wire_task(view) if standard else view)

    if method == "tasks/cancel":
        import task_lifecycle

        tid = params.get("id")
        if not str(tid or "").isdigit():
            return _rpc_err(req_id, -32602, "Invalid task id")
        try:
            with store.tx() as db:
                row = task_lifecycle.cancel_task_in_tx(db, int(tid), g.me, note="A2A 协议请求取消", source="a2a")
        except task_lifecycle.LifecycleError as e:
            rpc_code = -32001 if e.status == 404 else (-32003 if e.status == 403 else -32002)
            return _rpc_err(req_id, rpc_code, e.message, data={"code": e.reason_code, **e.extra})
        view = _a2a_task_view(row)
        return _rpc_ok(req_id, _wire_task(view) if standard else view)

    return _rpc_err(req_id, -32601, f"Method not found: {method}")
