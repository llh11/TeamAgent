"""TeamAgent 3.4.0 受管 Runner 节点身份与控制面。

- 每个注册的 Runner 节点可签发独立节点密钥 ``rn_<团队>_<随机>``，库内只存 SHA-256 摘要；管理员可轮换、吊销。
- 节点路径 ``/api/runner-node/*`` 只接受节点密钥（拒绝成员 Token），成员路径只接受成员 Token（受管/云端节点的作业改走节点路径）。
- 控制面：心跳(含 Docker 可用性)、拉取作业、控制指令(cancelling)轮询、确认启动/取消、回传成果。
- 所有节点动作都重新校验：节点未吊销、作业属于本节点、作业所属项目仍为活动状态、认领成员仍是团队成员。
"""
import hashlib
import base64
import json
import re
import secrets
import time

from flask import Blueprint, g, jsonify, request

import humans
import object_blobs
import store

PICKUP_STALE_SEC = 300  # 取走后超过该时长仍未确认启动，允许重新取走（执行进程崩溃兜底）
from auth import _token, fail, member_required, ok

bp = Blueprint("runner_nodes", __name__)

KEY_RE = re.compile(r"rn_([a-f0-9]{32}|legacy)_[a-f0-9]{32}")
HEARTBEAT_WINDOW = 24 * 3600
EXPECTED_HEARTBEAT_SEC = 30      # 在线率分母按此间隔计算期望心跳数
HEARTBEAT_KEEP = 3 * 24 * 3600   # 心跳明细只保留 72 小时


def _digest(key):
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def new_node_key():
    tid = store.team_id()
    return f"rn_{tid}_{secrets.token_hex(16)}"


def issue_key(runner_id, actor_id, *, rotate=False):
    """签发或轮换节点密钥。返回明文（仅此一次）。调用方须已在 default 项目作用域内。"""
    key = new_node_key()
    now = time.time()
    with store.project_scope("default"), store.tx() as db:
        ktbl = store.shared_table(db, "runner_node_keys")
        old = db.execute(f"SELECT * FROM {ktbl} WHERE runner_id=?", (runner_id,)).fetchone()
        if old and not rotate and not old["revoked_at"]:
            raise ValueError("节点已有有效密钥，请使用轮换")
        version = int(old["version"]) + 1 if old else 1
        if old:
            db.execute(
                f"UPDATE {ktbl} SET digest=?, prefix=?, version=?, rotated_at=?, revoked_at=NULL, last_used=NULL WHERE runner_id=?",
                (_digest(key), key[:10], version, now, runner_id),
            )
        else:
            db.execute(
                f"INSERT INTO {ktbl}(runner_id,digest,prefix,version,created_by,created_at) VALUES(?,?,?,?,?,?)",
                (runner_id, _digest(key), key[:10], version, actor_id, now),
            )
    return key, version


def revoke_key(runner_id):
    now = time.time()
    with store.project_scope("default"), store.tx() as db:
        ktbl = store.shared_table(db, "runner_node_keys")
        row = db.execute(f"SELECT * FROM {ktbl} WHERE runner_id=?", (runner_id,)).fetchone()
        if not row:
            return False
        db.execute(f"UPDATE {ktbl} SET revoked_at=? WHERE runner_id=?", (now, runner_id))
    return True


def key_status(runner_id):
    with store.project_scope("default"):
        row = store.row("SELECT runner_id,prefix,version,created_at,rotated_at,revoked_at,last_used FROM runner_node_keys WHERE runner_id=?", (runner_id,))
    if not row:
        return {"issued": False}
    return {"issued": True, "active": not row["revoked_at"], "prefix": row["prefix"], "version": row["version"],
            "created_at": row["created_at"], "rotated_at": row["rotated_at"], "revoked_at": row["revoked_at"],
            "last_used": row["last_used"]}


def credential_required(runner_id):
    """节点一旦签发过凭证（含已吊销），成员 Token 就不能再代它执行启动/回传/确认取消。

    吊销后同样保持拒绝：否则吊销会让攻击者退回到成员 Token 路径。
    """
    with store.project_scope("default"):
        return bool(store.row("SELECT 1 AS x FROM runner_node_keys WHERE runner_id=?", (runner_id,)))


