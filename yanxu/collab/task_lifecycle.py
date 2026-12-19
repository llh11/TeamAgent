"""Unified task lifecycle state machine, lease fencing, and atomic idempotency (v3.2.2).

All task entry points (Hub web/API, Studio, Runner, MCP, A2A) share this single
source of truth for task claiming, delivery for human review, cancellation,
reassignment, and transaction-atomic idempotency.
"""
from __future__ import annotations

import hashlib
import json
import time

import store


class LifecycleError(Exception):
    """Domain error carrying HTTP status, machine-readable reason_code, and extra fields."""

    def __init__(self, message: str, status: int = 409, reason_code: str = "", **extra):
        super().__init__(message)
        self.message = message
        self.status = status
        self.reason_code = reason_code
        self.extra = extra


def request_digest(payload) -> str:
    """Compute canonical SHA-256 hex digest of a JSON-serializable request payload."""
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _scoped_idem_key(op: str, team_id: str, project_id: str, actor_id: int) -> str:
    return f"{op}::t={team_id}::p={project_id}::a={int(actor_id)}"


def run_idempotent_tx(
    op: str,
    idempotency_key: str,
    actor_id: int,
    request_payload,
    fn,
    *,
    team_id: str | None = None,
    project_id: str | None = None,
):
    """Execute `fn(db)` atomically inside `store.tx()`, bound to `(team, project, op, actor, key)`.

    - Guarantees that concurrent requests with the same 5-tuple execute `fn(db)` at most once.
    - Binds SHA-256 request digest: reusing the same key with a different payload raises
      `LifecycleError(..., 409, reason_code="idempotency_payload_mismatch")`.
    - Returns `(result_dict, duplicate_bool)`.
    """
    key = str(idempotency_key or "").strip()[:128]
    if not key:
        with store.tx() as db:
            res = fn(db)
        return res, False

    tid = team_id or store.team_id()
    pid = project_id or store.project_id()
    scoped = _scoped_idem_key(op, tid, pid, actor_id)
    req_hash = request_digest(request_payload)
    now = time.time()

    with store.tx() as db:
        cur = db.execute(
            "INSERT OR IGNORE INTO protocol_idempotency("
            "scope, idempotency_key, actor_id, project_id, team_id, request_hash, response_json, created_at"
            ") VALUES(?,?,?,?,?,?,?,?)",
            (scoped, key, int(actor_id), pid, tid, req_hash, "__PENDING__", now),
        )
        if getattr(cur, "rowcount", 0) == 0:
            row = db.execute(
                "SELECT request_hash, response_json FROM protocol_idempotency WHERE scope=? AND idempotency_key=?",
                (scoped, key),
            ).fetchone()
            if row:
                stored_hash = row["request_hash"] or ""
                if stored_hash and stored_hash != req_hash:
                    raise LifecycleError(
                        "同一幂等键携带了不同的请求体，拒绝重放",
                        409,
                        reason_code="idempotency_payload_mismatch",
                        idempotency_key=key,
                    )
                raw = row["response_json"] or ""
                if raw and raw != "__PENDING__":
                    cached = json.loads(raw)
                    if isinstance(cached, dict):
                        cached["duplicate"] = True
                    return cached, True
            raise LifecycleError(
                "相同幂等键的请求正在处理中，请稍后重试",
                409,
                reason_code="idempotency_in_progress",
                idempotency_key=key,
            )

        res = fn(db)
        if isinstance(res, dict):
            res.setdefault("idempotency_key", key)
            res["duplicate"] = False
        db.execute(
            "UPDATE protocol_idempotency SET response_json=? WHERE scope=? AND idempotency_key=?",
            (json.dumps(res, ensure_ascii=False), scoped, key),
        )
    return res, False


