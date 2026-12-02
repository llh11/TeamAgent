"""云端AI规划: 把赛题拆成 4 人并行任务(带文件所有权, 避免合并冲突), 并支持实时重排。"""
import json
import time

from flask import Blueprint, g, request

import jobs
import llm
import scheduling
import store
import tasks as T
from auth import fail, member_required, ok

bp = Blueprint("planner", __name__)

PLAN_SYS = """你是人机融合项目协作中台的云端项目经理AI。团队{n}人, 总可用时间{mins}分钟, 每位负责人通过自己的专业知识、使用AI的经验与本地AI端口协同完成任务。
目标: 在时限内做出可运行、可展示、可试用的高质量作品。评审看重: 真实问题、专业细化、可运行、完整度、演示效果。
只输出一个JSON对象, 不要任何解释, 格式:
{"project_name":"", "architecture":"技术栈+目录结构+模块接口约定(越具体越好, 所有成员都会读到)",
 "tasks":[{"key":"t1","title":"","detail":"要做什么, 验收标准", "assignee":"成员姓名", "assign_reason":"为何分给该负责人(结合其擅长知识经验与使用AI的经验, 40字内)", "est_min":40,
   "deps":["t0"], "hard_deps":[], "owns":["backend/","docs/api.md"], "accept":"如何验证完成", "priority":1,
   "contract":"下游可以先按此开工的产出约定(接口路径与字段/文件与函数签名/数据格式/默认值), 没有下游时留空"}]}
硬性规则:
1. 每个任务的 owns 列出它独占的目录/文件前缀, 不同任务的 owns 不得重叠, 这是避免代码冲突的唯一机制。
2. 先用一个最短的"骨架/接口约定"任务(<=20分钟)定下目录和接口, 其余任务依赖它或并行开发。
3. 精准匹配分工: 必须综合每位成员的「擅长知识与经验」和「使用AI经验」分配最对口的任务, 写清 assign_reason, 同时让每人总工时尽量均衡; 最后{tail}分钟留给集成联调、部署、演示脚本、提交材料。
4. 必须包含: 部署入口(能在云枢上以Python站点跑起来: 根目录有app.py、requirements.txt、cloudpivot.json)、README、演示数据。
5. 任务粒度20-60分钟, 总数{lo}-{hi}个。
6. 最大化并行: 骨架任务完成后, 所有成员应能同时开工, 依赖链尽量浅(不超过3层), 只在确实需要对方产出时才写 deps; deps 只能引用已出现的 key, 禁止循环依赖。
7. 任务分配后可由对应负责人结合自身知识与使用AI的经验先确认并补充执行指导, 再交由其本地AI端口精细执行, 所以 detail 必须清晰自包含: 写清楚文件名、接口路径、字段、验收命令与边界约束。
8. 若作品含界面，architecture须写明受众、品牌方向、配色、中文字体回退、字级/间距和响应式规则。指定唯一的共享设计系统负责人，由其独占design-system.json或tokens.css；其他界面任务只读并复用，不能各造一套样式。detail须包含可运行的本地预览入口/命令及关键交互，accept须包含桌面和手机截图、加载/空/错误状态、视觉审阅修正。视觉设计是交付要求，不能只用HTTP200代替。
9. 区分串行与并行: 被其他任务依赖的任务必须写 contract(100字内, 写清下游能直接依赖的接口/文件/字段/数据格式/默认值)。
   有了约定, 下游会在上游完成前用桩数据先行开工, 上游完成后系统自动安排复核。只有必须拿到真实产出才能做的依赖
   (联调、部署、基于真实数据的分析、对真实结果的评审)才写进 hard_deps(必须是 deps 的子集), 这类依赖仍严格串行。"""

CONTRACT_RULE = """8. 区分串行与并行: 被其他任务依赖的未完成任务写 contract(100字内, 下游可直接依赖的接口/文件/字段/数据格式/默认值),
   下游据此用桩先行; 输入里已有的 contract 若仍适用可省略不写。必须等真实产出的依赖(联调、部署、基于真实数据的分析)写进 hard_deps(deps 的子集)。"""


def work_minutes(cfg):
    """规划用的可用分钟数: 设了截止时间就按现在到截止算, 否则用固定时长。至少 30 分钟。"""
    if cfg.get("deadline_ts"):
        return max(30, int((cfg["deadline_ts"] - time.time()) / 60))
    return int(cfg["duration_min"])


