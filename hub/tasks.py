"""成员、任务、进度、事件流。云端AI(planner)产出任务, 成员客户端领取/汇报。"""
import json
import time
from contextlib import closing

from flask import Blueprint, g, request

import budget
import scheduling
import store
import timing
from auth import fail, member_required, new_token, ok

bp = Blueprint("tasks", __name__)
STATUSES = ("todo", "doing", "review", "done", "blocked")
MAX_ATTEMPTS = 20       # 受阻自动重试的上限, 超过后需要管理员介入


def cooldown(attempts):
    """受阻后等多久再自动重试: 45s, 90s, 180s, 360s, 之后每 10 分钟一次。"""
    return min(600, 45 * 2 ** max(0, attempts - 1))


def _task(t):
    for k in ("deps", "owns", "hard_deps", "contract_used"):
        if k not in t:
            continue
        try:
            t[k] = json.loads(t[k] or "[]")
        except ValueError:
            t[k] = []
    return t


STUB_AFTER = 2          # 上游受阻达到这个尝试次数后, 下游可以用桩数据先开工, 不再干等
STEAL_AFTER = 15 * 60   # 负责人离线(或从没装过本地端)超过这么久, 空闲的队友可以接手他的任务


def all_tasks(db=None, now=None):
    select = db.execute if db is not None else store.rows
    tasks = [_task(dict(t)) for t in select("SELECT * FROM tasks WHERE status!='cancelled' ORDER BY priority, id")]
    if any(t.get("wait_human") not in (None, "", "[]") for t in tasks):
        import paper_work
        waits = paper_work.human_waits(db=db)
        for t in tasks:
            t["waiting_human"] = waits.get(t["id"], [])
    import humans
    gate_waits = humans.gate_waits('agent', tasks, db)
    for t in tasks:
        if gates := gate_waits.get(t['id']):
            t['gate_wait'] = gates
            t['waiting_human'] = list(dict.fromkeys([*(t.get('waiting_human') or []), *gates]))
    import orchestration
    return orchestration.annotate(tasks, db, now)


def dep_soft_ok(d):
    """上游没完成但不应再阻塞下游: 已提交待审, 或反复受阻(下游改用桩数据先做)。"""
    return d["status"] == "review" or (d["status"] == "blocked" and (d.get("attempts") or 0) >= STUB_AFTER)


def stub_deps(t, by_id):
    ok_by_contract = set(t.get("contract_ok") or ())
    hard = {str(d) for d in t.get('hard_deps') or ()}
    return [d for d in t.get("deps_eff", t["deps"]) if d in by_id and by_id[d]["status"] != "done" and dep_soft_ok(by_id[d])
            and d not in ok_by_contract and str(d) not in hard]


def deps_done(t, by_id):
    """依赖都已满足: 上游完成、可用桩先行(待审/反复受阻), 或上游的前提约定已生效。等待中的人员任务同理。"""
    covered = set(t.get("contract_human") or ())
    if any(h not in covered for h in t.get("waiting_human") or ()):
        return False
    ok_by_contract = set(t.get("contract_ok") or ())
    hard = {str(d) for d in t.get('hard_deps') or ()}
    return all(d in by_id and (by_id[d]["status"] == "done" or
               (str(d) not in hard and (dep_soft_ok(by_id[d]) or d in ok_by_contract)))
               for d in t["deps"])


def eligibility(t, by_id, now):
    if cloud_drafting(t):
        return '云端 AI 正在起草本章'
    if t['status'] == 'cancelled':
        return '任务已取消'
    if t['status'] in ('done', 'review'):
        return '任务已完成或待验收'
    cstate = t.get('confirm_state') or 'auto'
    if cstate == 'pending':
        return '等待负责人确认分工并补充经验指导'
    if cstate == 'declined':
        return '负责人已退回该分工，请管理员改派'
    if problem := scheduling.start_problem(t, now):
        return problem
    if t.get('gate_wait'):
        return '请等待人工前置事项审核通过或取消'
    if not t.get('started_at') and not deps_done(t, by_id):
        return '请等待上游交付或前提约定生效'
    if t['status'] == 'blocked':
        attempts = t.get('attempts') or 0
        if attempts >= MAX_ATTEMPTS:
            return '任务已达到重试上限，请管理员重新分配'
        if now - (t.get('blocked_at') or 0) < cooldown(attempts or 1):
            return '任务仍在重试冷却期'
    return None


def paper_execution_problem(t, db, now):
    papers = list(db.execute('SELECT p.status,p.proposal_claim,p.ai_policy,l.category,'
                             "s.mode,s.id AS section_id FROM paper_links l JOIN papers p ON p.id=l.paper_id "
                             "LEFT JOIN paper_sections s ON s.id=json_extract(l.sections,'$[0]') "
                             "WHERE l.kind='agent' AND l.ref_id=?", (t['id'],)))
    if any(p['status'] != 'active' for p in papers):
        return '论文已归档，恢复后可继续执行'
    for paper in papers:
        if paper['category'] != 'writing':
            continue
        if paper['mode'] != 'ai' or not json.loads(paper['ai_policy'] or '{}').get('draft', True):
            return '本章的写作方式或论文设置已关闭 AI 起草'
        if t['status'] != 'doing':
            if paper['proposal_claim'] > now - 960:
                return '论文正在应用写作方案'
            if db.execute("SELECT 1 FROM paper_suggestions WHERE section_id=? AND kind='draft' AND state='running' AND created>?",
                          (paper['section_id'], now - 960)).fetchone():
                return '云端 AI 正在起草本章'
    return None


def _start_problem(t, db, by_id=None, now=None):
    now = time.time() if now is None else now
    if by_id is None:
        by_id = {task['id']: task for task in all_tasks(db, now)}
    problem = eligibility(by_id[t['id']], by_id, now)
    if problem:
        return problem
    return paper_execution_problem(t, db, now)


def requested_executor():
    return request.headers.get('X-Agent-Node', '')[:64], request.headers.get('X-Task-Run', '')[:64]


