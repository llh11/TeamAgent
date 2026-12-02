"""后台任务: 规划/部署都可能超过 gunicorn 30s 超时, 放到线程里跑, 前端轮询结果。
长任务(云端AI规划)可以通过 report() 上报阶段和模型实时输出, 前端“规划监看”据此显示过程。"""
import json
import contextvars
import logging
import threading
import time

from flask import Blueprint, Response, request, stream_with_context

import store
from auth import fail, member_required, ok

bp = Blueprint("jobs", __name__)
_local = threading.local()
_RUNNING = set()
_RUNNING_LOCK = threading.Lock()
ORPHAN_ERROR = "服务重启或后台进程已退出，作业已中断，请重试"
MAX_TEXT = 80000  # 实时输出最多保留的字数
LEASE_SECONDS = 90
HEARTBEAT_SECONDS = 15


def _job_key(jid):
    return (store.team_id(), store.project_id(), int(jid))


def _is_running(jid):
    with _RUNNING_LOCK:
        return _job_key(jid) in _RUNNING


def report(stage=None, text=None, think_chars=None):
    """在后台任务线程里调用: 记录当前阶段(会追加到阶段时间线)、模型已输出的全部文本、思考字数。"""
    jid = getattr(_local, "jid", None)
    if not jid:
        return
    log = _local.log
    if stage and stage != _local.stage:
        _local.stage = stage
        log.append({"stage": stage, "ts": time.time()})
    if text is not None:
        _local.text = text[:MAX_TEXT]
    if think_chars is not None:
        _local.think = think_chars
    store.run("INSERT INTO job_stream(job_id,stage,stages,text,chars,think_chars,updated,model_calls) VALUES(?,?,?,?,?,?,?,?) "
              "ON CONFLICT(job_id) DO UPDATE SET stage=excluded.stage, stages=excluded.stages, text=excluded.text, "
              "chars=excluded.chars, think_chars=excluded.think_chars, updated=excluded.updated, model_calls=excluded.model_calls",
              (jid, _local.stage, json.dumps(log), _local.text, len(_local.text), _local.think, time.time(), json.dumps(_local.calls)))


def current_id():
    return getattr(_local, 'jid', None)


def model_chat(stage, messages, validate=None, **kwargs):
    """Record one request, including numeric samples supplied by the model client."""
    import llm
    if not current_id():
        return llm.chat(messages, validate=validate, **kwargs)
    call = {'label': stage, 'state': 'running'}
    _local.calls.append(call)
    report(stage)

    def sample(metrics):
        call.update(metrics)
        report()

    def retry(reason):
        nonlocal call
        call['state'] = 'failed'
        retry_label = f'{stage} · 重试 {sum(c.get("original_stage") == stage for c in _local.calls) + 1}'
        call = {'label': retry_label, 'state': 'running', 'original_stage': stage}
        _local.calls.append(call)
        report(reason)
        report(retry_label)

    try:
        content = llm.chat(messages, on_metrics=sample, on_retry=retry, validate=validate, **kwargs)
    except Exception:
        call['state'] = 'failed'
        report()
        raise
    call['state'] = 'done'
    report()
    return content


def model_json(stage, messages, keys=(), **kwargs):
    import llm

    def parse(text):
        data = llm.extract_json(text)
        if keys and not any(key in data for key in keys):
            raise ValueError('模型回复缺少任务要求的结果字段')
        return data

    return parse(model_chat(stage, messages, validate=parse, **kwargs))


def start(kind, fn, *args):
    jid = store.run("INSERT INTO jobs(kind,state,created_at) VALUES(?,?,?)", (kind, "running", time.time()))
    return run_existing(jid, fn, *args)


