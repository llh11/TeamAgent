"""后台任务: 规划/部署/论文起草等长作业都可能超过 gunicorn 超时, 不能占用请求线程。

两种执行后端(TEAMAGENT_JOB_BACKEND=auto|thread|queue, auto = 配置了 TEAMAGENT_REDIS_URL 才用队列):
- thread: 与旧版一致, Hub 进程内 daemon 线程执行, 无需 Redis。适合单机/测试。
- queue : 作业以 (模块, 函数名, JSON 参数) 入 Redis(RQ), 由独立的 job_worker 进程执行, 与 Hub 进程数无关。
          作业存活只看数据库 jobs.lease_until(Worker 心跳续租), 不依赖任何进程内状态。

长任务(云端AI规划)通过 report() 上报阶段和模型实时输出, 前端“规划监看”据此显示过程。
/api/jobs/<id>/events 的 SSE 用 Redis Pub/Sub 唤醒(无 Redis 时用进程内条件变量), 不再每个连接 0.5 秒轮询库。"""
import base64
import contextlib
import contextvars
import importlib
import importlib.util
import json
import logging
import os
import re
import sys
import threading
import time

from flask import Blueprint, Response, request, stream_with_context

import store
from auth import fail, member_required, ok

bp = Blueprint("jobs", __name__)
log = logging.getLogger("teamagent.jobs")
_local = threading.local()
_RUNNING = set()
_RUNNING_LOCK = threading.Lock()
ORPHAN_ERROR = "服务重启或后台进程已退出，作业已中断，请重试"
MAX_TEXT = 80000  # 实时输出最多保留的字数
LEASE_SECONDS = 90
HEARTBEAT_SECONDS = 15
QUEUE_NAME = "teamagent-jobs"
QUEUE_WAIT_SECONDS = int(os.environ.get("TEAMAGENT_JOB_QUEUE_WAIT") or 600)  # 排队等 Worker 领取的最长时间
JOB_TIMEOUT_SECONDS = 3600
HUB_DIR = os.path.dirname(os.path.abspath(__file__))
# SSE: 单个连接最长存活、无事件时的保活间隔、兜底查库间隔(Redis 丢消息/Worker 在别的进程时靠它收敛)
SSE_LIFETIME = 25.0
SSE_KEEPALIVE = 10.0
SSE_RECHECK_REDIS = 5.0
SSE_RECHECK_LOCAL = 2.0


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
    _announce(jid)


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


def start_planning(kind, fn, *args, automatic=False, initial_goal=None, request_id=None):
    """Claim a single planning job for the project across both entry points."""
    now = time.time()
    with store.tx() as db:
        if initial_goal is not None:
            prior = store.get_cfg_in_tx(db, 'initial_plan_request', {})
            if prior.get('id') == request_id:
                return prior['job'], True
            if str(store.get_cfg_in_tx(db, 'brief') or '').strip():
                raise ValueError('项目目标已由其他操作保存，请刷新后发起规划')
            store.set_cfg_in_tx(db, 'brief', initial_goal)
        if automatic and db.execute('SELECT 1 FROM tasks LIMIT 1').fetchone():
            return None, False
        active = db.execute("SELECT id FROM jobs WHERE kind IN ('plan','replan') AND state='running' "
                            "AND (lease_until>? OR (COALESCE(lease_until,0)=0 AND created_at>?)) "   # 只按租约判断存活
                            "ORDER BY id DESC LIMIT 1", (now, now - LEASE_SECONDS)).fetchone()
        if active:
            if initial_goal is not None:
                store.set_cfg_in_tx(db, 'initial_plan_request', {'id': request_id, 'job': active[0]})
            return active[0], True
        db.execute("UPDATE jobs SET state='failed',finished_at=?,result=? WHERE kind IN ('plan','replan') AND state='running'",
                   (now, json.dumps({'error': '规划已超时，请重试'})))
        if automatic and db.execute("SELECT 1 FROM jobs WHERE kind IN ('plan','replan') AND created_at>? LIMIT 1",
                                    (now - 600,)).fetchone():
            return None, False
        jid = db.execute("INSERT INTO jobs(kind,state,created_at) VALUES(?,'running',?)", (kind, now)).lastrowid
        if initial_goal is not None:
            store.set_cfg_in_tx(db, 'initial_plan_request', {'id': request_id, 'job': jid})
    if automatic:
        store.event(None, 'plan', '没有任务，自动发起云端 AI 规划')
    return run_existing(jid, fn, *args), False


