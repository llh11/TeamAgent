"""动态调度: 实时把任务匹配给“有空且合适”的成员, 避免一人撑死、多人饿死。

两层:
  1. 规则层 balance_once(): 确定性、零成本、每次轮询顺带跑。只搬动“还没开始”的待办任务(todo, 进度 0, 没人动过),
     从负载最重的人手里挪给最闲且在线的人, 满足: 依赖不破坏、不拆开同一个 owns 目录、不搬进行中/受阻的任务。
  2. AI 层 do_dispatch(): 管理员点“AI 调度”或负载长期失衡时, 把全队状态交给模型做更聪明的判断
     (技能匹配、拆分/合并建议), 模型只能返回“改派清单”, 由本模块校验后执行, 不能删除或新建任务。
所有改派都写一条 dispatch 事件, 看板的团队动态里可见。"""
import json
import time

import jobs
import llm
import store
import tasks as T
import timing

IMBALANCE = 2.0         # 最忙/最闲 超过这个比值才动手
MIN_GAP_MIN = 8.0       # 最忙者和最闲者的差至少这么多分钟才值得搬(搬一次有同步成本)
COOLDOWN = 120          # 两次自动调度的最短间隔(秒)
MAX_MOVES = 3           # 每轮最多搬几个任务, 避免来回抖动


def _snapshot():
    cfg = store.conf()
    tasks = T.all_tasks()
    by_id = {t["id"]: t for t in tasks}
    now = time.time()
    exec_status = store.executor_status(now=now)
    pres = T._active_presence(now=now)
    members = store.rows("SELECT id,name,skills,COALESCE(ai_experience,'') AS ai_experience,COALESCE(ai_endpoint,'') AS ai_endpoint FROM members WHERE role IN ('admin','member')")
    for m in members:
        st = exec_status.get(m["id"]) or {}
        m["online"] = bool(st.get("online"))
        m["offline_long"] = T._owner_offline(m["id"], pres, cfg, now)
    return cfg, tasks, by_id, members, now


def _untouched(t):
    """可以安全改派: 待办、没进度、没有受阻记录、非待确认/已由负责人确认锁定状态。"""
    import scheduling
    return (not scheduling.held(t) and not t.get('started_at') and not t.get('assignment_locked')
            and t["status"] == "todo" and not t["progress"] and not (t.get("attempts") or 0)
            and (t.get("confirm_state") or "auto") == "auto")


def _owns_group(t, tasks):
    """同一个 owns 目录前缀下的待办一起搬, 不拆开(避免两个人改同一目录)。"""
    return [x for x in tasks if x["assignee"] == t["assignee"] and x["id"] != t["id"] and _untouched(x)
            and T.paths_overlap(t["owns"], x["owns"])]


def _chain_group(t, tasks):
    """严格串行的后继(只依赖这一个任务、同一负责人、还没动过)跟着一起搬: 同一人连续执行一条串行链, 省掉交接等待。"""
    out, cur = [], t
    while True:
        nxt = [x for x in tasks if x["id"] != t["id"] and x not in out and x.get("deps_eff", x["deps"]) == [cur["id"]]
               and x["assignee"] == t["assignee"] and _untouched(x)]
        if len(nxt) != 1 or len(out) >= 4:
            return out
        out.append(nxt[0]); cur = nxt[0]


def _ready_now(t, by_id):
    return T.deps_done(t, by_id)