def start_planning(kind, fn, *args, automatic=False):
    """Claim a single planning job for the project across both entry points."""
    now = time.time()
    with store.tx() as db:
        if automatic and db.execute('SELECT 1 FROM tasks LIMIT 1').fetchone():
            return None, False
        active = db.execute("SELECT id FROM jobs WHERE kind IN ('plan','replan') AND state='running' "
                            "AND created_at>? AND (lease_until>? OR (COALESCE(lease_until,0)=0 AND created_at>?)) "
                            "ORDER BY id DESC LIMIT 1", (now - 1860, now, now - LEASE_SECONDS)).fetchone()
        if active:
            return active[0], True
        db.execute("UPDATE jobs SET state='failed',finished_at=?,result=? WHERE kind IN ('plan','replan') AND state='running'",
                   (now, json.dumps({'error': '规划已超时，请重试'})))
        if automatic and db.execute("SELECT 1 FROM jobs WHERE kind IN ('plan','replan') AND created_at>? LIMIT 1",
                                    (now - 600,)).fetchone():
            return None, False
        jid = db.execute("INSERT INTO jobs(kind,state,created_at) VALUES(?,'running',?)", (kind, now)).lastrowid
    if automatic:
        store.event(None, 'plan', '没有任务，自动发起云端 AI 规划')
    return run_existing(jid, fn, *args), False


def run_existing(jid, fn, *args):
    """在后台线程里跑一个已经登记好的 jobs 记录(调用方负责 INSERT, 好让“检查+占位”放进同一个事务)。"""
    key = _job_key(jid)
    finished = threading.Event()
    def renew():
        store.run("UPDATE jobs SET lease_until=? WHERE id=? AND state='running'", (time.time() + LEASE_SECONDS, jid))
    renew()
    with _RUNNING_LOCK:
        _RUNNING.add(key)

    def runner():
        _local.jid, _local.log, _local.stage, _local.text, _local.think, _local.calls = jid, [], None, "", 0, []
        try:
            res = fn(*args)
            encoded = json.dumps(res, ensure_ascii=False)
            if len(encoded) > 20000:
                encoded = json.dumps({"truncated": True, "preview": encoded[:19000]}, ensure_ascii=False)
            store.run("UPDATE jobs SET state='done', result=?, finished_at=?,lease_until=0 WHERE id=? AND state='running'",
                      (encoded, time.time(), jid))
        except Exception as e:  # noqa: BLE001 任何异常都要落库给前端看
            store.run("UPDATE jobs SET state='failed', result=?, finished_at=?,lease_until=0 WHERE id=? AND state='running'",
                      (json.dumps({"error": str(e)}, ensure_ascii=False), time.time(), jid))
        finally:
            finished.set()
            _local.jid = None
            with _RUNNING_LOCK:
                _RUNNING.discard(key)

    def heartbeat():
        while not finished.wait(HEARTBEAT_SECONDS):
            try:
                renew()
            except Exception:
                logging.exception('Failed to renew background job %s lease', jid)

    context = contextvars.copy_context()
    heartbeat_context = contextvars.copy_context()
    try:
        threading.Thread(target=lambda: heartbeat_context.run(heartbeat), daemon=True).start()
        threading.Thread(target=lambda: context.run(runner), daemon=True).start()
    except Exception:
        finished.set()
        with _RUNNING_LOCK:
            _RUNNING.discard(key)
        raise
    return jid


def _job_json(j):
    try:
        j["result"] = json.loads(j["result"]) if j["result"] else None
    except ValueError:
        pass
    return j


def _lease_active(job, now):
    lease = job.get('lease_until') or 0
    return _is_running(job['id']) or (lease > now if lease else (job['created_at'] or 0) > now - LEASE_SECONDS)


def _reconcile_job(j):
    """Expire only jobs without a local thread or a current shared lease."""
    if not j or j.get("state") != "running":
        return j
    now = time.time()
    if _lease_active(j, now):
        return j
    err_json = json.dumps({"error": ORPHAN_ERROR}, ensure_ascii=False)
    with store.tx() as db:
        fresh = db.execute("SELECT * FROM jobs WHERE id=?", (j["id"],)).fetchone()
        if not fresh:
            return None
        fresh = dict(fresh)
        if fresh["state"] != "running" or _lease_active(fresh, time.time()):
            return fresh
        db.execute("UPDATE jobs SET state='error', result=?, finished_at=? WHERE id=? AND state='running'",
                   (err_json, now, fresh["id"]))
        fresh["state"] = "error"
        fresh["result"] = err_json
        fresh["finished_at"] = now
        return fresh