# ---------------------------------------------------------------- 后端选择与 Redis 连接

def redis_url():
    return (os.environ.get("TEAMAGENT_REDIS_URL") or "").strip()


def backend():
    """thread=进程内线程(默认单机), queue=Redis 队列 + 独立 Worker。auto 仅在配置了 Redis 地址时才用队列。"""
    mode = (os.environ.get("TEAMAGENT_JOB_BACKEND") or "auto").strip().lower()
    if mode in ("thread", "queue"):
        return mode
    return "queue" if redis_url() else "thread"


_redis_lock = threading.Lock()
_redis_state = {"pid": None, "url": None, "client": None}


def _connect_redis(url):
    import redis
    return redis.Redis.from_url(url, socket_connect_timeout=3, socket_timeout=10, health_check_interval=30)


def redis_client():
    """进程内共享的 Redis 客户端(连接池线程安全); 进程 fork 后自动重建, 避免子进程复用父进程的套接字。"""
    url = redis_url()
    if not url:
        raise RuntimeError("未配置 TEAMAGENT_REDIS_URL，无法使用作业队列")
    with _redis_lock:
        if _redis_state["client"] is None or _redis_state["url"] != url or _redis_state["pid"] != os.getpid():
            _redis_state.update(pid=os.getpid(), url=url, client=_connect_redis(url))
        return _redis_state["client"]


def reset_redis():
    with _redis_lock:
        _redis_state.update(pid=None, url=None, client=None)


def channel_name(jid, team=None, project=None):
    """Pub/Sub 频道包含团队与项目, 订阅方只能订到自己作用域内已核验存在的作业。"""
    return f"teamagent:job:{team or store.team_id()}:{project or store.project_id()}:{int(jid)}"


# ---------------------------------------------------------------- 进度推送(Redis Pub/Sub + 进程内唤醒)

_cond = threading.Condition()
_wake_seq = [0]
_publish_warned = [0.0]


def _wake():
    with _cond:
        _wake_seq[0] += 1
        _cond.notify_all()


def _publish(jid, event):
    """把一个进度/终态事件推给所有订阅该作业的 SSE 连接。失败只记日志, 不影响作业本身。"""
    _wake()
    if backend() != "queue":
        return
    try:
        redis_client().publish(channel_name(jid), json.dumps(event, ensure_ascii=False))
    except Exception as exc:  # noqa: BLE001
        now = time.monotonic()
        if now - _publish_warned[0] > 30:
            _publish_warned[0] = now
            log.warning("作业 #%s 进度事件发布失败(Redis): %s", jid, exc)


def _announce(jid):
    """report() 写库后调用: 把本次增量(文本偏移 + 阶段)推送出去, 订阅端无需再查库。"""
    text = _local.text
    prev = getattr(_local, "sent", 0)
    reset = len(text) < prev
    offset, chunk = (0, text) if reset else (prev, text[prev:])
    _local.sent = len(text)
    event = {"v": 1, "kind": "progress", "jid": jid, "state": "running", "stage": _local.stage or "",
             "stages": list(_local.log), "chars": len(text), "think_chars": _local.think,
             "offset": offset, "next": len(text), "chunk": chunk}
    if reset:
        event["reset"] = True
    _publish(jid, event)


def _announce_final(jid):
    """作业落库后读取真实终态(可能已被超时回收为 error)并推送, 订阅端据此结束连接。"""
    cur = store.row("SELECT state,result FROM jobs WHERE id=?", (jid,))
    if not cur:
        return
    try:
        result = json.loads(cur["result"]) if cur["result"] else None
    except ValueError:
        result = cur["result"]
    mine = getattr(_local, "jid", None) == jid  # 只有正在执行该作业的线程才持有它的文本增量, 其他线程(超时回收/入队失败)不带文本
    text = (getattr(_local, "text", "") or "") if mine else ""
    sent = getattr(_local, "sent", 0) if mine else 0
    _publish(jid, {"v": 1, "kind": "final", "jid": jid, "state": cur["state"], "result": result,
                   "stage": (getattr(_local, "stage", None) or "") if mine else "",
                   "stages": list(getattr(_local, "log", []) or []) if mine else [],
                   "chars": len(text), "think_chars": getattr(_local, "think", 0) if mine else 0,
                   "offset": sent, "next": len(text), "chunk": text[sent:]})