def render_sys(**kw):
    # 不能用 str.format: 模板里有 JSON 花括号, format 会抛 KeyError
    s = PLAN_SYS
    for k, v in kw.items():
        s = s.replace("{%s}" % k, str(v))
    return s


def build_prompt():
    cfg = store.conf()
    ms = store.rows("SELECT id,name,skills,COALESCE(ai_experience,'') AS ai_experience,COALESCE(ai_endpoint,'') AS ai_endpoint FROM members WHERE role IN ('admin','member')")
    n = len(ms) or 4
    now = time.time()
    availability = scheduling.prompt_context(ms, scheduling.project_end(cfg, now), now)
    return ms, [
        {"role": "system", "content": render_sys(n=n, mins=work_minutes(cfg), tail=max(20, min(90, work_minutes(cfg) // 5)), lo=max(n, 4), hi=max(n * 3, 6))
         + (scheduling.PLAN_RULE if availability else '')},
        {"role": "user", "content": json.dumps({
            "赛题与要求": cfg["brief"], "赛道": cfg["track"],
            "项目所有者要求": __import__('projects').current()['instructions'],
            "成员": [{"姓名": m["name"], "擅长知识与经验": m["skills"], "使用AI经验": m.get("ai_experience", ""), "人机终端端口": m.get("ai_endpoint", "")} for m in ms], **availability}, ensure_ascii=False)}]


def validate_dependencies(graph):
    active, done = set(), set()

    def visit(key):
        if key in active:
            raise ValueError(f'任务依赖成环：{key}')
        if key in done:
            return
        active.add(key)
        for dep in graph[key]:
            if dep not in graph:
                raise ValueError(f'任务 {key} 引用了不存在的依赖 {dep}')
            visit(dep)
        active.remove(key)
        done.add(key)

    for key in graph:
        visit(key)


def validate_plan_paths(rows):
    from repo import clean_path
    from tasks import paths_overlap
    for i, task in enumerate(rows):
        owns = task.get('owns') or []
        if any(not clean_path(path) or clean_path(path) != path.rstrip('/') for path in owns):
            raise ValueError(f"任务「{task['title']}」的 owns 必须使用规范的仓库相对路径")
        for other in rows[:i]:
            if owns and other.get('owns') and paths_overlap(owns, other['owns']):
                raise ValueError(f"任务「{task['title']}」与「{other['title']}」的 owns 重叠，请拆分路径")


def _norm(t):
    return "".join(str(t or "").split()).lower()


def apply_plan(plan, ms, replan=False, require_confirm=None):
    """把模型给的规划写入任务表。
    规划(replan=False): 清掉所有未完成任务重新生成(已完成的保留)。
    重排(replan=True): 不删除任何有进展的任务。key 为 t<id> 或标题相同的, 原地更新(保留编号、进度、状态和已写代码的归属);
                       模型没提到的 todo 任务才会被移除; doing/blocked/review 的任务即使没被提到也保留, 避免进度丢失、依赖断链。"""
    import decision_hub
    by_name = {m["name"]: m["id"] for m in ms}
    by_mid = {m["id"]: m for m in ms}
    rows = [t for t in (plan.get("tasks") or []) if isinstance(t, dict)]
    if not rows:
        raise ValueError("规划结果没有任务")
    explicit_keys = [str(t['key']) for t in rows if t.get('key')]
    used_keys = set(explicit_keys)
    if len(used_keys) != len(explicit_keys):
        raise ValueError('任务 key 重复')
    seq = 0
    for t in rows:  # 模型漏写 key 时补一个且避开已有 key, 否则多个任务会撞车
        if not t.get("key"):
            while f"k{seq}" in used_keys:
                seq += 1
            t["key"] = f"k{seq}"
            used_keys.add(t["key"])
        else:
            t["key"] = str(t["key"])
    validate_plan_paths(rows)

    def ints(v, d):
        try:
            return int(v)
        except (TypeError, ValueError):
            return d
    key_to_id, kept = {}, set()
    cfg = store.conf()
    with store.tx() as db:
        jid = jobs.current_id()
        if jid and not db.execute("SELECT 1 FROM jobs WHERE id=? AND state='running'", (jid,)).fetchone():
            raise ValueError('规划已超时，结果未写入')
        calendar = scheduling.calendars(db)
        active_members = {r[0] for r in db.execute("SELECT id FROM members WHERE role IN ('admin','member')")}
        online = {mid for mid,r in store.executor_status(db).items() if r['online']}
        assigned_count = {mid:0 for mid in online}
        existing = [dict(r) for r in db.execute("SELECT * FROM tasks").fetchall()]
        protected = {r['agent_task'] for r in db.execute('SELECT agent_task FROM human_tasks WHERE agent_task IS NOT NULL')}
        protected.update(r['ref_id'] for r in db.execute("SELECT ref_id FROM paper_links WHERE kind='agent'"))
        for r in db.execute('SELECT wait_tasks FROM human_tasks'):
            protected.update(json.loads(r['wait_tasks'] or '[]'))
        for t in existing:
            protected.update(item['task'] for item in json.loads(t['contract_used'] or '[]') if item['kind'] == 'agent')
        if not replan:
            # Existing tasks may have advanced while the model was generating.
            replan = bool(existing)
        by_id = {t["id"]: t for t in existing}
        by_title = {}
        for t in existing:
            by_title.setdefault(_norm(t["title"]), t)
        for t in rows:
            cur = None
            if replan:
                k = str(t["key"])
                if k.startswith("t") and k[1:].isdigit() and int(k[1:]) in by_id:
                    cur = by_id[int(k[1:])]
                elif _norm(t.get("title")) in by_title:
                    cur = by_title[_norm(t.get("title"))]
            if cur and cur["id"] in kept:
                cur = None
            if cur and (cur['id'] in protected or cur['status'] in ('done', 'cancelled')):
                key_to_id[t["key"]] = cur["id"]
                kept.add(cur["id"])
                continue
            who = by_name.get(t.get("assignee"))
            if calendar:
                who = who if who in active_members else None
            elif who not in online:
                who = min(online, key=lambda mid: (assigned_count[mid],mid)) if online else None
            need_confirm = bool(cfg.get("require_owner_confirm")) if require_confirm is None else bool(require_confirm)
            if cur:  # 原地更新: 正在进行或待验收的任务不改负责人; 未锁定的受阻任务在管理员重排时允许改派解卡
                keep_owner = cur.get('assignment_locked') or cur["status"] in ("doing", "review") or (cur["status"] == "blocked" and not replan)
                assignee = cur["assignee"] if keep_owner and cur["assignee"] else who
                unblocked = replan and cur["status"] == "blocked" and assignee != cur["assignee"]
                new_status = "todo" if unblocked else cur["status"]
                new_attempts = 0 if unblocked else (cur.get("attempts") or 0)
                new_blocked_at = None if unblocked else cur.get("blocked_at")
                reason = str(t.get("assign_reason") or "").strip()[:240] or cur.get("assign_reason") or decision_hub.explain_match(by_mid.get(assignee), t)
                cstate = cur.get("confirm_state") or "auto"
                if need_confirm and new_status == "todo" and not cur.get("started_at") and (assignee != cur["assignee"] or cstate == "auto"):
                    cstate = "pending"
                if assignee in assigned_count:assigned_count[assignee] += 1
                db.execute("UPDATE tasks SET title=?, detail=?, assignee=?, status=?, attempts=?, blocked_at=?, priority=?, est_min=?, owns=?, accept=?, assign_reason=?, confirm_state=? WHERE id=?",
                           (t.get("title") or cur["title"], t.get("detail", cur["detail"]), assignee, new_status, new_attempts, new_blocked_at,
                            ints(t.get("priority"), 5), ints(t.get("est_min"), 30),
                            json.dumps(json.loads(cur["owns"] or "[]") if cur["status"] != "todo" or cur["progress"] else (t.get("owns") or json.loads(cur["owns"] or "[]")), ensure_ascii=False),
                            t.get("accept", cur["accept"]), reason, cstate, cur["id"]))
                key_to_id[t["key"]] = cur["id"]
                kept.add(cur["id"])
            else:
                if who in assigned_count:assigned_count[who] += 1
                reason = str(t.get("assign_reason") or "").strip()[:240] or decision_hub.explain_match(by_mid.get(who), t)
                cstate = "pending" if (need_confirm and who is not None) else "auto"
                c = db.execute(
                    "INSERT INTO tasks(title,detail,assignee,priority,est_min,deps,owns,accept,assign_reason,confirm_state,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (t.get("title", ""), t.get("detail", ""), who, ints(t.get("priority"), 5), ints(t.get("est_min"), 30), "[]",
                     json.dumps(t.get("owns") or [], ensure_ascii=False), t.get("accept", ""), reason, cstate, time.time()))
                key_to_id[t["key"]] = c.lastrowid
                kept.add(c.lastrowid)
        old_ids = {f't{t["id"]}': t['id'] for t in existing}
        dependency_ids = {**old_ids, **key_to_id}
        contracts = []
        for t in rows:
            tid = key_to_id[t['key']]
            row = by_id.get(tid)
            if row and (tid in protected or row['status'] in ('done', 'cancelled')):
                continue
            if not row or (row['status'] == 'todo' and not row['progress'] and not row['started_at']):
                keys = list(dict.fromkeys(str(k) for k in (t.get('deps') or [])))
                hard_keys = list(dict.fromkeys(str(k) for k in (t.get('hard_deps') or [])))
                if any(k not in dependency_ids for k in keys) or any(k not in keys for k in hard_keys):
                    raise ValueError(f"任务「{t['title']}」的依赖或硬依赖无效")
                db.execute('UPDATE tasks SET deps=?, hard_deps=? WHERE id=?',
                           (json.dumps([dependency_ids[k] for k in keys]),
                            json.dumps([dependency_ids[k] for k in hard_keys]), tid))
            if isinstance(t.get('contract'), str) and len(t['contract'].strip()) >= 10:
                contracts.append((tid, t.get('title') or '', t['contract'].strip()))

        current = {r['id']: dict(r) for r in db.execute('SELECT id,deps,status,progress,assignment_locked,started_at FROM tasks')}
        graph = {tid: json.loads(t['deps'] or '[]') if t['status'] not in ('done', 'cancelled') else [] for tid, t in current.items()}
        retain = set(current) if not replan else kept | {
            tid for tid, t in current.items() if t['status'] != 'todo' or t['progress'] or t['started_at'] or t['assignment_locked']}
        retain.update(protected.intersection(current))
        pending = list(retain)
        while pending:
            for dep in graph[pending.pop()]:
                if dep in graph and dep not in retain:
                    retain.add(dep)
                    pending.append(dep)
        validate_dependencies({tid: graph[tid] for tid in retain})
        for tid in current.keys() - retain:
            db.execute('DELETE FROM tasks WHERE id=?', (tid,))
        alternatives = {}
        for t in rows:
            tid = key_to_id[t['key']]
            cur = by_id.get(tid, {})
            if tid not in protected and not cur.get('assignment_locked') and not cur.get('progress'):
                alternatives[tid] = [by_name.get(name) for name in (t.get('alternates') or [])]
        times = scheduling.apply_tasks(db, cfg, calendar, alternatives)
    import orchestration
    for tid, title, body in contracts:   # 规划写下的前提约定与架构约定同等效力, 直接生效
        try:
            orchestration.propose({"kind": "agent", "task_id": tid, "title": f"「{title[:60]}」的产出约定", "body": body}, None)
        except ValueError:
            pass
    store.set_cfg("architecture", plan.get("architecture") or store.conf()["architecture"])
    if plan.get("project_name"):
        store.set_cfg("project_name", plan["project_name"])
    # 规划完成即自动开始计时(已设截止时间或已开始的不动), 不需要管理员再点“开始计时”
    if not store.conf()["start_ts"]:
        store.set_cfg("start_ts", time.time())
        store.event(None, "clock", "规划完成, 自动开始计时")
    unassigned = [t.get("title") for t in rows if t.get("assignee") not in by_name]
    store.event(None, "plan", f"云端AI{'重排' if replan else '生成'} {len(rows)} 个任务" + (f", 未匹配成员: {unassigned}" if unassigned else ""))
    return {"tasks": len(rows), "unassigned": unassigned, **(times if calendar else {})}


def parse_plan(reply):
    """解析模型回复; 失败时把回复开头带进错误信息, 方便判断是模型没按格式输出还是被截断。"""
    try:
        plan = llm.extract_json(reply)
    except ValueError as e:
        raise ValueError(f"无法解析模型返回的JSON（{e}）。回复开头：{reply.strip()[:150]}")
    if isinstance(plan, list):
        plan = {"tasks": plan}
    if not isinstance(plan, dict) or not plan.get("tasks"):
        raise ValueError("规划结果没有任务。回复开头：" + reply.strip()[:150])
    import decision_hub
    plan = decision_hub.sanitize_plan(plan)
    rows = plan['tasks']
    if not isinstance(rows, list) or len(rows) > 100:
        raise ValueError('tasks 必须为任务数组，最多 100 项')
    keys = set()
    names = {m['name'] for m in store.rows("SELECT name FROM members WHERE role IN ('admin','member')")}
    for t in rows:
        if not isinstance(t, dict) or not isinstance(t.get('title'), str) or not t['title'].strip():
            raise ValueError('每个任务必须有标题')
        if names and t.get('assignee') not in names:
            raise ValueError('任务负责人必须使用现有成员姓名')
        for k in ('owns', 'deps', 'hard_deps', 'alternates'):
            if k in t and (not isinstance(t[k], list) or not all(isinstance(v, str) for v in t[k])):
                raise ValueError(k + ' 必须为字符串数组')
        if t.get('contract') is not None and not isinstance(t['contract'], str):
            raise ValueError('contract 必须为字符串')
        if t.get('key'):
            if str(t['key']) in keys:
                raise ValueError('任务 key 重复')
            keys.add(str(t['key']))
    validate_plan_paths(rows)
    return plan


def _chat_reporting(msgs):
    """调用模型并把阶段和实时输出上报给“规划监看”。"""
    jobs.report("等待模型响应", text="")
    first = []

    def on_progress(text, think):
        if not first and (text or think):
            first.append(1)
            jobs.report("模型生成中")
        jobs.report(text=text, think_chars=think)
    return llm.chat(msgs, max_tokens=16000, timeout=45, total=180, on_progress=on_progress)


def request_plan(msgs):
    """Retry only malformed/empty/truncated answers, never auth or billing errors."""
    msgs = list(msgs)
    for attempt in range(2):
        reply = ''
        try:
            reply = _chat_reporting(msgs)
            jobs.report('解析规划结果', text=reply)
            return parse_plan(reply)
        except (llm.IncompleteResponse, ValueError) as err:
            if attempt:
                raise ValueError(f'规划两次均未生成完整结果，原任务已保留。{err}') from err
            jobs.report('输出不完整，自动重试第 2 次', text='', think_chars=0)
            if reply:
                msgs.append({'role': 'assistant', 'content': reply[:2000]})
            msgs.append({'role': 'user', 'content': f'上次结果不可用：{str(err)[:250]}。请简短思考并立即输出完整 JSON，不要解释。只保留必要任务，每人约 2 个任务，detail 不超过 120 字，architecture 不超过 500 字。必须完整闭合。'})


def do_plan():
    if store.row("SELECT id FROM tasks LIMIT 1"):
        return do_replan("保留现有任务与代码，按当前进度优化规划")
    jobs.report("读取赛题与成员")
    ms, msgs = build_prompt()
    jobs.report("已发送给模型")
    plan = request_plan(msgs)
    jobs.report("写入任务与依赖")
    res = apply_plan(plan, ms)
    jobs.report("完成")
    return res


@bp.post("/api/admin/plan")
@member_required(admin=True)
def plan_start():
    if __import__('projects').is_research():
        return fail("这是科研 · 论文项目，请使用“AI 规划分工”生成章节写作、实验与检索任务", 409)
    if not store.conf()["brief"]:
        return fail("请先填写赛题说明 brief")
    jid, existing = jobs.start_planning("plan", do_plan)
    return ok(job_id=jid, existing=existing)


REPLAN_SYS = """你是黑客松团队的云端项目经理AI, 现在要根据当前进度重排任务, 保证按时交付。
只输出一个JSON对象, 不要任何解释、不要代码围栏, 格式与首次规划完全相同:
{"architecture":"(可省略, 省略表示不变)",
 "tasks":[{"key":"t12","title":"","detail":"","assignee":"成员姓名","est_min":30,"deps":["t3"],"hard_deps":[],"owns":["backend/"],"accept":"","priority":1,"contract":""}]}
规则:
1. 输入里每个任务有 key(形如 t<编号>)。想保留/调整某个未完成任务, 就原样使用它的 key; 新增任务用新 key(如 n1, n2)。
2. 只输出未完成的任务(已完成的不要输出; 它们可以出现在 deps 里, 用它们的 key)。
3. status 为 doing / blocked / review 的任务正在被队员处理: 必须保留(key 不变, 不要改负责人和 owns), 可以改 detail 来规避它受阻的原因(参见 last_note)。
4. 被卡住(blocked)的任务: 优先拆小、改用桩数据绕开依赖、或砍掉非必要部分, 不要原样照抄。
5. 不同任务的 owns 不得重叠; deps 只能引用本次输出的 key 或已完成任务的 key, 禁止循环依赖; 依赖链尽量浅, 能并行的不要串行。
6. detail 必须自包含(文件名、接口、字段、验收命令), 因为由本地AI自动执行。
7. 控制输出长度: 每个 detail 不超过 200 字, 总数不超过 {cap} 个任务。
""" + CONTRACT_RULE


def do_replan(note):
    jobs.report("读取当前进度")
    cfg = store.conf()
    ov = T.overview()
    ms = store.rows("SELECT id,name,skills,COALESCE(ai_experience,'') AS ai_experience,COALESCE(ai_endpoint,'') AS ai_endpoint FROM members WHERE role IN ('admin','member')")
    names = {m["id"]: m["name"] for m in ov["members"]}
    import orchestration
    live = orchestration.contract_map()
    tasks = [{"key": f"t{t['id']}", "title": t["title"], "assignee": names.get(t["assignee"]), "status": t["status"],
              "progress": t["progress"], "est_min": t["est_min"], "owns": t["owns"],
              "deps": [f"t{d}" for d in t["deps"]], "hard_deps": [f"t{d}" for d in t.get("hard_deps") or [] if isinstance(d, int)],
              "contract": (live.get(("agent", t["id"])) or {}).get("body", "")[:200],
              "mode": (t.get("flow") or {}).get("mode", ""), "last_note": (t.get("last_note") or "")[:120],
              "attempts": t.get("attempts") or 0, "detail": (t["detail"] or "")[:160]}
             for t in ov["tasks"] if t["status"] != "done"]
    done = [{"key": f"t{t['id']}", "title": t["title"], "owns": t["owns"]} for t in ov["tasks"] if t["status"] == "done"]
    state = {"项目所有者要求": __import__('projects').current()['instructions'], "剩余分钟": ov["remaining_min"], "架构": (cfg["architecture"] or "")[:1500], "管理员说明": note,
             "未完成任务": tasks, "已完成任务": done,
             "成员": [{"姓名": m["name"], "擅长知识与经验": m.get("skills", ""), "使用AI经验": m.get("ai_experience", ""), "人机终端端口": m.get("ai_endpoint", ""), "在线": m["online"]} for m in ov["members"]]}
    now = time.time()
    availability = scheduling.prompt_context(ov['members'], scheduling.project_end(cfg, now), now)
    state.update(availability)
    cap = max(8, len(tasks) + 4)
    msgs = [{"role": "system", "content": REPLAN_SYS.replace("{cap}", str(cap)) + (scheduling.PLAN_RULE if availability else '')},
            {"role": "user", "content": json.dumps(state, ensure_ascii=False)}]
    jobs.report("已发送给模型")
    plan = request_plan(msgs)
    res = apply_plan(plan, ms, replan=True)
    jobs.report("完成")
    return res


@bp.post("/api/admin/replan")
@member_required(admin=True)
def replan():
    if __import__('projects').is_research():
        return fail("科研 · 论文项目请使用“按进度调度”和“按截止时间排期”", 409)
    note = (request.get_json(silent=True) or {}).get("note", "")
    jid, existing = jobs.start_planning("replan", do_replan, note)
    return ok(job_id=jid, existing=existing)


@bp.post("/api/admin/dispatch")
@member_required(admin=True)
def dispatch_start():
    import dispatch
    if (request.get_json(silent=True) or {}).get("dry_run"):
        return ok(dry_run=True, moves=dispatch.balance_once(apply=False))
    return ok(job_id=jobs.start("dispatch", dispatch.do_dispatch))
