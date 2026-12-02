"""Direction 3: Cloud-Edge Hybrid Runner Pool & Research Reproducible Container Manifest."""
import hashlib
import json
import re
import time

from flask import Blueprint, g, request

import humans
import papers
import store
from auth import fail, member_required, ok

bp = Blueprint("runners", __name__)

RUNNER_TTL = 90
_LOCAL_TRIGGERS = re.compile(r"\b(gpu|cuda|nvidia|local[-_ ]?only|intranet|private[-_ ]?data)\b|私有数据|内网|本地显卡|本地算力", re.I)


def _runner_view(r, now):
    caps = json.loads(r["capabilities"] or "[]") if isinstance(r["capabilities"], str) else (r["capabilities"] or [])
    online = (now - (r["last_seen"] or 0)) < RUNNER_TTL and r["status"] != "offline"
    return {
        "id": r["id"],
        "kind": r["kind"],
        "label": r["label"],
        "capabilities": caps,
        "status": r["status"] if online else "offline",
        "online": online,
        "max_slots": r["max_slots"],
        "active_slots": r["active_slots"],
        "available_slots": max(0, (r["max_slots"] or 1) - (r["active_slots"] or 0)) if online else 0,
        "last_seen": r["last_seen"],
    }


@bp.get("/api/runners")
@member_required()
def runners_list():
    now = time.time()
    rows = store.rows("SELECT * FROM runner_nodes ORDER BY kind, id")
    items = [_runner_view(r, now) for r in rows]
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
        return fail("请提供 Runner ID")
    if kind not in ("cloud", "local"):
        return fail("Runner 类型仅支持 cloud 或 local")
    label = str(d.get("label") or rid).strip()[:120]
    caps = [str(x).strip().lower()[:40] for x in (d.get("capabilities") or []) if str(x).strip()][:20]
    max_slots = max(1, min(32, int(d.get("max_slots") or 2)))
    now = time.time()
    store.run(
        "INSERT INTO runner_nodes(id, kind, label, capabilities, status, max_slots, active_slots, last_seen, meta) "
        "VALUES(?,?,?,?, 'ready', ?, 0, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET kind=excluded.kind, label=excluded.label, capabilities=excluded.capabilities, "
        "status='ready', max_slots=excluded.max_slots, last_seen=excluded.last_seen, meta=excluded.meta",
        (rid, kind, label, json.dumps(caps, ensure_ascii=False), max_slots, now, json.dumps(d.get("meta") or {}, ensure_ascii=False)[:1000]),
    )
    humans.audit("runner.register", f"runner:{rid}", {"kind": kind, "capabilities": caps, "max_slots": max_slots})
    return ok(runner=_runner_view(store.row("SELECT * FROM runner_nodes WHERE id=?", (rid,)), now))


@bp.post("/api/runners/heartbeat")
@member_required()
def runners_heartbeat():
    d = request.get_json(silent=True) or {}
    rid = str(d.get("id") or "").strip()[:64]
    row = store.row("SELECT * FROM runner_nodes WHERE id=?", (rid,))
    if not row:
        return fail("Runner 未注册", 404)
    status = str(d.get("status") or "ready").strip().lower()
    if status not in ("ready", "busy", "draining", "offline"):
        status = "ready"
    active = max(0, min(row["max_slots"], int(d.get("active_slots") or 0)))
    now = time.time()
    store.run("UPDATE runner_nodes SET status=?, active_slots=?, last_seen=? WHERE id=?", (status, active, now, rid))
    return ok(runner=_runner_view(store.row("SELECT * FROM runner_nodes WHERE id=?", (rid,)), now))