def balance_once(apply=True):
    """规则层。返回改派清单 [{task, title, from, to, reason}]。apply=False 时只演算不落库。"""
    cfg, tasks, by_id, members, now = _snapshot()
    if not tasks:
        return []
    cal = timing.calibration(tasks)
    cost = lambda t: timing.task_minutes(t, cal["ratio"])
    load = {m["id"]: 0.0 for m in members}
    for t in tasks:
        if t["status"] != "done" and t["assignee"] in load:
            load[t["assignee"]] += cost(t)
    names = {m["id"]: m["name"] for m in members}
    moves = []
    # 先处理“负责人长期离线”的待办: 使用判断中枢综合负载+技能+连续性分给最合适的在线成员
    import decision_hub
    online_members = [m for m in members if m["online"]]
    online = [m["id"] for m in online_members]
    for m in members:
        if m["offline_long"] and online_members:
            for t in tasks:
                if t["assignee"] == m["id"] and _untouched(t) and len(moves) < MAX_MOVES:
                    up = {by_id[d]["assignee"] for d in (t.get("deps") or []) if d in by_id and by_id[d].get("assignee")}
                    to = min(online_members, key=lambda cand: decision_hub.score_assignee(cand, t, load, up))["id"]
                    moves.append({"task": t["id"], "title": t["title"], "from": m["id"], "to": to, "reason": f"{m['name']} 长期离线"})
                    load[to] += cost(t); load[m["id"]] -= cost(t); t["assignee"] = to
    # 再做均衡
    for _ in range(MAX_MOVES - len(moves)):
        cands = [m["id"] for m in members if m["online"]]
        if len(cands) < 2:
            break
        hi = max(cands, key=lambda i: load[i])
        lo = min(cands, key=lambda i: load[i])
        if load[hi] - load[lo] < MIN_GAP_MIN or load[hi] / max(load[lo], 5.0) < IMBALANCE:
            break
        movable = [t for t in tasks if t["assignee"] == hi and _untouched(t)]
        if not movable:
            break
        # 优先搬“现在就能做”的、体量最接近差值一半的, 这样一次搬动效果最大又不会矫枉过正
        gap = (load[hi] - load[lo]) / 2.0
        movable.sort(key=lambda t: (0 if _ready_now(t, by_id) else 1, abs(cost(t) - gap)))
        t = movable[0]
        group = [t] + _owns_group(t, tasks)
        group += [x for x in _chain_group(t, tasks) if x not in group]
        total = sum(cost(x) for x in group)
        if total > (load[hi] - load[lo]):     # 搬完反而让对方更重, 不搬
            group = [t]
            total = cost(t)
            if total > (load[hi] - load[lo]):
                break
        for x in group:
            moves.append({"task": x["id"], "title": x["title"], "from": hi, "to": lo,
                          "reason": f"{names[hi]} 负载 {load[hi]:.0f} 分钟, {names[lo]} 仅 {load[lo]:.0f} 分钟"})
            x["assignee"] = lo
        load[hi] -= total; load[lo] += total
    if apply and moves:
        _apply(moves, names, "规则调度")
    return moves


def _apply(moves, names, who, allow_blocked=False):
    applied = []
    for mv in moves:
        # 再次确认任务状态符合预期(两个调度并发时避免抢走刚开工的任务)
        with store.tx() as db:
            if not store.executor_status(db).get(mv['to'],{}).get('online'):
                continue
            row = db.execute('SELECT * FROM tasks WHERE id=?', (mv['task'],)).fetchone()
            if not row:
                continue
            task = T._task(dict(row))
            running = [T._task(dict(t)) for t in db.execute("SELECT * FROM tasks WHERE status='doing' ORDER BY id")]
            if T.running_conflict(task, running):
                continue
            if allow_blocked and mv.get('rescue') and not T.scheduling.held(task):
                n = db.execute("UPDATE tasks SET assignee=?,status='todo',started_at=NULL,blocked_at=NULL,attempts=0 "
                               "WHERE id=? AND status='blocked' AND COALESCE(assignment_locked,0)=0 AND assignee IS ?",
                               (mv["to"], mv["task"], mv["from"])).rowcount
            else:
                n = db.execute("UPDATE tasks SET assignee=? WHERE id=? AND status='todo' AND progress=0 AND COALESCE(attempts,0)=0 AND COALESCE(assignment_locked,0)=0 AND planned_start IS NULL AND COALESCE(schedule_issue,'')='' AND assignee IS ?",
                              (mv["to"], mv["task"], mv["from"])).rowcount
            if n:
                db.execute('DELETE FROM task_leases WHERE task_id=?', (mv['task'],))
                applied.append(mv)
                db.execute('INSERT INTO events(ts,task_id,kind,msg) VALUES(?,?,?,?)', (time.time(),mv['task'],'dispatch',f"{who}: 「{mv['title']}」 {names.get(mv['from'], '?')} → {names.get(mv['to'], '?')}（{mv['reason']}）"))
    moves[:] = applied
    note = f"{who}: 改派 {len(moves)} 个任务"
    store.set_cfg("dispatch_ts", time.time())
    store.set_cfg("dispatch_note", note)


def maybe_auto_balance():
    """由 /api/tasks/ready 顺带触发; 冷却内、没有失衡时几乎零开销。"""
    cfg = store.conf()
    if time.time() - (cfg.get("dispatch_ts") or 0) < COOLDOWN:
        return
    try:
        _, tasks, _, members, _ = _snapshot()
        if not tasks:
            return
        online_ids = [m["id"] for m in members if m["online"]]
        if len(online_ids) < 2 and not any(m["offline_long"] for m in members):
            return
        fair = timing.fairness(tasks, online_ids or [m["id"] for m in members])
        if not any(m["offline_long"] for m in members) and (fair["imbalance"] < IMBALANCE or fair["max"] - fair["min"] < MIN_GAP_MIN):
            return
        balance_once(apply=True)
    except Exception:  # noqa: BLE001 调度失败不能影响领任务
        pass