def _lease_executor_live(db, member, node, now, run=''):
    if store.executor_live(db, member, node, now, run):
        return True
    row = db.execute(
        "SELECT COALESCE(s.run,'') AS run FROM agent_runtime r LEFT JOIN executor_sessions s "
        "ON s.member_id=r.member_id AND s.node=r.node "
        "WHERE r.member_id=? AND r.node=? AND r.state='draining' AND r.seen>? "
        "AND NOT EXISTS (SELECT 1 FROM executor_controls c WHERE c.member_id=r.member_id "
        "AND c.node IN (r.node,'') AND c.paused=1)",
        (member, node, now - store.EXECUTOR_TTL)).fetchone()
    return bool(row and row['run'] == run)


def execution_matches(db, task, now):
    """Fence on the current member, device and run for tasks claimed by an executor."""
    if task['status'] == 'cancelled':
        return False
    node, run = requested_executor()
    lease = db.execute('SELECT * FROM task_leases WHERE task_id=?', (task['id'],)).fetchone()
    if not lease:
        return not run
    return (task['status'] == 'doing' and task['assignee'] == lease['member_id'] and
            node == lease['node'] and run == lease['run'] and
            _lease_executor_live(db, lease['member_id'], node, now, run))


def paths_overlap(a, b):
    if not a or not b:
        return True
    left = [path.replace(chr(92), '/').rstrip('/').casefold() for path in a]
    right = [path.replace(chr(92), '/').rstrip('/').casefold() for path in b]
    return any(x == y or x.startswith(y + '/') or y.startswith(x + '/') for x in left for y in right)


def running_conflict(task, tasks, db=None, now=None):
    clashes = [other for other in tasks if other['id'] != task['id'] and
               other['status'] == 'doing' and not cloud_drafting(other) and
               paths_overlap(task['owns'], other['owns'])]
    if not clashes:
        return None
    if task['status'] != 'doing':
        return clashes[0]['id']

    def rank(candidate):
        if db is not None:
            lease = db.execute('SELECT * FROM task_leases WHERE task_id=?', (candidate['id'],)).fetchone()
            if lease and store.executor_live(db, lease['member_id'], lease['node'], now, lease['run']):
                return 0, candidate['id']
        return 1, candidate['id']

    # If an older release left overlapping work in progress, let one existing writer finish.
    first = min([task, *clashes], key=rank)
    return first['id'] if first['id'] != task['id'] else None


def cloud_drafting(t):
    return t.get('cloud_draft') is not None and t['status'] == 'doing' and t['started_at'] is None


def _last_activity():
    """每个任务最近一次“有动静”的时间: 进度/开始/完成事件、本地日志、代码提交里最晚的一个。"""
    out = {}
    for sql in ("SELECT task_id, MAX(ts) ts FROM events WHERE task_id IS NOT NULL GROUP BY task_id",
                "SELECT task_id, MAX(ts) ts FROM messages WHERE task_id IS NOT NULL AND kind='log' GROUP BY task_id",
                "SELECT task_id, MAX(updated_at) ts FROM files WHERE task_id IS NOT NULL GROUP BY task_id"):
        for r in store.rows(sql):
            if r["ts"] and r["ts"] > out.get(r["task_id"], 0):
                out[r["task_id"]] = r["ts"]
    return out


def overview():
    cfg = store.conf()
    tasks = all_tasks()
    by_id = {t["id"]: t for t in tasks}
    members = store.rows("SELECT id,name,role,skills,COALESCE(ai_experience,'') AS ai_experience,COALESCE(ai_endpoint,'') AS ai_endpoint,last_seen,activity FROM members WHERE role IN ('admin','member')")
    now = time.time()
    pres = {p["member_id"]: p for p in store.rows("SELECT * FROM presence")}
    executors = store.executor_status(now=now)
    import projects
    active=projects.current()['state']=='active'
    for m in members:
        m["web_online"] = now - (m["last_seen"] or 0) < 45      # 看板网页开着
        p = pres.get(m["id"])
        age = now - p["seen"] if p else None
        # Device presence is separate from the executor's 60-second lease.
        m["agent"] = {"state": "never" if not p else "online" if age < 90 else "recent" if age < 300 else "offline",
                      "age": round(age) if age is not None else None,
                      "host": p["host"] if p else "", "ver": p["ver"] if p else "",
                      "mode": p["mode"] if p else ""}
        m['device_online'] = bool(p and age < 90)
        runtime = executors.get(m['id'], {})
        if not active:runtime=dict(runtime,online=False,state='paused')
        if projects.control(m['id'],'') and projects.control(m['id'],'')['paused']:runtime=dict(runtime,online=False,state='paused')
        m['agent'].update(state='online' if runtime.get('online') else runtime.get('state','stopped'),
                          accepting=bool(runtime.get('online')), device_online=m['device_online'],
                          age=round(now-runtime['seen']) if runtime.get('seen') else None)
        m["online"] = bool(runtime.get('online'))
        m["last_seen"] = None  # 不对外暴露原始时间戳
    # 时间感知: 用本项目已完成任务的实际/估算比校准工时, 进度按校准后的分钟加权(而不是模型随口估的数字)
    cal = timing.calibration(tasks)
    act = _last_activity()
    load = {}
    import orchestration
    flows = orchestration.flow_index(tasks)  # 串行/并行/按约定先行、批次与关键路径
    for t in tasks:
        t["cal_min"] = round(max(timing.FLOOR_MIN, (t["est_min"] or 30) * cal["ratio"]), 1)
        t["updated_at"] = act.get(t["id"])
        t["flow"] = flows.get(t["id"])
        if t["status"] != "done":
            load[t["assignee"]] = load.get(t["assignee"], 0.0) + timing.task_minutes(t, cal["ratio"])
    for m in members:
        m["load_min"] = round(load.get(m["id"], 0.0), 1)
        m["running"] = sum(1 for t in tasks if t["assignee"] == m["id"] and t["status"] == "doing")
    total = sum(t["cal_min"] for t in tasks) or 1
    done = sum(t["cal_min"] * (1.0 if t["status"] == "done" else t["progress"] / 100.0) for t in tasks)
    start, deadline = cfg["start_ts"], cfg.get("deadline_ts")
    if deadline:  # 设了截止时间: 以它为准, 总时长 = 开始到截止(没开始计时则从现在算)
        begin = start or now
        duration = max(1.0, (deadline - begin) / 60)
        remaining = (deadline - now) / 60
        elapsed = max(0.0, (now - begin) / 60)
        started = True
    else:
        duration = cfg["duration_min"]
        elapsed = (now - start) / 60 if start else 0
        remaining = duration - elapsed if start else duration
        started = bool(start)
    online_ids = [m["id"] for m in members if m["online"]]
    fc = timing.forecast(tasks, online_ids, ratio=cal["ratio"]) if tasks else {"remaining_min": 0.0, "per_member": {}, "critical": [], "ratio": cal["ratio"]}
    # Align forecast.critical with orchestration flow critical markers so /api/overview is self-consistent
    flow_crit = [t["id"] for t in tasks if (t.get("flow") or {}).get("critical")]
    if flow_crit:
        fc["critical"] = flow_crit
    fc["eta_ts"] = now + fc["remaining_min"] * 60
    fair = timing.fairness(tasks, [m["id"] for m in members])
    dsp = {"last_ts": cfg.get("dispatch_ts"), "last_note": cfg.get("dispatch_note") or "", "auto": True}
    return {"project": cfg["project_name"], "brief": cfg["brief"], "track": cfg["track"],
            "calibration": cal, "forecast": fc, "fairness": fair, "dispatch": dsp,
            "duration_min": round(duration, 1), "elapsed_min": round(elapsed, 1),
            "remaining_min": round(remaining, 1), "deadline_ts": deadline,
            "ends_at": deadline or (start + duration * 60 if start else None),
            "percent": round(done / total * 100, 1), "tasks": tasks, "members": members,
            "started": started, "start_ts": start, "server_ts": now,
              "ready": [t["id"] for t in tasks if t["status"] == "todo" and not eligibility(t, by_id, now)
                        and not running_conflict(t, tasks)],
            "repo_rev": cfg["repo_rev"], "architecture": cfg["architecture"],
            "deploy_site": cfg["deploy_site"],
            "require_owner_confirm": bool(cfg.get("require_owner_confirm")),
            "pending_confirm": sum(1 for t in tasks if t.get("confirm_state") == "pending" and t["status"] != "done")}