def route_task(task_text, *, prefer_local=False):
    """Route a task between local edge runners (GPU/private data) and 7x24 cloud runners."""
    now = time.time()
    needs_local = bool(prefer_local or _LOCAL_TRIGGERS.search(task_text or ""))
    runners = [_runner_view(r, now) for r in store.rows("SELECT * FROM runner_nodes ORDER BY id")]
    online = [r for r in runners if r["online"] and r["status"] == "ready" and r["available_slots"] > 0]
    if needs_local:
        local = [r for r in online if r["kind"] == "local"]
        if local:
            chosen = max(local, key=lambda r: r["available_slots"])
            return {"target": "local", "runner": chosen, "reason": "任务涉及 GPU/私有数据/内网环境，已路由至本地算力节点"}
        return {"target": "local", "runner": None, "reason": "任务需要本地算力/内网节点，当前无在线本地 Runner，已排队等待"}
    cloud = [r for r in online if r["kind"] == "cloud"]
    if cloud:
        chosen = max(cloud, key=lambda r: r["available_slots"])
        return {"target": "cloud", "runner": chosen, "reason": "常规任务已路由至云端托管沙箱 Runner（支持成员离线 7×24 执行）"}
    local = [r for r in online if r["kind"] == "local"]
    if local:
        chosen = max(local, key=lambda r: r["available_slots"])
        return {"target": "local", "runner": chosen, "reason": "云端 Runner 空闲不足，回退至在线本地节点"}
    return {"target": "local", "runner": None, "reason": "暂无在线托管 Runner，等待成员本地执行器领取"}


@bp.post("/api/runners/route")
@member_required()
def runners_route():
    d = request.get_json(silent=True) or {}
    text = f"{d.get('title', '')} {d.get('detail', '')} {' '.join(d.get('tags') or [])}"
    decision = route_task(text, prefer_local=bool(d.get("prefer_local")))
    return ok(**decision)


@bp.get("/api/papers/<int:pid>/repro-bundle")
@member_required()
def paper_repro_bundle(pid):
    """Generate reproducible Dockerfile + script/data SHA-256 manifest for a research paper."""
    p = papers._paper(pid)
    if not p:
        return fail("论文不存在", 404)
    files = store.rows("SELECT path, sha, size FROM files WHERE deleted=0 ORDER BY path")
    assets = store.rows("SELECT id, name, sha, size, mime FROM assets WHERE deleted=0 ORDER BY id DESC LIMIT 100")
    links = store.rows("SELECT id, kind, ref_id, category, provenance FROM paper_links WHERE paper_id=? ORDER BY id", (pid,))
    req_file = store.row("SELECT content FROM files WHERE path='requirements.txt' AND deleted=0")
    req_lines = [ln.strip() for ln in (req_file["content"] or b"").decode("utf-8", "replace").splitlines() if ln.strip() and not ln.strip().startswith("#")] if req_file else []

    dockerfile = "\n".join([
        "# Auto-generated TeamAgent Research Reproducible Container",
        f"# Paper #{pid}: {p['title']}",
        "FROM python:3.12-slim",
        "WORKDIR /workspace",
        "COPY requirements.txt /workspace/requirements.txt",
        "RUN pip install --no-cache-dir -r requirements.txt" if req_lines else "# No extra Python dependencies pinned",
        "COPY . /workspace",
        'CMD ["python", "-m", "pytest", "-q"]',
        "",
    ])
    manifest = {
        "schema": "teamagent.repro/1",
        "paper_id": pid,
        "paper_title": p["title"],
        "generated_at": time.time(),
        "python_version": "3.12",
        "dependencies": req_lines,
        "code_files": [{"path": f["path"], "sha256": f["sha"], "size": f["size"]} for f in files],
        "data_assets": [{"id": a["id"], "name": a["name"], "sha256": a["sha"], "size": a["size"], "mime": a["mime"]} for a in assets],
        "provenance_links": [{"id": l["id"], "kind": l["kind"], "ref_id": l["ref_id"], "category": l["category"]} for l in links],
    }
    manifest_digest = hashlib.sha256(json.dumps(manifest, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    return ok(dockerfile=dockerfile, manifest=manifest, manifest_sha256=manifest_digest)