# ---------------------------------------------------------------- 作业执行(线程与 Worker 共用)

def execute_job(jid, fn, args):
    """在当前线程执行作业: 续租心跳 + 阶段/文本上报 + 结果落库。线程后端与队列 Worker 都走这里。"""
    _local.jid, _local.log, _local.stage, _local.text, _local.think, _local.calls = jid, [], None, "", 0, []
    _local.sent = 0
    finished = threading.Event()

    def renew():
        store.run("UPDATE jobs SET lease_until=? WHERE id=? AND state='running'", (time.time() + LEASE_SECONDS, jid))

    def heartbeat():
        while not finished.wait(HEARTBEAT_SECONDS):
            try:
                renew()
            except Exception:
                logging.exception('Failed to renew background job %s lease', jid)

    heartbeat_context = contextvars.copy_context()
    threading.Thread(target=lambda: heartbeat_context.run(heartbeat), daemon=True).start()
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
    except BaseException as e:  # noqa: BLE001 Worker 超时/被终止: 立即标记失败, 不等租约过期
        store.run("UPDATE jobs SET state='failed', result=?, finished_at=?,lease_until=0 WHERE id=? AND state='running'",
                  (json.dumps({"error": f"作业被中断: {type(e).__name__}"}, ensure_ascii=False), time.time(), jid))
        raise
    finally:
        finished.set()
        try:
            _announce_final(jid)
        except Exception:  # noqa: BLE001
            logging.exception('Failed to publish final event for job %s', jid)
        _local.jid = None


def _spawn_thread(jid, fn, args):
    key = _job_key(jid)
    with _RUNNING_LOCK:
        _RUNNING.add(key)

    import wallet
    payer = wallet.capture()   # 作业费用归提交人

    def runner():
        store._background.set(False)   # 作业由后台扫描启动时也算团队在使用，完成后能及时接上下一步
        try:
            with wallet.restored(payer):
                execute_job(jid, fn, args)
        finally:
            with _RUNNING_LOCK:
                _RUNNING.discard(key)

    context = contextvars.copy_context()
    try:
        threading.Thread(target=lambda: context.run(runner), daemon=True).start()
    except Exception:
        with _RUNNING_LOCK:
            _RUNNING.discard(key)
        raise


# ---------------------------------------------------------------- 队列后端: 载荷编码、入队、Worker 入口

_SCOPE_RE = {"team": re.compile(r"legacy|[a-f0-9]{32}"), "project": re.compile(r"default|[a-f0-9]{32}")}
_REF_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*")


def _args_default(value):
    if isinstance(value, (bytes, bytearray)):
        return {"__bytes__": base64.b64encode(bytes(value)).decode("ascii")}
    raise TypeError(f"作业参数不可序列化: {type(value).__name__}")


def _args_hook(obj):
    if len(obj) == 1 and "__bytes__" in obj:
        return base64.b64decode(obj["__bytes__"])
    return obj


def encode_args(args):
    return json.dumps(list(args), ensure_ascii=False, default=_args_default)


def decode_args(raw):
    return json.loads(raw, object_hook=_args_hook)


def _module_name(fn):
    mod = getattr(fn, "__module__", "") or ""
    if mod == "__main__":  # python app.py 直接启动时, 以文件名作为可导入的模块名
        path = getattr(sys.modules.get("__main__"), "__file__", "") or ""
        if os.path.dirname(os.path.realpath(path)) == os.path.realpath(HUB_DIR):
            return os.path.splitext(os.path.basename(path))[0]
    return mod


def _within_hub(module):
    path = getattr(module, "__file__", None)
    if not path:
        return False
    real, root = os.path.realpath(path), os.path.realpath(HUB_DIR)
    return real == root or real.startswith(root + os.sep)