@bp.get("/api/overview")
@member_required()
def overview_get():
    import projects
    return ok(overview=overview(), me=dict({k: g.me[k] for k in ("id", "name", "role")},owner=g.me['id']==projects.owner_id()), team_id=store.team_id(),project_id=store.project_id(),project_state=projects.current())


@bp.get("/api/events")
@member_required()
def events():
    try:
        since = int(request.args.get("since", 0))
    except (TypeError, ValueError):
        return fail("since 必须是整数")
    ev = store.rows("SELECT e.*, m.name AS member FROM events e LEFT JOIN members m ON m.id=e.member_id "
                    "WHERE e.id>? ORDER BY e.id DESC LIMIT 80", (since,))
    return ok(events=ev)


@bp.post("/api/agent/ping")
@member_required()
def agent_ping():
    """本地端(teamctl)心跳。只有这个接口会刷新“本地端在线”, 网页轮询不会。
    mode: daemon=常驻守护 / cli=一次性命令。"""
    d = request.get_json(silent=True) or {}
    now = time.time()
    store.run("INSERT INTO presence(member_id,seen,host,ver,workdir,mode) VALUES(?,?,?,?,?,?) "
              "ON CONFLICT(member_id) DO UPDATE SET seen=excluded.seen, host=excluded.host, ver=excluded.ver, "
              "workdir=excluded.workdir, mode=excluded.mode",
              (g.me["id"], now, str(d.get("host", ""))[:60], str(d.get("ver", ""))[:20],
               str(d.get("workdir", ""))[:200], str(d.get('mode','cli'))[:20]))
    if d.get('mode') == 'executor' and (type(d.get('accepting')) is bool or d.get('draining') is True or d.get('state') == 'draining'):
        node = str(d.get('node') or 'legacy-executor')[:64]
        draining = bool(d.get('draining')) or d.get('state') == 'draining'
        accepting = False if draining else bool(d.get('accepting'))
        state = 'draining' if draining else ('ready' if accepting else 'stopped')
        _, run = requested_executor()
        with store.tx() as db:
            if not accepting:
                session = db.execute('SELECT run FROM executor_sessions WHERE member_id=? AND node=?',
                                     (g.me['id'], node)).fetchone()
                if session and session['run'] != run:
                    return ok(server_ts=now, paused=True, project_id=store.project_id())
            db.execute('INSERT INTO agent_runtime VALUES(?,?,?,?,?) ON CONFLICT(member_id,node) DO UPDATE SET '
                       'seen=excluded.seen,accepting=excluded.accepting,state=excluded.state',
                       (g.me['id'], node, now, int(accepting), state))
            db.execute('INSERT INTO executor_sessions VALUES(?,?,?) ON CONFLICT(member_id,node) DO UPDATE SET run=excluded.run',
                       (g.me['id'], node, run))
    if d.get("activity"):
        store.run("UPDATE members SET activity=? WHERE id=?", (str(d["activity"])[:120], g.me["id"]))
    import recovery
    recovery.run_once(force=d.get('mode') == 'executor')
    import projects
    return ok(server_ts=now,paused=not projects.execution_allowed(g.me['id'],str(d.get('node') or 'legacy-executor')[:64]),project_id=store.project_id())


@bp.post("/api/me/activity")
@member_required()
def heartbeat():
    d = request.get_json(silent=True) or {}
    store.run("UPDATE members SET activity=? WHERE id=?", (str(d.get("activity", ""))[:120], g.me["id"]))
    return ok()