DISPATCH_SYS = """你是这个团队的项目助手，负责分配任务。目标: 让所有在线成员尽量同时有活干, 不要一个人排满、其他人闲着; 同时不破坏依赖和文件归属。
只输出一个JSON对象, 不要解释、不要代码围栏:
{"moves":[{"task":任务编号,"to":成员姓名,"reason":"一句话"}],"note":"整体说明(40字内)"}
规则:
1. 可改派 movable=true 的待办任务，或未锁定的受阻任务(status="blocked", rescue=true)。进行中/待验收/已完成的任务不能动。
2. 同一个 owns 目录下的待办必须一起改派给同一个人。
3. 优先把“现在就能开工”(ready=true)的任务给空闲成员; 技能匹配只作参考, 均衡优先。
4. 最多 6 个改派; 如果已经均衡, 返回 {"moves":[],"note":"已均衡"}。
5. 只能改派给Agent在线(online=true)的成员；全部离线时等待。
6. mode 表示编排状态: parallel=现在可并行, contract=按前提约定先行, serial=在等前置, running=进行中。
   并行任务分散给不同空闲成员; 串行任务尽量与它的前置交给同一人(deps 指向的任务的负责人), 连续执行省掉交接; critical=true 的关键路径任务优先给最空闲的人。"""


def do_dispatch():
    jobs.report("读取全队负载")
    cfg, tasks, by_id, members, now = _snapshot()
    if not tasks:
        raise ValueError("还没有任务可调度")
    cal = timing.calibration(tasks)
    names = {m["id"]: m["name"] for m in members}
    load = timing.fairness(tasks, list(names))["load"]
    import orchestration
    flows = orchestration.flow_index(tasks)
    state = {"剩余分钟": round((cfg["deadline_ts"] - now) / 60) if cfg.get("deadline_ts") else None,
             "成员": [{"姓名": m["name"], "擅长知识与经验": m["skills"], "使用AI经验": m.get("ai_experience", ""), "人机终端端口": m.get("ai_endpoint", ""), "online": m["online"], "负载分钟": load.get(m["id"], 0)} for m in members],
             "任务": [{"task": t["id"], "标题": t["title"], "负责人": names.get(t["assignee"]), "status": t["status"],
                     "progress": t["progress"], "校准分钟": round(timing.task_minutes(t, cal["ratio"]), 1),
                     "owns": t["owns"], "deps": t["deps"], "ready": T.deps_done(t, by_id), "movable": _untouched(t),
                     "rescue": t["status"] == "blocked" and not t.get("assignment_locked"),
                     "mode": (flows.get(t["id"]) or {}).get("mode", ""), "critical": bool((flows.get(t["id"]) or {}).get("critical"))}
                    for t in tasks if t["status"] != "done"]}
    msgs = [{"role": "system", "content": DISPATCH_SYS}, {"role": "user", "content": json.dumps(state, ensure_ascii=False)}]
    jobs.report("已发送给模型")
    reply = llm.chat(msgs, max_tokens=2000, on_progress=lambda text, think: jobs.report("模型决策中", text=text, think_chars=think))
    jobs.report("校验改派清单", text=reply)
    plan = llm.extract_json(reply)
    by_name = {m["name"]: m["id"] for m in members}
    movable = {t["id"]: t for t in tasks if _untouched(t) or (t["status"] == "blocked" and not t.get("assignment_locked"))}
    moves, seen = [], set()
    for mv in (plan.get("moves") or [])[:6]:
        try:
            tid = int(mv.get("task"))
        except (TypeError, ValueError):
            continue
        to = by_name.get(mv.get("to"))
        t = movable.get(tid)
        if not t or to is None or to == t["assignee"] or tid in seen or not any(m['id']==to and m['online'] for m in members):
            continue
        seen.add(tid)
        moves.append({"task": tid, "title": t["title"], "from": t["assignee"], "to": to,
                      "rescue": t["status"] == "blocked", "reason": str(mv.get("reason") or "AI 调度")[:80]})
    # 同 owns 的待办必须一起走: 补齐
    for mv in list(moves):
        for x in _owns_group(movable[mv["task"]], tasks):
            if x["id"] not in seen:
                seen.add(x["id"])
                moves.append({"task": x["id"], "title": x["title"], "from": x["assignee"], "to": mv["to"], "reason": "同目录一起改派"})
    jobs.report("执行改派")
    if moves:
        _apply(moves, names, "AI调度", allow_blocked=True)
    else:
        store.set_cfg("dispatch_ts", time.time())
        store.set_cfg("dispatch_note", "AI调度: " + str(plan.get("note") or "已均衡"))
    jobs.report("完成")
    return {"moves": len(moves), "note": str(plan.get("note") or "")}