def resolve_callable(module, qualname):
    """按 (模块, 函数名) 找到作业函数。只允许 Hub 自己目录下的模块, Redis 中的载荷不能指向任意可调用对象。"""
    if not _REF_RE.fullmatch(module or "") or not _REF_RE.fullmatch(qualname or ""):
        raise ValueError(f"作业函数引用无效: {module}.{qualname}")
    mod = importlib.import_module(module)
    if not _within_hub(mod):
        raise ValueError(f"作业函数不在 Hub 模块内: {module}")
    obj = mod
    for part in qualname.split("."):
        obj = getattr(obj, part)
    if not callable(obj):
        raise ValueError(f"作业入口不可调用: {module}.{qualname}")
    return obj


def _callable_spec(fn):
    """返回 (module, qualname); lambda/闭包/非 Hub 模块函数无法在另一个进程里重建, 返回 None。"""
    qualname = getattr(fn, "__qualname__", "") or ""
    module = _module_name(fn)
    if not module or not qualname or "<" in qualname:
        return None
    try:
        return (module, qualname) if resolve_callable(module, qualname) is fn else None
    except Exception:  # noqa: BLE001
        return None


def build_payload(jid, fn, args):
    spec = _callable_spec(fn)
    if spec is None:
        raise ValueError(f"{getattr(fn, '__qualname__', fn)} 不是可导入的 Hub 模块级函数")
    import wallet
    return json.dumps({"v": 1, "team": store.team_id(), "project": store.project_id(), "jid": int(jid),
                       "module": spec[0], "qualname": spec[1], "args": encode_args(args), "payer": wallet.capture()}, ensure_ascii=False)


def _queue():
    from rq import Queue
    from rq.serializers import JSONSerializer  # 不用 pickle: 队列里只有 JSON, 不会反序列化成任意对象
    return Queue(QUEUE_NAME, connection=redis_client(), serializer=JSONSerializer)


def _fail_job(jid, message):
    store.run("UPDATE jobs SET state='failed', result=?, finished_at=?, lease_until=0 WHERE id=? AND state='running'",
              (json.dumps({"error": message}, ensure_ascii=False), time.time(), jid))
    try:
        _announce_final(jid)
    except Exception:  # noqa: BLE001
        logging.exception('Failed to publish failure for job %s', jid)


def _enqueue(jid, payload):
    team, project = store.team_id(), store.project_id()
    _queue().enqueue(run_queued, payload, job_timeout=JOB_TIMEOUT_SECONDS, ttl=QUEUE_WAIT_SECONDS,
                     result_ttl=0, failure_ttl=86400, job_id=f"teamagent-{team}-{project}-{int(jid)}")
    # 排队期间不能被当成孤儿: 租约延长到“最长排队时间”, Worker 领取后改回短租约 + 心跳
    store.run("UPDATE jobs SET lease_until=? WHERE id=? AND state='running'", (time.time() + QUEUE_WAIT_SECONDS, jid))


def run_queued(payload):
    """RQ Worker 入口: 还原团队/项目作用域与参数, 领取作业(租约)后在本进程执行。"""
    d = json.loads(payload)
    team, project, jid = str(d.get("team") or ""), str(d.get("project") or ""), int(d["jid"])
    if not _SCOPE_RE["team"].fullmatch(team) or not _SCOPE_RE["project"].fullmatch(project):
        raise ValueError("作业载荷中的团队或项目标识无效")
    fn = resolve_callable(str(d["module"]), str(d["qualname"]))
    args = decode_args(d.get("args") or "[]")
    with store.team_scope(team), store.project_scope(project):
        if team != "legacy":
            import accounts
            if not accounts.team_alive(team):
                log.warning("作业 #%s 所属团队已不存在，跳过", jid)
                return {"skipped": "team_gone"}
        now = time.time()
        with store.tx() as db:
            claimed = db.execute("UPDATE jobs SET lease_until=? WHERE id=? AND state='running'",
                                 (now + LEASE_SECONDS, jid)).rowcount
        if claimed != 1:  # 已被回收为超时/已结束: 不再重复执行
            log.warning("作业 #%s 已不是运行中，Worker 放弃执行", jid)
            return {"skipped": "not_running"}
        import wallet
        with wallet.restored(d.get("payer")):   # 作业费用归提交人
            execute_job(jid, fn, args)
    return {"jid": jid}