@bp.get("/api/tasks/next")
@member_required()
def next_task():
    import projects
    if not projects.execution_allowed(g.me['id']):
        return ok(task=None, waiting_on=[], paused=True)
    now = time.time()
    with closing(store.conn()) as db:
        tasks = all_tasks(db, now)
        by_id = {t['id']: t for t in tasks}
        mine = [t for t in tasks if t['assignee'] == g.me['id']]
        ready = [t for t in mine if not claim_problem(t, db, by_id, now)]
    for status in ('doing', 'todo', 'blocked'):
        for t in ready:
            if t['status'] == status:
                return ok(task=t, resumed=status == 'doing', retry=status == 'blocked')
    waiting = [t['id'] for t in mine if t['status'] == 'todo']
    return ok(task=None, waiting_on=waiting)


def maybe_auto_plan():
    import jobs
    import planner
    import projects
    cfg = store.conf()
    if cfg['brief'] and cfg['relay_url'] and not projects.is_research():
        jobs.start_planning('plan', planner.do_plan, automatic=True)


def _owner_offline(mid, pres, cfg, now):
    seen = pres.get(mid)
    if seen is None:  # 从没装过本地端: 项目开始 STEAL_AFTER 之后才算缺席, 避免开局抢活
        return bool(cfg["start_ts"]) and now - cfg["start_ts"] > STEAL_AFTER
    return now - seen > STEAL_AFTER


def _active_presence(db=None, now=None):
    """只把真正可接单的执行器视为近期在线；已暂停或停止接单的执行器不刷新在线时间戳。"""
    now = time.time() if now is None else now
    out = {}
    for mid, r in store.executor_status(db, now=now).items():
        if r.get("online") or r.get("state") not in ("stopped", "paused"):
            out[mid] = r["seen"]
    return out


def takeover_candidates(me_id, tasks, by_id, now):
    """Find portable work held by a long-offline owner."""
    cfg = store.conf()
    pres = _active_presence(now=now)
    with closing(store.conn()) as db:
        node, run = requested_executor() if request else ('', '')
        if node:
            online = store.executor_live(db, me_id, node, now, run)
        else:
            online = store.executor_status(db, now).get(me_id, {}).get('online', False)
        if not online:
            return []
        return [t for t in tasks if t['assignee'] not in (None, me_id) and
                not t.get('assignment_locked') and not scheduling.held(t) and
                _owner_offline(t['assignee'], pres, cfg, now) and
                not claim_problem(t, db, by_id, now)]


def claim_problem(task, db, by_id, now, *, starting=False):
    if problem := _start_problem(task, db, by_id, now):
        return problem
    node, run = requested_executor() if request else ('', '')
    lease = db.execute('SELECT * FROM task_leases WHERE task_id=?', (task['id'],)).fetchone()
    if lease and task['status'] == 'doing' and _lease_executor_live(db, lease['member_id'], lease['node'], now, lease['run']):
        if (node, run) != (lease['node'], lease['run']):
            return '任务正在另一台设备执行'
    if starting and (not node or not store.executor_live(db, g.me['id'], node, now, run)):
        return '当前设备的 Agent 心跳已失效'
    if clash := running_conflict(task, by_id.values(), db, now):
        return f'任务 #{clash} 正在写入重叠目录'
    return None