def claim_task_in_tx(
    db,
    tid: int,
    member: dict,
    *,
    node: str = "",
    run: str = "",
    source: str = "hub",
    review: bool = False,
    allow_takeover: bool = False,
    require_live_heartbeat: bool = False,
    now: float | None = None,
) -> dict:
    """Unified task claim/start transition enforcing deps, confirm_state, owns conflicts, and leases."""
    import orchestration
    import projects
    import scheduling
    import tasks as tasks_mod

    now = time.time() if now is None else now
    if not projects.execution_allowed(member["id"]):
        raise LifecycleError("当前项目未处于可执行的活动状态", 403, reason_code="project_inactive")

    all_t = {t["id"]: t for t in tasks_mod.all_tasks(db, now)}
    t = all_t.get(tid)
    if not t:
        if db.execute("SELECT 1 FROM tasks WHERE id=? AND status='cancelled'", (tid,)).fetchone():
            raise LifecycleError("任务已取消", 409, reason_code="task_cancelled")
        raise LifecycleError(f"任务 #{tid} 不存在", 404, reason_code="task_not_found")

    me = member["id"]
    old_owner = t["assignee"]
    need_takeover = old_owner is not None and old_owner != me
    if need_takeover:
        if allow_takeover:
            pres = tasks_mod._active_presence(db, now=now)
            online = store.executor_live(db, me, node, now, run) if node else (
                store.executor_status(db, now).get(me, {}).get("online", False)
            )
            can_steal = (
                online
                and not t.get("assignment_locked")
                and not scheduling.held(t)
                and tasks_mod._owner_offline(old_owner, pres, store.conf(), now)
            )
            if not can_steal:
                raise LifecycleError("任务已分配给其他成员，请停止执行", 403, reason_code="task_owned_by_other")
        elif member.get("role") != "admin":
            raise LifecycleError("只有任务负责人或管理员可以领取此任务", 403, reason_code="task_owned_by_other")
        else:
            need_takeover = False  # admin explicitly claiming on behalf without takeover reset

    # Unified eligibility check (deps, confirm_state, gate_wait, scheduling, cooldown, paper_execution_problem)
    if problem := tasks_mod._start_problem(t, db, all_t, now):
        raise LifecycleError(problem, 409, reason_code="task_not_eligible")

    # Unified active lease check
    lease = db.execute("SELECT * FROM task_leases WHERE task_id=?", (tid,)).fetchone()
    if lease and t["status"] == "doing":
        same_holder = (node, run) == (lease["node"], lease["run"]) and lease["member_id"] == me
        if not same_holder:
            # Check if existing lease is from a live executor or active runner/external lease
            is_runner_or_ext = str(lease["node"] or "").startswith("runner:") or not require_live_heartbeat
            if is_runner_or_ext or tasks_mod._lease_executor_live(db, lease["member_id"], lease["node"], now, lease["run"]):
                raise LifecycleError(
                    f"任务 #{tid} 正在被执行端 ({lease['node']}) 持有有效租约执行中",
                    409,
                    reason_code="task_leased",
                )

    if require_live_heartbeat and (not node or not store.executor_live(db, me, node, now, run)):
        raise LifecycleError("当前设备的 Agent 心跳已失效", 409, reason_code="executor_heartbeat_stale")

    # Unified owns directory overlap conflict check
    if clash := tasks_mod.running_conflict(t, all_t.values(), db, now):
        raise LifecycleError(f"任务 #{clash} 正在写入重叠目录", 409, reason_code="owns_conflict", conflict_task_id=clash)
    if clash := orchestration.dispatch_conflict(t, all_t, db):
        raise LifecycleError(f"默认单执行者：请等待任务 #{clash} 完成执行", 409,
                             reason_code="single_executor", conflict_task_id=clash)

    if need_takeover:
        db.execute(
            "INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)",
            (now, me, tid, "dispatch", f"接管离线成员(#{old_owner})任务: {t['title']}"),
        )
        prev_cstate = t.get("confirm_state") or "auto"
        if prev_cstate in ("confirmed", "adjusted", "declined"):
            db.execute(
                "INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)",
                (
                    now,
                    me,
                    tid,
                    "confirm_reset",
                    f"接管 #{tid}「{t['title']}」：已重置原负责人(#{old_owner})的确认状态（{prev_cstate}）"[:500],
                ),
            )

    if node:
        db.execute(
            "INSERT INTO task_leases(task_id,member_id,node,run) VALUES(?,?,?,?) "
            "ON CONFLICT(task_id) DO UPDATE SET member_id=excluded.member_id,node=excluded.node,run=excluded.run",
            (tid, me, node[:64], run[:64]),
        )
    else:
        db.execute("DELETE FROM task_leases WHERE task_id=?", (tid,))

    if need_takeover:
        db.execute(
            "UPDATE tasks SET assignee=?,status='doing',blocked_at=NULL,started_at=COALESCE(started_at,?),"
            "review_required=MAX(COALESCE(review_required,0),?),confirm_state='auto',confirmed_by=NULL,confirmed_at=NULL WHERE id=?",
            (me, now, int(review), tid),
        )
    else:
        db.execute(
            "UPDATE tasks SET assignee=COALESCE(assignee,?),status='doing',blocked_at=NULL,started_at=COALESCE(started_at,?),"
            "review_required=MAX(COALESCE(review_required,0),?) WHERE id=?",
            (me, now, int(review), tid),
        )

    if t["status"] != "doing" or need_takeover or source != "hub":
        ev_kind = f"{source}_claim" if source != "hub" else "start"
        ev_msg = f"{source.upper()}({node}) 领取任务 #{tid}: {t['title']}" if source != "hub" else f"开始: {t['title']}"
        db.execute(
            "INSERT INTO events(ts,member_id,task_id,kind,msg,payload) VALUES(?,?,?,?,?,?)",
            (now, me, tid, ev_kind, ev_msg[:500], json.dumps({"executor": node, "run": run}) if source == "a2a" else None),
        )

    used = orchestration.record_start(t, all_t, db, me)
    updated = dict(db.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone())
    lease_row = db.execute("SELECT task_id,member_id,node,run FROM task_leases WHERE task_id=?", (tid,)).fetchone()
    return {
        "task": updated,
        "lease": dict(lease_row) if lease_row else None,
        "assignee": updated["assignee"],
        "contract_used": used,
        "review_required": bool(updated.get("review_required")),
    }