def _authenticate_node():
    """校验节点密钥。成功返回 (node_row, key_row)；失败返回 (None, (status, body))。"""
    token = _token()
    if not KEY_RE.fullmatch(token or ""):
        # 成员 Token、空值、格式错误一律拒绝，不泄露原因细节
        return None, (401, dict(ok=False, error="需要有效的托管执行器节点凭证", reason_code="node_credential_required"))
    with store.project_scope("default"):
        krow = store.row("SELECT * FROM runner_node_keys WHERE digest=?", (_digest(token),))
        if not krow:
            return None, (401, dict(ok=False, error="节点凭证无效", reason_code="node_credential_invalid"))
        if krow["revoked_at"]:
            return None, (401, dict(ok=False, error="节点凭证已吊销", reason_code="node_credential_revoked"))
        node = store.row("SELECT * FROM runner_nodes WHERE id=?", (krow["runner_id"],))
        if not node:
            return None, (401, dict(ok=False, error="节点已被移除", reason_code="node_credential_invalid"))
        if not krow["last_used"] or time.time() - krow["last_used"] > 15:
            store.run("UPDATE runner_node_keys SET last_used=? WHERE runner_id=?", (time.time(), krow["runner_id"]))
    return (node, krow), None


def node_required(fn):
    from functools import wraps

    @wraps(fn)
    def wrapper(*a, **kw):
        auth, err = _authenticate_node()
        if err:
            return jsonify(err[1]), err[0]
        g.node, g.node_key = auth
        return fn(*a, **kw)
    return wrapper


def _meta(node):
    from runners import _jload
    return _jload(node.get("meta"), {})


def _job_scope(job_row):
    """作业所在项目的作用域管理器（作业行里保存的 project_id）。"""
    return store.project_scope(job_row["project_id"])


def _live_claimer(job_row):
    """认领人必须仍是团队成员，且所在项目仍处于可执行状态；返回 (member, problem)。"""
    import projects
    mid = job_row["claimed_by"]
    me = store.row("SELECT * FROM members WHERE id=? AND role IN ('admin','member')", (mid,)) if mid else None
    if not me:
        return None, "认领成员已不在团队内，作业不可继续"
    with store.project_scope(job_row["project_id"]):
        proj = projects.current()
        if not proj or proj.get("state", "active") != "active":
            return me, "所属项目已暂停或结束，停止执行并保留本地进度"
        ctl = projects.control(mid, f"runner:{job_row['runner_id']}")
        if ctl and ctl["paused"]:
            return me, "认领成员的 Agent 已被暂停"
    return me, None


# ---------------------------------------------------------------- 管理员：签发 / 轮换 / 吊销 / 查看
@bp.post("/api/runners/<rid>/node-key")
@member_required(admin=True)
def node_key_issue(rid):
    d = request.get_json(silent=True) or {}
    action = str(d.get("action") or "issue").strip().lower()
    if action not in ("issue", "rotate", "revoke"):
        return fail("action 仅支持 issue / rotate / revoke", 400)
    with store.project_scope("default"):
        if not store.row("SELECT id FROM runner_nodes WHERE id=?", (rid,)):
            return fail("托管执行器节点不存在", 404)
    if action == "revoke":
        if not revoke_key(rid):
            return fail("该节点尚未签发凭证", 404)
        humans.audit("runner.node_key.revoke", f"runner:{rid}", {})
        store.event(g.me["id"], "runner_control", f"管理员吊销了节点 {rid} 的凭证")
        return ok(runner_id=rid, key=key_status(rid))
    try:
        key, version = issue_key(rid, g.me["id"], rotate=(action == "rotate"))
    except ValueError as e:
        return fail(str(e), 409, reason_code="node_key_exists")
    humans.audit(f"runner.node_key.{action}", f"runner:{rid}", {"version": version, "prefix": key[:10]})
    store.event(g.me["id"], "runner_control", f"管理员对节点 {rid} {'轮换' if action == 'rotate' else '签发'}了凭证（v{version}）")
    resp = ok(runner_id=rid, node_key=key, version=version, key=key_status(rid),
              notice="节点凭证只显示这一次，库内仅保存 SHA-256 摘要；请立即配置到托管执行器宿主机。")
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.get("/api/runners/<rid>/node-key")
@member_required(admin=True)
def node_key_get(rid):
    return ok(runner_id=rid, key=key_status(rid))