def reconcile_stale_jobs():
    """Sweep orphaned 'running' jobs in the current team/project scope."""
    fixed = 0
    for r in store.rows("SELECT * FROM jobs WHERE state='running'"):
        updated = _reconcile_job(r)
        if updated and updated.get("state") == "error":
            fixed += 1
    return fixed


def get(jid):
    j = store.row("SELECT * FROM jobs WHERE id=?", (jid,))
    if not j:
        return None
    j = _reconcile_job(j)
    return _job_json(j) if j else None


@bp.get("/api/jobs/<int:jid>")
@member_required()
def job(jid):
    j = get(jid)
    if not j:
        return fail("作业不存在或已清理", 404, missing=True)
    return ok(job=j)


@bp.get("/api/jobs/<int:jid>/stream")
@member_required()
def job_stream(jid):
    """规划监看: 返回任务状态 + 阶段时间线 + 模型输出文本(从 offset 字符开始, 增量取)。"""
    j = get(jid)
    if not j:
        return fail("作业不存在或已清理", 404, missing=True)
    s = store.row("SELECT * FROM job_stream WHERE job_id=?", (jid,)) or {}
    try:
        off = max(0, int(request.args.get("offset", 0)))
    except ValueError:
        off = 0
    text = s.get("text") or ""
    part = text[off:]
    return ok(job=j, now=time.time(), stage=s.get("stage"), stages=json.loads(s.get("stages") or "[]"),
              model_calls=json.loads(s.get("model_calls") or "[]"),
              chars=s.get("chars") or 0, think_chars=s.get("think_chars") or 0, updated=s.get("updated"),
              offset=off, text=part, next=off + len(part))  # Python len 按码点算, 前端用 next 而不是 JS 的 length


@bp.get("/api/jobs/<int:jid>/events")
@member_required()
def job_sse(jid):
    """Phase 2: Server-Sent Events (SSE) real-time job progress stream."""
    j = get(jid)
    if not j:
        return fail("作业不存在或已清理", 404, missing=True)
    once = request.args.get("once") in ("1", "true")
    tid, pid = store.team_id(), store.project_id()

    def _gen():
        offset = 0
        deadline = time.monotonic() + 25.0
        with store.team_scope(tid), store.project_scope(pid):
            while True:
                cur = get(jid)
                if not cur:
                    yield f"event: end\ndata: {json.dumps({'missing': True}, ensure_ascii=False)}\n\n"
                    return
                s = store.row("SELECT * FROM job_stream WHERE job_id=?", (jid,)) or {}
                text = s.get("text") or ""
                chunk = text[offset:]
                offset += len(chunk)
                payload = {
                    "state": cur["state"],
                    "stage": s.get("stage") or "",
                    "stages": json.loads(s.get("stages") or "[]"),
                    "chars": s.get("chars") or 0,
                    "think_chars": s.get("think_chars") or 0,
                    "chunk": chunk,
                    "result": cur.get("result") if cur["state"] != "running" else None,
                }
                yield f"event: progress\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
                if cur["state"] != "running" or once or time.monotonic() >= deadline:
                    yield f"event: done\ndata: {json.dumps({'state': cur['state']}, ensure_ascii=False)}\n\n"
                    return
                time.sleep(0.5)

    return Response(
        stream_with_context(_gen()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@bp.get("/api/jobs/latest")
@member_required()
def job_latest():
    kinds = [k for k in request.args.get("kind", "plan,replan,dispatch").split(",") if k]
    marks = ",".join("?" * len(kinds))
    j = store.row(f"SELECT * FROM jobs WHERE kind IN ({marks}) ORDER BY id DESC LIMIT 1", kinds)
    if j:
        _reconcile_job(j)
    return ok(job_id=j["id"] if j else None)