def run_existing(jid, fn, *args):
    """执行一个已经登记好的 jobs 记录(调用方负责 INSERT, 好让“检查+占位”放进同一个事务)。
    队列后端: 入 Redis 由 Worker 执行, 入队失败直接把作业标为失败; 函数不可导入时才用进程内线程。"""
    store.run("UPDATE jobs SET lease_until=? WHERE id=? AND state='running'", (time.time() + LEASE_SECONDS, jid))
    payload = None
    if backend() == "queue":
        try:
            payload = build_payload(jid, fn, args)
        except (ValueError, TypeError) as exc:
            log.warning("作业 #%s 无法入队(%s)，改在进程内线程执行", jid, exc)
    if payload is not None:
        try:
            _enqueue(jid, payload)
        except Exception as exc:  # noqa: BLE001 Redis 不可达/拒绝: 明确失败, 不静默降级
            log.error("作业 #%s 入队失败: %s", jid, exc)
            _fail_job(jid, f"无法提交到作业队列（Redis 不可用或未配置）：{exc}")
        return jid
    _spawn_thread(jid, fn, args)
    return jid


def _job_json(j):
    try:
        j["result"] = json.loads(j["result"]) if j["result"] else None
    except ValueError:
        pass
    return j


def _lease_active(job, now):
    """存活只看数据库租约(Worker/线程心跳续租)。进程内集合仅作线程后端的快速判断, 队列后端不依赖它。"""
    lease = job.get('lease_until') or 0
    local = backend() == 'thread' and _is_running(job['id'])
    return local or (lease > now if lease else (job['created_at'] or 0) > now - LEASE_SECONDS)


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
        db.execute("UPDATE jobs SET state='failed', result=?, finished_at=?, lease_until=0 WHERE id=? AND state='running'",
                   (err_json, now, fresh["id"]))
        fresh["state"] = "failed"
        fresh["lease_until"] = 0
        fresh["result"] = err_json
        fresh["finished_at"] = now
    try:
        _announce_final(fresh["id"])
    except Exception:  # noqa: BLE001
        logging.exception('Failed to publish orphan event for job %s', fresh["id"])
    return fresh


def reconcile_stale_jobs():
    """Sweep orphaned 'running' jobs in the current team/project scope."""
    fixed = 0
    for r in store.rows("SELECT * FROM jobs WHERE state='running'"):
        updated = _reconcile_job(r)
        if updated and updated.get("state") == "failed" and updated.get("result") and ORPHAN_ERROR in str(updated.get("result")):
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


def _sse(event, data, eid=None):
    head = f"id: {eid}\n" if eid is not None else ""
    return f"{head}event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _progress_payload(state, stage, stages, chars, think, chunk, result, reset=False):
    out = {"state": state, "stage": stage or "", "stages": stages or [], "chars": chars or 0,
           "think_chars": think or 0, "chunk": chunk, "result": result if state != "running" else None}
    if reset:
        out["reset"] = True
    return out


def _db_frames(jid, pos):
    """从数据库取一份完整快照: 首包、断线重连、丢消息后的兜底。返回 (frames, new_pos, state) 或 None(作业已消失)。"""
    cur = get(jid)
    if not cur:
        return None
    s = store.row("SELECT * FROM job_stream WHERE job_id=?", (jid,)) or {}
    text = s.get("text") or ""
    reset = pos > len(text)  # 文本被重置(重试/新阶段)
    start = 0 if reset else pos
    payload = _progress_payload(cur["state"], s.get("stage"), json.loads(s.get("stages") or "[]"), s.get("chars"),
                                s.get("think_chars"), text[start:], cur.get("result"), reset)
    return [_sse("progress", payload, len(text))], len(text), cur["state"]


def _event_frames(ev, pos):
    """把一条 Pub/Sub 事件换算成 SSE 帧, 不查库。文本不连续(漏了消息)时返回 None, 由调用方查库补齐。"""
    off, nxt = int(ev.get("offset") or 0), int(ev.get("next") or 0)
    if ev.get("reset"):
        pos = 0
    if off > pos:
        return None
    chunk = (ev.get("chunk") or "")[pos - off:] if pos <= nxt else ""
    new_pos = max(pos, nxt)
    payload = _progress_payload(ev.get("state") or "running", ev.get("stage"), ev.get("stages"), ev.get("chars"),
                                ev.get("think_chars"), chunk, ev.get("result"), bool(ev.get("reset")))
    return [_sse("progress", payload, new_pos)], new_pos, payload["state"]