# ---------------------------------------------------------------- 节点路径：心跳 / 指令 / 作业
@bp.post("/api/runner-node/heartbeat")
@node_required
def node_heartbeat():
    d = request.get_json(silent=True) or {}
    node = g.node
    meta = _meta(node)
    status_locked = node["status"] in ("paused", "disabled") or meta.get("accepting_jobs", True) is False
    req_status = str(d.get("status") or "ready").strip().lower()
    if req_status not in ("ready", "busy", "draining", "offline"):
        req_status = "ready"
    if req_status == "busy":
        req_status = "ready"   # 槽位占用由 Hub 权威计数（领取 +1，回传/取消确认 -1），节点不得靠自报 busy 影响派单
    try:
        reported_active = max(0, min(int(node["max_slots"] or 1), int(d.get("active_slots") or 0)))
    except (TypeError, ValueError):
        return fail("active_slots 必须是整数", 400)
    docker_ok = 1 if d.get("docker_ok", True) else 0
    version = str(d.get("agent_version") or "")[:40]
    now = time.time()
    next_status = node["status"] if status_locked else req_status
    if not docker_ok and not status_locked:
        next_status = "draining"   # Docker 守护进程不可用：停止派单（成员侧领取要求 status=ready），恢复后下一次心跳自动回到 ready
    with store.project_scope("default"), store.tx() as db:
        rtbl = store.shared_table(db, "runner_nodes")
        htbl = store.shared_table(db, "runner_heartbeats")
        db.execute(f"UPDATE {rtbl} SET status=?, last_seen=? WHERE id=?", (next_status, now, node["id"]))
        db.execute(f"INSERT INTO {htbl}(runner_id,ts,status,active_slots,docker_ok,agent_version) VALUES(?,?,?,?,?,?)",
                   (node["id"], now, next_status, reported_active, docker_ok, version))
        db.execute(f"DELETE FROM {htbl} WHERE runner_id=? AND ts<?", (node["id"], now - HEARTBEAT_KEEP))
        updated = db.execute(f"SELECT * FROM {rtbl} WHERE id=?", (node["id"],)).fetchone()
    from runners import _runner_view
    return ok(runner=_runner_view(dict(updated), now), locked=status_locked)


@bp.get("/api/runner-node/directives")
@node_required
def node_directives():
    """节点拉取待执行的控制指令（当前为 cancel）。指令不被确认前持续返回，确保宿主机重启后不丢。"""
    node = g.node
    with store.project_scope("default"):
        rows = store.rows("SELECT * FROM runner_directives WHERE runner_id=? AND acked_at IS NULL ORDER BY id LIMIT 50", (node["id"],))
    out = []
    for r in rows:
        with store.team_scope(store.team_id()), store.project_scope(r["project_id"]):
            job = store.row("SELECT id,state,claim_token,container_name FROM runner_jobs WHERE id=?", (r["job_id"],))
        if not job:
            continue
        out.append({"id": r["id"], "kind": r["kind"], "job_id": r["job_id"], "project_id": r["project_id"],
                    "job_state": job["state"], "claim_token": job["claim_token"], "container_name": job["container_name"] or ""})
    return ok(directives=out)


@bp.post("/api/runner-node/directives/<int:did>/ack")
@node_required
def node_directive_ack(did):
    with store.project_scope("default"):
        row = store.row("SELECT * FROM runner_directives WHERE id=? AND runner_id=?", (did, g.node["id"]))
        if not row:
            return fail("指令不存在", 404)
        store.run("UPDATE runner_directives SET acked_at=? WHERE id=? AND acked_at IS NULL", (time.time(), did))
    return ok()


def enqueue_cancel_directive(db_default, runner_id, project_id, job_id):
    """在调用方已持有的事务里登记取消指令（幂等）。db_default 须为 default 作用域的连接。"""
    htbl = store.shared_table(db_default, "runner_directives")
    exists = db_default.execute(
        f"SELECT id FROM {htbl} WHERE runner_id=? AND job_id=? AND project_id=? AND kind='cancel' AND acked_at IS NULL",
        (runner_id, job_id, project_id)).fetchone()
    if exists:
        return exists["id"]
    return db_default.execute(
        f"INSERT INTO {htbl}(runner_id,team_id,project_id,job_id,kind,created_at) VALUES(?,?,?,?,'cancel',?)",
        (runner_id, store.team_id(), project_id, job_id, time.time())).lastrowid


