"""Direction 2: Standard A2A (Agent-to-Agent) Agent Card and JSON-RPC 2.0 task delegation bus."""
import json
import time

from flask import Blueprint, g, jsonify, request

import store
from auth import member_required
from shared.cpclient import current_site_url

bp = Blueprint("a2a", __name__)

_STATE_MAP = {
    "todo": "submitted",
    "doing": "working",
    "blocked": "input-required",
    "done": "completed",
    "cancelled": "canceled",
}


def _base_url():
    return current_site_url(request.host_url).rstrip("/")


def build_agent_card():
    base = _base_url()
    return {
        "name": "TeamAgent Control Plane",
        "description": "Multi-agent human-AI collaboration control plane supporting DAG task orchestration, contract negotiation, code review, research verification, and Forge experience memory.",
        "url": f"{base}/a2a",
        "version": "2.7.0",
        "protocolVersion": "0.2",
        "capabilities": {
            "streaming": True,
            "pushNotifications": False,
            "stateTransitionHistory": True,
        },
        "authentication": {"schemes": ["Bearer"]},
        "defaultInputModes": ["text/plain", "application/json"],
        "defaultOutputModes": ["text/plain", "application/json"],
        "skills": [
            {"id": "task-orchestration", "name": "Task Orchestration", "description": "Create, claim, and track DAG/CPM tasks across heterogeneous agents."},
            {"id": "contract-negotiation", "name": "Contract Negotiation", "description": "Propose and confirm interface contracts so downstream tasks can start early."},
            {"id": "issue-handoff", "name": "Cross-Agent Issue Handoff", "description": "Ask questions or hand off blockers to another team member's agent."},
            {"id": "research-verification", "name": "Research Provenance & Citation Check", "description": "Verify citations, check provenance hashes, and manage paper sections."},
            {"id": "forge-memory", "name": "Forge Experience & Skill Market", "description": "Query evaluated team strategies and export SKILL.md packages."},
        ],
    }


@bp.get("/.well-known/agent.json")
def agent_card():
    resp = jsonify(build_agent_card())
    resp.headers["Cache-Control"] = "public, max-age=300"
    return resp


def _rpc_ok(req_id, result):
    return jsonify({"jsonrpc": "2.0", "id": req_id, "result": result})


def _rpc_err(req_id, code, message, http_status=200):
    return jsonify({"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}), http_status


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
        },
    }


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

    if method == "agent/card":
        return _rpc_ok(req_id, build_agent_card())

    if method == "tasks/send":
        msg = params.get("message") or {}
        parts = msg.get("parts") if isinstance(msg.get("parts"), list) else []
        texts = [str(p.get("text") or "") for p in parts if isinstance(p, dict) and p.get("text")]
        content = "\n".join(texts).strip()
        meta = params.get("metadata") if isinstance(params.get("metadata"), dict) else {}
        title = str(meta.get("title") or (content.splitlines()[0] if content else "")).strip()[:120]
        if not title:
            return _rpc_err(req_id, -32602, "Missing task title or message text")
        owns = meta.get("owns") if isinstance(meta.get("owns"), list) else []
        accept = str(meta.get("accept") or "")[:1000]
        priority = max(1, min(10, int(meta.get("priority") or 5)))
        now = time.time()
        tid = store.run(
            "INSERT INTO tasks(title, detail, assignee, status, priority, est_min, deps, owns, accept, created_at) "
            "VALUES(?, ?, ?, 'todo', ?, 30, '[]', ?, ?, ?)",
            (title, content[:4000], meta.get("assignee") or g.me["id"], priority, json.dumps(owns, ensure_ascii=False), accept, now),
        )
        store.event(g.me["id"], "a2a", f"A2A 外部智能体委派任务 #{tid}: {title}", tid)
        row = store.row("SELECT * FROM tasks WHERE id=?", (tid,))
        return _rpc_ok(req_id, _a2a_task_view(row))

    if method == "tasks/get":
        tid = params.get("id")
        if not str(tid or "").isdigit():
            return _rpc_err(req_id, -32602, "Invalid task id")
        row = store.row("SELECT * FROM tasks WHERE id=?", (int(tid),))
        if not row:
            return _rpc_err(req_id, -32001, "Task not found")
        return _rpc_ok(req_id, _a2a_task_view(row))

    if method == "tasks/cancel":
        tid = params.get("id")
        if not str(tid or "").isdigit():
            return _rpc_err(req_id, -32602, "Invalid task id")
        row = store.row("SELECT * FROM tasks WHERE id=?", (int(tid),))
        if not row:
            return _rpc_err(req_id, -32001, "Task not found")
        if row["status"] == "done":
            return _rpc_err(req_id, -32002, "Completed task cannot be canceled")
        store.run("UPDATE tasks SET status='blocked', last_note=? WHERE id=?", ("A2A 协议请求取消", int(tid)))
        store.event(g.me["id"], "a2a", f"A2A 协议取消任务 #{tid}", int(tid))
        row = store.row("SELECT * FROM tasks WHERE id=?", (int(tid),))
        return _rpc_ok(req_id, _a2a_task_view(row))

    return _rpc_err(req_id, -32601, f"Method not found: {method}")