def deliver_for_review_in_tx(
    db,
    tid: int,
    member: dict,
    *,
    note: str,
    source: str = "hub",
    event_kind: str = "review",
    event_msg: str = "",
    event_payload: dict | None = None,
    now: float | None = None,
) -> dict:
    """Unified delivery transition into human review (always sets review_required=1 and clears lease)."""
    import projects

    now = time.time() if now is None else now
    if not projects.execution_allowed(member["id"]):
        raise LifecycleError("当前项目未处于可执行的活动状态", 403, reason_code="project_inactive")

    row = db.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
    if not row:
        raise LifecycleError(f"任务 #{tid} 不存在", 404, reason_code="task_not_found")
    if row["assignee"] != member["id"] and member.get("role") != "admin":
        raise LifecycleError("只有任务负责人或管理员可以提交成果", 403, reason_code="forbidden")
    if row["status"] in ("done", "cancelled"):
        raise LifecycleError(f"任务 #{tid} 当前状态为 {row['status']}，不可提交", 409, reason_code="invalid_status")

    db.execute(
        "UPDATE tasks SET status='review', review_required=1, last_note=? WHERE id=?",
        (note[:500], tid),
    )
    db.execute("DELETE FROM task_leases WHERE task_id=?", (tid,))
    db.execute(
        "INSERT INTO events(ts,member_id,task_id,kind,msg,payload) VALUES(?,?,?,?,?,?)",
        (now, member["id"], tid, event_kind, (event_msg or note)[:500],
         json.dumps(event_payload, ensure_ascii=False) if event_payload is not None else None),
    )
    import proactive
    proactive.mark_dirty()   # 只改进程内标记，事务中调用安全
    return dict(db.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone())


def cancel_task_in_tx(
    db,
    tid: int,
    member: dict,
    *,
    note: str = "",
    source: str = "hub",
    now: float | None = None,
) -> dict:
    """Unified task cancellation transition (preserves completed tasks, revokes active lease)."""
    import projects

    now = time.time() if now is None else now
    if not projects.execution_allowed(member["id"]):
        raise LifecycleError("当前项目未处于可执行的活动状态", 403, reason_code="project_inactive")

    row = db.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
    if not row:
        raise LifecycleError(f"任务 #{tid} 不存在", 404, reason_code="task_not_found")
    if row["assignee"] != member["id"] and member.get("role") != "admin":
        raise LifecycleError("只有任务负责人或管理员可以取消此任务", 403, reason_code="forbidden")
    if row["status"] == "done":
        raise LifecycleError("已完成任务不能取消", 409, reason_code="task_already_done")

    db.execute(
        "UPDATE tasks SET status='cancelled', last_note=? WHERE id=?",
        ((note or f"{source} 取消任务")[:500], tid),
    )
    db.execute("DELETE FROM task_leases WHERE task_id=?", (tid,))
    db.execute(
        "INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)",
        (now, member["id"], tid, source if source != "hub" else "cancel", f"{source} 取消任务 #{tid}"[:500]),
    )
    return dict(db.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone())


def reassign_task_in_tx(db, task: dict, new_assignee: int, *, reason: str, actor_id: int, now: float | None = None):
    """Unified task reassignment delegating to canonical transfer_task_in_tx."""
    import tasks as tasks_mod

    return tasks_mod.transfer_task_in_tx(
        db, task, new_assignee, reason=reason, now=time.time() if now is None else now, actor_id=actor_id
    )