@bp.post("/api/runner-node/jobs/claim")
@node_required
def node_claim_next():
    """节点按本节点的白名单拉取可执行作业：成员已在 Hub 登记 claimed 作业，节点只能领取指派给自己的作业。"""
    node = g.node
    meta = _meta(node)
    now = time.time()
    body = request.get_json(silent=True) or {}
    exclude = {int(x) for x in (body.get("exclude") or []) if str(x).isdigit()}
    with store.project_scope("default"):
        projects_rows = store.rows("SELECT id FROM projects")
    scopes = ["default"] + [p["id"] for p in projects_rows]
    allowed = meta.get("allowed_projects") or []
    for pid in scopes:
        if allowed and pid not in allowed:
            continue
        with store.project_scope(pid):
            jobs = store.rows("SELECT * FROM runner_jobs WHERE runner_id=? AND project_id=? AND state='claimed' ORDER BY id LIMIT 20",
                              (node["id"], pid))
        for job in jobs:
            if job["id"] in exclude:
                continue
            me, problem = _live_claimer(job)
            if problem:
                continue
            from runners import _job_view, _jload
            ds = _jload(job["data_scope"], {})
            picked = float(ds.get("picked_at") or 0)
            if picked and now - picked < PICKUP_STALE_SEC:
                continue  # 已被本节点的另一个执行进程取走，等待其确认启动
            ds["picked_at"] = now
            with store.project_scope(pid), store.tx() as db:
                # 以原 data_scope 作比较条件原子取走，两个进程同时拉取时只有一个成功
                taken = db.execute(
                    "UPDATE runner_jobs SET data_scope=? WHERE id=? AND state='claimed' "
                    "AND (data_scope=? OR (data_scope IS NULL AND ? IS NULL))",
                    (json.dumps(ds, ensure_ascii=False), job["id"], job["data_scope"], job["data_scope"]),
                ).rowcount
            if not taken:
                continue
            view = _job_view(dict(job))
            return ok(job={
                "id": job["id"], "project_id": pid, "task_id": job["task_id"], "claim_token": job["claim_token"],
                "mode": job["mode"], "image": job["image"], "command": job["command"],
                "limits": view["limits"], "inputs": view["inputs"], "outputs": view["outputs"],
                "network_policy": ds.get("network_policy") or "none",
                "task_kind": ds.get("task_kind") or "cpu_repro_verify",
                "local_only": bool(ds.get("local_only")),
                "workspace_snapshot": view["workspace_snapshot"],
                "eval_run": ds.get("eval_run"),
            }, server_time=now)
    return ok(job=None, server_time=now)


def _valid_node_project(raw_pid):
    """校验 Runner 节点传入的 project_id 格式、项目存在性与节点允许范围，防止路径穿越或幽灵库初始化。"""
    import re as _re
    pid = str(raw_pid or "default").strip() or "default"
    if pid != "default" and not _re.fullmatch(r"[a-f0-9]{32}", pid):
        return None, fail("项目标识无效", 400)
    if pid != "default":
        with store.project_scope("default"):
            exists = store.row("SELECT 1 FROM projects WHERE id=?", (pid,))
        if not exists:
            return None, fail("项目不存在", 404)
    allowed = g.node.get("allowed_projects") if isinstance(g.node, dict) else None
    if isinstance(allowed, list) and allowed and pid not in allowed:
        return None, fail("该节点无权访问此项目", 403)
    return pid, None


@bp.get("/api/runner-node/jobs/<int:jid>/workspace")
@node_required
def node_job_workspace(jid):
    """按作业冻结的快照下发工作区文件（只读视图），仅限属于本节点且认领人仍有效的作业。"""
    pid, err = _valid_node_project(request.args.get("project_id"))
    if err:
        return err
    with store.project_scope(pid):
        job = store.row("SELECT * FROM runner_jobs WHERE id=? AND project_id=?", (jid, pid))
        if not job or job["runner_id"] != g.node["id"]:
            return fail("作业不存在或不属于本节点", 404)
        me, problem = _live_claimer(job)
        if problem:
            return fail(problem, 409, reason_code="claimer_or_project_inactive")
        from runners import _jload
        snap = _jload(job["workspace_snapshot"], {})
        files = []
        for path, meta in snap.items():
            blob = store.row("SELECT sha,content FROM file_history WHERE path=? AND rev=? AND sha=?", (path, int(meta.get("rev") or 0), meta.get("sha")))
            if not blob:
                blob = store.row("SELECT sha,content FROM files WHERE path=? AND sha=? AND deleted=0", (path, meta.get("sha")))
            if not blob:
                continue
            raw = object_blobs.repo_content(blob)
            if hashlib.sha256(raw).hexdigest() != meta.get("sha"):
                return fail(f"工作区文件 {path} 校验失败", 409, reason_code="workspace_digest_mismatch")
            files.append({"path": path, "rev": meta.get("rev"), "sha256": meta.get("sha"), "content_b64": base64.b64encode(raw).decode()})
        evaluation = _jload(job["data_scope"], {}).get("eval_run") or {}
        if evaluation.get("strategy"):
            policy = evaluation["strategy"].encode()
            files.append({"path": "teamagent-forge-strategy.json", "rev": 0,
                          "sha256": hashlib.sha256(policy).hexdigest(), "content_b64": base64.b64encode(policy).decode()})
    return ok(files=files)