@bp.get("/api/tasks/ready")
@member_required()
def ready_tasks():
    """本地AI自动模式用: 返回分配给我、现在就能做的全部任务, 可并行开发。
    包含: 进行中(续做) + 依赖已满足的待办 + 冷却结束的受阻任务(retry=True, 自动重试)。
    blocked=仍在冷却的受阻任务及剩余秒数, blocked_final=重试次数用尽需要人工处理的任务。"""
    import projects
    project=projects.current()
    if not projects.execution_allowed(g.me['id']):
        return ok(tasks=[],slots=0,paused=True,project_id=store.project_id(),project=project,all_done=False)
    maybe_auto_plan()
    import dispatch  # 延迟导入: dispatch 依赖本模块
    import recovery
    recovery.run_once()
    dispatch.maybe_auto_balance()
    now = time.time()
    with closing(store.conn()) as db:
        tasks = all_tasks(db, now)
        by_id = {t['id']: t for t in tasks}
        mine = [t for t in tasks if t['assignee'] == g.me['id']]
        ready, cooling, final = [], {}, []
        for t in mine:
            if t['status'] == 'blocked':
                wait = cooldown(t['attempts'] or 1) - (now - (t['blocked_at'] or 0))
                if (t['attempts'] or 0) >= MAX_ATTEMPTS:
                    final.append(t['id'])
                elif wait > 0:
                    cooling[str(t['id'])] = int(wait) + 1
            if not claim_problem(t, db, by_id, now):
                t['retry'] = t['status'] == 'blocked'
                ready.append(t)
    stolen = []
    if not ready:  # 自己手上没活了(或活都在冷却): 看看有没有负责人长期不在的任务可以接手
        stolen = takeover_candidates(g.me["id"], tasks, by_id, now)[:1]
        for t in stolen:
            t["steal"] = True
        ready += stolen
    for t in ready:
        t.setdefault("retry", False)
        t["stub_deps"] = stub_deps(t, by_id)
        t["dep_owns"] = sorted({o for d in t.get("deps_eff", t["deps"]) for o in by_id.get(d, {}).get("owns", [])})
    if len(ready) > 1:
        # 执行器按顺序取前 slots 个: 续做的优先, 再按关键路径与富余时间, 让最影响整体完成时间的任务先开工
        import orchestration
        flows = orchestration.flow_index(tasks)
        ready.sort(key=lambda t: (t["status"] != "doing", not (flows.get(t["id"]) or {}).get("critical"),
                                  (flows.get(t["id"]) or {}).get("slack") or 0.0, t.get("priority") or 5, t["id"]))
    live = [t for t in mine if t["status"] != "done"]
    cfg = store.conf()
    remaining = (cfg["deadline_ts"] - now) / 60 if cfg.get("deadline_ts") else (
        cfg["duration_min"] - (now - cfg["start_ts"]) / 60 if cfg.get("start_ts") else cfg["duration_min"])
    online_n = max(1, sum(r['online'] for r in store.executor_status(now=now).values()))
    ratio = timing.calibration(tasks)["ratio"]
    team_ready = sum(1 for t in tasks if not eligibility(t, by_id, now) and not running_conflict(t, tasks))
    slots = max(1, min(3, -(-team_ready // online_n)))  # 全队可做的活 / 在线人数, 向上取整: 活多就多开并行, 活少就别一个人包圆
    for t in ready:
        t['project_id']=store.project_id()
        t['project_instructions']=project.get('instructions','') if project else ''
        t["cal_min"] = round(max(timing.FLOOR_MIN, (t["est_min"] or 30) * ratio), 1)
    return ok(tasks=ready, architecture=cfg["architecture"], remaining_min=round(remaining, 1), now_ts=now, slots=slots,
              all_done=bool(mine) and not live,
              waiting=[t["id"] for t in mine if t["status"] == "todo" and t not in ready],
              cooling=cooling, blocked=[int(k) for k in cooling], blocked_final=final, total=len(mine))


@bp.post("/api/tasks/<int:tid>/start")
@member_required()
def start_task(tid):
    review = (request.get_json(silent=True) or {}).get('independent_review') is True
    now = time.time()
    node, run = requested_executor()
    me = g.me['id']
    with store.tx() as db:
        tasks = {t['id']: t for t in all_tasks(db, now)}
        t = tasks.get(tid)
        if not t:
            if db.execute("SELECT 1 FROM tasks WHERE id=? AND status='cancelled'", (tid,)).fetchone():
                return fail('任务已取消', 409)
            return fail('任务不存在', 404)
        old_owner = t['assignee']
        need_takeover = old_owner != me
        if need_takeover:
            pres = _active_presence(db, now=now)
            online = store.executor_live(db, me, node, now, run) if node else (
                store.executor_status(db, now).get(me, {}).get('online', False))
            can_steal = (online and not t.get('assignment_locked') and not scheduling.held(t) and
                         old_owner is not None and _owner_offline(old_owner, pres, store.conf(), now))
            if not can_steal:
                return fail('任务已分配给其他成员，请停止执行', 403)
        if problem := claim_problem(t, db, tasks, now, starting=bool(node or run)):
            return fail(problem, 409)
        if need_takeover:
            db.execute('INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)',
                       (now, me, tid, 'dispatch', f"接管离线成员(#{old_owner})任务: {t['title']}"))
            prev_cstate = t.get('confirm_state') or 'auto'
            if prev_cstate in ('confirmed', 'adjusted', 'declined'):
                db.execute('INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)',
                           (now, me, tid, 'confirm_reset',
                            f"接管 #{tid}「{t['title']}」：已重置原负责人(#{old_owner})的确认状态（{prev_cstate}）"[:500]))
        if node:
            db.execute('INSERT INTO task_leases VALUES(?,?,?,?) ON CONFLICT(task_id) DO UPDATE SET '
                       'member_id=excluded.member_id,node=excluded.node,run=excluded.run', (tid, me, node, run))
        else:
            db.execute('DELETE FROM task_leases WHERE task_id=?', (tid,))
        if need_takeover:
            db.execute("UPDATE tasks SET assignee=?,status='doing',blocked_at=NULL,started_at=COALESCE(started_at,?),"
                       "review_required=MAX(COALESCE(review_required,0),?),confirm_state='auto',confirmed_by=NULL,confirmed_at=NULL WHERE id=?",
                       (me, now, int(review), tid))
        else:
            db.execute("UPDATE tasks SET assignee=?,status='doing',blocked_at=NULL,started_at=COALESCE(started_at,?),"
                       "review_required=MAX(COALESCE(review_required,0),?) WHERE id=?", (me, now, int(review), tid))
        if t['status'] != 'doing' or need_takeover:
            db.execute('INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)',
                       (now, me, tid, 'start', f"开始: {t['title']}"))
        import orchestration
        used = orchestration.record_start(t, tasks, db, me)
    return ok(assignee=me, contract_used=used, review_required=bool(review or t.get('review_required')))


@bp.post("/api/tasks/<int:tid>/progress")
@member_required()
def progress(tid):
    d = request.get_json(silent=True) or {}
    with store.tx() as db:
        row = db.execute('SELECT * FROM tasks WHERE id=?', (tid,)).fetchone()
        if not row:
            return fail('任务不存在', 404)
        t = dict(row)
        if t['assignee'] != g.me['id']:
            return fail('任务已分配给其他成员，请停止执行', 403)
        if t['status'] == 'cancelled':
            return fail('任务已取消', 409)
        if cloud_drafting(t):
            return fail('云端 AI 正在起草本章', 409)
        status = d.get('status') or t['status']
        now = time.time()
        if t['status'] != 'done' and (problem := paper_execution_problem(t, db, now)):
            return fail(problem, 409)
        if t['status'] not in ('done', 'review') and not execution_matches(db, t, now):
            return fail('任务执行租约已失效，请停止执行', 409)
        if status not in STATUSES:
            return fail('状态非法')
        if t['status'] == 'done' and status != 'done':
            return fail('任务已完成', 409)
        if t['status'] == 'review' and status not in ('review', 'done'):
            return fail('待验收任务需要完成验收或由管理员处理', 409)
        if status in ('done','review') and t['status']!='done' and t.get('review_required'):
            import task_review
            if not task_review.approved(db,t):
                return fail('当前成果版本必须先通过独立 Agent 审核', 409)
        try:
            pct = 100 if status == 'done' else max(0, min(99, int(d.get('progress', t['progress']))))
        except (ValueError, TypeError):
            pct = t['progress']
        rework = bool(d.get('rework'))
        if status == 'doing' and not rework:
            pct = max(pct, t['progress'] or 0)
        if t['status'] not in ('done', 'review') and (status in ('doing', 'review', 'done') or pct > t['progress']):
            by_id = {task['id']: task for task in all_tasks(db, now)}
            if problem := claim_problem(by_id[tid], db, by_id, now):
                return fail(problem, 409)
            if not t['started_at'] and status in ('doing', 'review', 'done'):
                import orchestration
                orchestration.record_start(by_id[tid], by_id, db, g.me['id'])
        note = str(d.get('note') or '')[:300]
        att = ((t['attempts'] or 0) + (0 if t['status']=='blocked' and now-(t['blocked_at'] or 0)<5 else 1)) if status=='blocked' else (0 if status=='done' else t['attempts'])
        progressed = pct > (t['progress'] or 0)
        db.execute("UPDATE tasks SET status=?,progress=?,attempts=?,blocked_at=?,finished_at=?,started_at=CASE WHEN ?='doing' THEN COALESCE(started_at,?) ELSE started_at END,last_note=?,recovery_tried=?,recovery_note=? WHERE id=?",
                   (status,pct,att,now if status=='blocked' else None,(t['finished_at'] or now) if status=='done' else None,status,now,note or t['last_note'],'[]' if progressed else t['recovery_tried'],'' if progressed else t['recovery_note'],tid))
        if status != 'doing':
            db.execute('DELETE FROM task_leases WHERE task_id=?', (tid,))
        if status == 'done' and t['status'] != 'done':
            queue_completion(db, tid, land_paper=bool(t.get('review_required')))
        if note or status != t['status'] or pct != t['progress']:
            db.execute('INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)', (now,g.me['id'],tid,status if status!=t['status'] else 'note',f"[{t['title']}] {note or status} ({pct}%)"))
    if status == 'blocked':
        import recovery
        recovery.try_recover()
    delivery = try_delivery(tid) if status == 'done' else None
    return ok(delivery=delivery)


def queue_completion(db, tid, *, land_paper=False):
    import orchestration
    import repo
    orchestration.on_done(tid, db)
    paper = land_paper and db.execute(
        "SELECT prefix FROM paper_links WHERE kind='agent' AND category='writing' AND ref_id=?", (tid,)).fetchone()
    human = db.execute('SELECT id FROM human_tasks WHERE agent_task=?', (tid,)).fetchone()
    if not paper and not human:
        return
    task = db.execute('SELECT owns,review_required,review_result FROM tasks WHERE id=?', (tid,)).fetchone()
    owns = json.loads(task['owns'] or '[]')
    if human and not owns:
        owns = [f"deliver/h{human['id']}/"]
    exact_owner = bool(task['review_required'] and task['review_result'])
    manifest = []
    for f in db.execute('SELECT path,rev,sha,task_id FROM files WHERE deleted=0 AND content IS NOT NULL ORDER BY path'):
        paper_draft = paper and f['path'] == paper['prefix'] + 'draft.md' and f['task_id'] == tid
        human_artifact = human and (not exact_owner or f['task_id'] == tid) and repo.owns_ok(f['path'], owns)
        if paper_draft or human_artifact:
            manifest.append(dict(f))
    db.execute("INSERT INTO task_deliveries VALUES(?,?,?,?,0,'')",
               (tid, int(bool(paper)), int(bool(human)), json.dumps(manifest, ensure_ascii=False)))


def try_delivery(tid):
    """Claim the remaining delivery stages across workers and retry incomplete stages."""

    import logging
    with store.tx() as db:
        row = db.execute('SELECT * FROM task_deliveries WHERE task_id=?', (tid,)).fetchone()
        if not row or not (row['paper_pending'] or row['human_pending']):
            return 'complete'
        now = time.time()
        if row['claim'] > now:
            return 'pending'
        claim = now + 120
        db.execute('UPDATE task_deliveries SET claim=? WHERE task_id=?', (claim, tid))
    try:
        import repo
        files = repo.delivery_files(json.loads(row['files']))
        if row['paper_pending']:
            import task_review
            outcome = task_review.land_paper(tid, files)
            if outcome == 'deferred':
                store.run('UPDATE task_deliveries SET claim=?,error=? WHERE task_id=? AND claim=?',
                          (time.time() + 30, '论文暂时无法接收草稿，系统将保留原稿并重试', tid, claim))
                return 'pending'
            store.run('UPDATE task_deliveries SET paper_pending=0 WHERE task_id=? AND claim=?', (tid, claim))
        if row['human_pending']:
            import humans
            humans.on_agent_done(tid, files)
            store.run('UPDATE task_deliveries SET human_pending=0 WHERE task_id=? AND claim=?', (tid, claim))
    except Exception:
        logging.exception('Task %s delivery failed for project %s', tid, store.project_id())
        store.run('UPDATE task_deliveries SET claim=?,error=? WHERE task_id=? AND claim=?',
                  (time.time() + 10, '成果归档暂时失败，系统将自动重试', tid, claim))
        return 'pending'
    store.run("UPDATE task_deliveries SET claim=0,error='' WHERE task_id=? AND claim=?", (tid, claim))
    return 'complete'


def retry_deliveries():
    now = time.time()
    for row in store.rows('SELECT task_id FROM task_deliveries WHERE (paper_pending!=0 OR human_pending!=0) '
                          'AND claim<=? ORDER BY claim,task_id LIMIT 10', (now,)):
        try_delivery(row['task_id'])


def resume_paper_deliveries(paper_id):
    """Retry deferred drafts and recover earlier deliveries skipped while archived."""
    with store.tx() as db:
        rows = db.execute("SELECT l.ref_id,l.sections,d.paper_pending,d.files,d.claim,d.error FROM paper_links l "
                          "JOIN task_deliveries d ON d.task_id=l.ref_id WHERE l.kind='agent' "
                          "AND l.category='writing' AND l.paper_id=?", (paper_id,)).fetchall()
        for row in rows:
            if row['paper_pending'] and not row['error'] and row['claim'] > time.time():
                continue
            sections = json.loads(row['sections'] or '[]')
            section = db.execute('SELECT id,mode,content,rev FROM paper_sections WHERE id=?', (sections[0],)).fetchone() if sections else None
            empty = section and section['mode'] == 'ai' and not (section['content'] or '').strip() and not section['rev']
            if empty and not row['paper_pending']:
                empty = not db.execute('SELECT 1 FROM paper_suggestions WHERE section_id=? AND instruction=?',
                                       (section['id'], f"agent-task:{row['ref_id']}")).fetchone()
            if row['paper_pending'] or (empty and json.loads(row['files'] or '[]')):
                db.execute("UPDATE task_deliveries SET paper_pending=1,claim=0,error='' WHERE task_id=?", (row['ref_id'],))


@bp.post('/api/tasks/<int:tid>/agent-review')
@member_required()
def start_agent_review(tid):
    import jobs
    import task_review
    now=time.time()
    with store.tx() as db:
        t=db.execute('SELECT * FROM tasks WHERE id=?',(tid,)).fetchone()
        if not t or t['assignee']!=g.me['id']:return fail('只有当前执行者可提交成果',403)
        if t['status'] not in ('doing','todo','blocked'):return fail('当前任务不可提交审核',409)
        if not execution_matches(db, t, now):
            return fail('任务执行租约已失效，请停止执行', 409)
        if problem:=_start_problem(dict(t),db):return fail(problem,409)
        data = request.get_json(silent=True) or {}
        try:
            verification = task_review.verification_items(data.get('verification', []))
        except ValueError as e:
            return fail(str(e))
        digest,_=task_review.manifest(db,t)
        result=json.loads(t['review_result'] or '{}')
        if result.get('digest') == digest and result.get('verification', []) == verification:
            if result.get('verdict') in ('pass','rework'):return ok(result=result)
            pending=db.execute("SELECT id FROM jobs WHERE id=? AND state='running' AND created_at>?",
                               (result.get('job_id'),now-160)).fetchone()
            if pending:return ok(job_id=pending['id'])
        jid=db.execute("INSERT INTO jobs(kind,state,created_at) VALUES('agent_review','running',?)",(now,)).lastrowid
        db.execute('UPDATE tasks SET review_required=1,review_result=? WHERE id=?',(json.dumps(dict(digest=digest,job_id=jid,verification=verification)),tid))
    store.event(g.me['id'],'agent_review','已提交成果给独立审核 Agent',tid)
    return ok(job_id=jobs.run_existing(jid,task_review.run,tid,digest,verification))


@bp.post('/api/tasks/<int:tid>/assign')
@bp.post('/api/tasks/<int:tid>/reassign')
@member_required(admin=True)
def assign(tid):
    import recovery
    d = request.get_json(silent=True) or {}
    try:
        mid = int(d['assignee']) if d.get('assignee') not in (None, '') else None
        note = str(d.get('note') or '')
        result = recovery.run_once(task_id=tid,target=mid,actor_id=g.me['id'],note=note)
        cfg = store.conf()
        need_confirm = bool(d.get('require_confirm')) if 'require_confirm' in d else bool(cfg.get('require_owner_confirm'))
        cstate = 'pending' if (need_confirm and mid is not None) else 'auto'
        with store.tx() as db:
            if note.strip():
                db.execute("UPDATE tasks SET confirm_state=?, assign_reason=?, confirmed_by=NULL, confirmed_at=NULL WHERE id=?",
                           (cstate, note.strip()[:240], tid))
            else:
                db.execute("UPDATE tasks SET confirm_state=?, confirmed_by=NULL, confirmed_at=NULL WHERE id=?",
                           (cstate, tid))
        return ok(**result, confirm_state=cstate)
    except PermissionError as e:
        return fail(str(e),403)
    except (ValueError, TypeError) as e:
        return fail(str(e))


@bp.post('/api/tasks/<int:tid>/confirm')
@member_required()
def confirm_task(tid):
    """负责人确认分工并结合自身专业知识与使用 AI 的经验注入执行指导，确认后放行其本地 AI 端口执行。"""
    d = request.get_json(silent=True) or {}
    guidance = str(d.get('owner_guidance') or '').strip()[:2000]
    detail = str(d['detail']).strip()[:8000] if isinstance(d.get('detail'), str) and d['detail'].strip() else None
    accept = str(d['accept']).strip()[:4000] if isinstance(d.get('accept'), str) and d['accept'].strip() else None
    now = time.time()
    with store.tx() as db:
        row = db.execute('SELECT * FROM tasks WHERE id=?', (tid,)).fetchone()
        if not row:
            return fail('任务不存在', 404)
        t = dict(row)
        if t['assignee'] != g.me['id'] and g.me['role'] != 'admin':
            return fail('仅该任务负责人或管理员可确认分工', 403)
        if t['status'] in ('done', 'cancelled'):
            return fail('任务已完成或取消', 409)
        new_guidance = guidance if 'owner_guidance' in d else (t.get('owner_guidance') or '')
        cstate = 'adjusted' if (new_guidance or detail is not None or accept is not None) else 'confirmed'
        db.execute(
            'UPDATE tasks SET confirm_state=?, confirmed_by=?, confirmed_at=?, owner_guidance=?, detail=?, accept=? WHERE id=?',
            (cstate, g.me['id'], now, new_guidance,
             detail if detail is not None else t['detail'],
             accept if accept is not None else t['accept'], tid))
        suffix = '（已补充专业经验与 AI 执行指导）' if new_guidance else ''
        db.execute('INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)',
                   (now, g.me['id'], tid, 'confirm', f"确认分工: 「{t['title']}」{suffix}"))
        updated = _task(dict(db.execute('SELECT * FROM tasks WHERE id=?', (tid,)).fetchone()))
    return ok(task=updated)


@bp.post('/api/tasks/<int:tid>/decline')
@member_required()
def decline_task(tid):
    """负责人认为任务与自身擅长领域不匹配时退回改派，并给出基于知识与 AI 经验的推荐接手人。"""
    import decision_hub
    d = request.get_json(silent=True) or {}
    reason = str(d.get('reason') or '').strip()[:300]
    if not reason:
        return fail('请说明退回改派的原因（例如：建议由更擅长该领域的成员负责）')
    now = time.time()
    with store.tx() as db:
        row = db.execute('SELECT * FROM tasks WHERE id=?', (tid,)).fetchone()
        if not row:
            return fail('任务不存在', 404)
        t = dict(row)
        if t['assignee'] != g.me['id'] and g.me['role'] != 'admin':
            return fail('仅该任务负责人或管理员可退回分工', 403)
        if t['status'] != 'todo':
            return fail('仅未开始的任务可退回改派', 409)
        db.execute("UPDATE tasks SET confirm_state='declined', last_note=? WHERE id=?",
                   (f"负责人退回改派：{reason}"[:300], tid))
        db.execute('INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)',
                   (now, g.me['id'], tid, 'decline', f"退回分工: 「{t['title']}」（{reason}）"))
        others = [dict(r) for r in db.execute(
            "SELECT id,name,skills,COALESCE(ai_experience,'') AS ai_experience,COALESCE(ai_endpoint,'') AS ai_endpoint "
            "FROM members WHERE role IN ('admin','member') AND id!=?", (t['assignee'] or -1,))]
        load_map = {}
        for r in db.execute("SELECT assignee, SUM(COALESCE(est_min,30)) m FROM tasks WHERE status!='done' GROUP BY assignee"):
            load_map[r['assignee']] = float(r['m'] or 0)
    recommended = None
    if others:
        best = min(others, key=lambda cand: decision_hub.score_assignee(cand, t, load_map))
        recommended = {'id': best['id'], 'name': best['name'], 'reason': decision_hub.explain_match(best, t)}
    return ok(confirm_state='declined', recommended=recommended)


@bp.post('/api/tasks/confirm-mine')
@member_required()
def confirm_mine():
    """批量确认分配给当前负责人的全部待确认任务。"""
    d = request.get_json(silent=True) or {}
    guidance = str(d.get('owner_guidance') or '').strip()[:2000]
    now = time.time()
    with store.tx() as db:
        rows = [dict(r) for r in db.execute(
            "SELECT id,title,owner_guidance FROM tasks WHERE assignee=? AND status NOT IN ('done','cancelled') AND confirm_state='pending'",
            (g.me['id'],))]
        cstate = 'adjusted' if guidance else 'confirmed'
        for r in rows:
            new_g = guidance or (r.get('owner_guidance') or '')
            db.execute('UPDATE tasks SET confirm_state=?, confirmed_by=?, confirmed_at=?, owner_guidance=? WHERE id=?',
                       (cstate, g.me['id'], now, new_g, r['id']))
        if rows:
            db.execute('INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)',
                       (now, g.me['id'], None, 'confirm', f"批量确认 {len(rows)} 项待确认任务分工"))
    return ok(confirmed=len(rows), task_ids=[r['id'] for r in rows])


@bp.get('/api/me/reminders')
@member_required()
def my_reminders():
    """人机末端端口提醒订阅接口（供 WorkBuddy、小豆语音提醒、MCP 客户端等拉取当前负责人的待办与待确认提醒）。"""
    me_id = g.me['id']
    me_row = store.row("SELECT name,COALESCE(ai_endpoint,'') AS ai_endpoint FROM members WHERE id=?", (me_id,)) or {}
    pending_tasks = store.rows(
        "SELECT id,title,assign_reason,est_min,priority FROM tasks WHERE assignee=? AND status!='done' AND confirm_state='pending' ORDER BY priority,id",
        (me_id,))
    human_tasks = store.rows(
        "SELECT id,title,status,due_ts,reason FROM human_tasks WHERE assignee=? AND status IN ('todo','rework') ORDER BY priority,id",
        (me_id,))
    open_issues = store.rows(
        "SELECT id,title,status FROM issues WHERE assignee=? AND status='open' ORDER BY updated DESC LIMIT 10",
        (me_id,))
    parts = []
    if pending_tasks:
        parts.append(f"{len(pending_tasks)} 项任务待确认分工")
    if human_tasks:
        parts.append(f"{len(human_tasks)} 项人工事项待处理")
    if open_issues:
        parts.append(f"{len(open_issues)} 个问题待回复")
    name = me_row.get('name') or g.me['name']
    if parts:
        voice_text = f"你好 {name}，当前有{'、'.join(parts)}，请结合你的专业经验确认后再交由本地端口执行。"
    else:
        voice_text = f"你好 {name}，当前暂无待确认事项，你负责的人机端口运行正常。"
    return ok(
        member=name,
        endpoint=me_row.get('ai_endpoint') or '',
        pending_confirmations=pending_tasks,
        pending_human_tasks=human_tasks,
        open_issues=open_issues,
        total=len(pending_tasks) + len(human_tasks) + len(open_issues),
        voice_text=voice_text,
        server_ts=time.time(),
    )


@bp.post('/api/admin/recover')
@member_required(admin=True)
def recover_now():
    import recovery
    return ok(**recovery.run_once(force=True))


@bp.get("/api/tasks/<int:tid>")
@member_required()
def task_get(tid):
    t = store.row("SELECT * FROM tasks WHERE id=?", (tid,))
    import projects
    if not t:
        return fail('任务不存在', 404)
    with closing(store.conn()) as db:
        now = time.time()
        allowed = (projects.execution_allowed(g.me['id']) and execution_matches(db, t, now)
                   and not paper_execution_problem(t, db, now))
    delivery = store.row('SELECT paper_pending,human_pending,error FROM task_deliveries WHERE task_id=?', (tid,))
    return ok(task=_task(t), execution_allowed=allowed, delivery=delivery)


# ---------- 管理员初始化 ----------

@bp.post("/api/admin/members")
@member_required(admin=True)
def add_member():
    d = request.get_json(silent=True) or {}
    import projects
    if d.get('role','member') not in ('member','admin'):return fail('角色无效')
    if d.get('role')=='admin' and g.me['id']!=projects.owner_id():return fail('仅团队所有者可任命管理员',403)
    name = str(d.get("name", "")).strip()
    if not name:
        return fail("缺少姓名")
    if store.row("SELECT 1 x FROM members WHERE name=?", (name,)):
        return fail("姓名已存在")
    n = store.row("SELECT COUNT(*) c FROM members WHERE role IN ('admin','member')")["c"] + 1
    each, _ = budget.split_default(max(n, 4))
    token, rk = new_token("tm_"), new_token("rk_")
    mid = store.run("INSERT INTO members(name,role,token,relay_key,skills,budget_cny,created_at) VALUES(?,?,?,?,?,?,?)",
                    (name, d.get("role", "member"), token, rk, str(d.get("skills", "")), each, time.time()))
    store.event(g.me["id"], "member", f"加入成员 {name}")
    return ok(member={"id": mid, "name": name, "token": token, "relay_key": rk, "budget_cny": each})