def _subscribe(tid, pid, jid):
    """订阅该作业的 Pub/Sub 频道。只在已核验作业属于当前团队/项目后调用; Redis 不可用时返回 None 降级为库内唤醒。"""
    if backend() != "queue":
        return None
    try:
        sub = redis_client().pubsub(ignore_subscribe_messages=True)
        sub.subscribe(channel_name(jid, tid, pid))
        return sub
    except Exception as exc:  # noqa: BLE001
        log.warning("作业 #%s 订阅进度频道失败，SSE 降级为库内轮询: %s", jid, exc)
        return None


@bp.get("/api/jobs/<int:jid>/events")
@member_required()
def job_sse(jid):
    """Server-Sent Events: 作业进度推送。连接只在等待事件时阻塞(Redis get_message 超时 / 条件变量等待),
    不再 sleep 轮询库; 事件自带文本增量, 正常情况下除首包外不查库。支持 ?offset= 与 Last-Event-ID 断线续传。"""
    if not get(jid):  # 在当前团队/项目作用域内确认作业存在, 之后才允许订阅频道
        return fail("作业不存在或已清理", 404, missing=True)
    once = request.args.get("once") in ("1", "true")
    tid, pid = store.team_id(), store.project_id()
    try:
        start = max(0, int(request.args.get("offset") or request.headers.get("Last-Event-ID") or 0))
    except ValueError:
        start = 0

    def _gen():
        pos = start
        started = last_out = last_db = time.monotonic()
        with store.team_scope(tid), store.project_scope(pid):
            sub = None if once else _subscribe(tid, pid, jid)  # 先订阅再取快照, 中间不会漏事件
            try:
                with _cond:
                    seen = _wake_seq[0]
                snap = _db_frames(jid, pos)
                if snap is None:
                    yield _sse("end", {"missing": True})
                    return
                frames, pos, state = snap
                yield from frames
                if state != "running" or once:
                    yield _sse("done", {"state": state})
                    return
                while True:
                    now = time.monotonic()
                    left = started + SSE_LIFETIME - now
                    if left <= 0:
                        yield _sse("done", {"state": state})
                        return
                    recheck = SSE_RECHECK_REDIS if sub is not None else SSE_RECHECK_LOCAL
                    wait = max(0.05, min(left, last_out + SSE_KEEPALIVE - now, last_db + recheck - now))
                    need_db = False
                    if sub is not None:
                        try:
                            msg = sub.get_message(timeout=wait)
                        except Exception as exc:  # noqa: BLE001 Redis 中途断开: 退回库内唤醒
                            log.warning("作业 #%s 进度订阅中断: %s", jid, exc)
                            try:
                                sub.close()
                            except Exception:  # noqa: BLE001
                                pass
                            sub, msg = None, None
                            need_db = True
                        if msg and msg.get("type") == "message":
                            try:
                                got = _event_frames(json.loads(msg["data"]), pos)
                            except (ValueError, TypeError):
                                got = None
                            if got is None:
                                need_db = True
                            else:
                                frames, pos, state = got
                                last_out = time.monotonic()
                                yield from frames
                                if state != "running":
                                    yield _sse("done", {"state": state})
                                    return
                    else:
                        with _cond:
                            if _wake_seq[0] == seen:
                                _cond.wait(wait)
                            woke = _wake_seq[0] != seen
                            seen = _wake_seq[0]
                        need_db = woke
                    if need_db or time.monotonic() - last_db >= recheck:
                        last_db = time.monotonic()
                        snap = _db_frames(jid, pos)
                        if snap is None:
                            yield _sse("end", {"missing": True})
                            return
                        frames, new_pos, state = snap
                        if new_pos != pos or state != "running":
                            pos = new_pos
                            last_out = time.monotonic()
                            yield from frames
                        if state != "running":
                            yield _sse("done", {"state": state})
                            return
                    if time.monotonic() - last_out >= SSE_KEEPALIVE:
                        last_out = time.monotonic()
                        yield ": keepalive\n\n"
            finally:
                if sub is not None:
                    try:
                        sub.close()
                    except Exception:  # noqa: BLE001
                        pass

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