@bp.post("/api/runner-node/jobs/<int:jid>/confirm-start")
@node_required
def node_confirm_start(jid):
    from runners import confirm_start_core
    d = request.get_json(silent=True) or {}
    pid, err = _valid_node_project(d.get("project_id"))
    if err:
        return err
    with store.project_scope(pid):
        job = store.row("SELECT * FROM runner_jobs WHERE id=? AND project_id=?", (jid, pid))
    if not job or job["runner_id"] != g.node["id"]:
        return fail("作业不存在或不属于本节点", 404)
    me, problem = _live_claimer(job)
    if problem:
        return fail(problem, 409, reason_code="claimer_or_project_inactive")
    if d.get("container_name"):
        with store.project_scope(pid):
            store.run("UPDATE runner_jobs SET container_name=? WHERE id=?", (str(d["container_name"])[:120], jid))
    status, body = confirm_start_core(pid, jid, str(d.get("claim_token") or "").strip(), node_id=g.node["id"])
    return jsonify(body), status


@bp.post("/api/runner-node/jobs/<int:jid>/complete")
@node_required
def node_complete(jid):
    from runners import complete_core
    d = request.get_json(silent=True) or {}
    pid, err = _valid_node_project(d.get("project_id"))
    if err:
        return err
    with store.project_scope(pid):
        job = store.row("SELECT * FROM runner_jobs WHERE id=? AND project_id=?", (jid, pid))
    if not job or job["runner_id"] != g.node["id"]:
        return fail("作业不存在或不属于本节点", 404)
    me, problem = _live_claimer(job)
    # 项目暂停/认领人离队后仍允许节点回报终态（避免作业悬挂），但禁止写回仓库文件
    status, body = complete_core(pid, jid, d, me or {"id": job["claimed_by"]}, node_id=g.node["id"], allow_writeback=not problem)
    return jsonify(body), status


@bp.post("/api/runner-node/jobs/<int:jid>/confirm-cancel")
@node_required
def node_confirm_cancel(jid):
    from runners import confirm_cancel_core
    d = request.get_json(silent=True) or {}
    pid, err = _valid_node_project(d.get("project_id"))
    if err:
        return err
    with store.project_scope(pid):
        job = store.row("SELECT * FROM runner_jobs WHERE id=? AND project_id=?", (jid, pid))
    if not job or job["runner_id"] != g.node["id"]:
        return fail("作业不存在或不属于本节点", 404)
    status, body = confirm_cancel_core(pid, jid, d, node_id=g.node["id"])
    if status == 200:
        with store.project_scope("default"):
            store.run("UPDATE runner_directives SET acked_at=? WHERE runner_id=? AND job_id=? AND acked_at IS NULL",
                      (time.time(), g.node["id"], jid))
    return jsonify(body), status


def heartbeat_stats(runner_id, now=None, window=HEARTBEAT_WINDOW):
    """24 小时在线率：实收心跳数 / 期望心跳数（按首次心跳起算，窗口不足 24h 时按实际观察时长）。"""
    now = time.time() if now is None else now
    since = now - window
    with store.project_scope("default"):
        rows = store.rows("SELECT ts,docker_ok FROM runner_heartbeats WHERE runner_id=? AND ts>=? ORDER BY ts", (runner_id, since))
    if not rows:
        return {"window_hours": round(window / 3600, 1), "observed_hours": 0.0, "received": 0, "expected": 0,
                "availability": None, "longest_gap_sec": None, "docker_unavailable_samples": 0}
    first = rows[0]["ts"]
    observed = max(EXPECTED_HEARTBEAT_SEC, now - first)
    expected = max(1, int(observed // EXPECTED_HEARTBEAT_SEC))
    # 以 2 倍心跳间隔为容忍窗口，把时间轴切成 EXPECTED 秒的桶，统计有心跳的桶比例，避免高频心跳造成 >100%
    buckets = {int((r["ts"] - first) // EXPECTED_HEARTBEAT_SEC) for r in rows}
    covered = len(buckets)
    gaps = [rows[i + 1]["ts"] - rows[i]["ts"] for i in range(len(rows) - 1)]
    gaps.append(now - rows[-1]["ts"])
    return {
        "window_hours": round(window / 3600, 1),
        "observed_hours": round(observed / 3600, 2),
        "received": len(rows),
        "expected": expected,
        "covered_buckets": covered,
        "availability": round(min(1.0, covered / expected), 4),
        "longest_gap_sec": round(max(gaps), 1),
        "docker_unavailable_samples": sum(1 for r in rows if not r["docker_ok"]),
    }
