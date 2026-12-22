"""云端 AI 规划与实时重排，优先建立单执行者交付闭环。"""
import json
import re
import time

from flask import Blueprint, g, request

import jobs
import llm
import model_account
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
3. 精准匹配分工: 先选一位最对口的执行者形成首个交付闭环, 再按独立产物和成员经验安排额外分工, 写清 assign_reason; 最后{tail}分钟留给集成联调、部署与交付核对。
4. 按现有仓库和项目目标安排启动、部署及验收入口。合成数据仅用于明确标注的演练或测试，正式试点验收使用可核对的真实证据。
5. 任务粒度20-60分钟, 总数{lo}-{hi}个。
6. 默认单执行者优先: 先保证最小可交付闭环，仅当任务间无强数据依赖、文件所有权(owns)严格不重叠且产物具备独立可验收标准(accept/accept_items)时，才拆分为可并行分派的任务; 依赖链尽量浅(不超过3层), deps 只能引用已出现的 key, 禁止循环依赖。
7. 任务分配后可由对应负责人结合自身知识与使用AI的经验先确认并补充执行指导, 再交由其本地AI端口精细执行, 所以 detail 必须清晰自包含: 写清楚文件名、接口路径、字段、验收命令与边界约束。
8. 若作品含界面，architecture须写明受众、品牌方向、配色、中文字体回退、字级/间距和响应式规则。指定唯一的共享设计系统负责人，由其独占design-system.json或tokens.css；其他界面任务只读并复用，不能各造一套样式。detail须包含可运行的本地预览入口/命令及关键交互，accept须包含桌面和手机截图、加载/空/错误状态、视觉审阅修正。视觉设计是交付要求，不能只用HTTP200代替。
10. 有开工信息或项目资料时, 任务必须落到其中的具体要求、数据和截止时间上; 按成员擅长的领域分工, 不为了平均而错配。
9. 区分串行与并行: 被其他任务依赖的任务必须写 contract(100字内, 写清下游能直接依赖的接口/文件/字段/数据格式/默认值)。
   有了约定, 下游会在上游完成前用桩数据先行开工, 上游完成后系统自动安排复核。只有必须拿到真实产出才能做的依赖
   (联调、部署、基于真实数据的分析、对真实结果的评审)才写进 hard_deps(必须是 deps 的子集), 这类依赖仍严格串行。"""

GENERAL_SYS = """你是这个团队的项目助手。团队{n}人, 总可用时间约{mins}分钟。项目不一定是写代码, 可能是办活动、写方案、写报告或调研。
只输出一个JSON对象, 不要任何解释, 格式:
{"project_name":"", "tasks":[{"key":"t1","title":"","detail":"要做什么、交付什么","assignee":"成员姓名或AI","assign_reason":"40字内",
  "due_min":60, "est_min":40, "deps":[], "accept":"用一两句话写清怎样算完成", "priority":1, "exec":"human 或 web_ai"}]}
规则:
1. 不要输出 owns、代码目录、技术栈或命令。
2. 任务粒度20-90分钟, 总数{lo}-{hi}个; deps 只能引用已出现的 key, 禁止循环依赖。
3. 写方案、写报告、调研总结、起草文案这类文档任务可标 exec=web_ai; 需要人到场、沟通、采购或拍板的标 exec=human。
4. accept 用大白话写验收标准, 让负责人能直接判断是否完成。
5. 按成员擅长的领域分工, assign_reason 写明对应哪项能力; 没有人擅长的任务分给负担最轻的人并注明需要学习或外援。
6. 有开工信息或项目资料时, 任务必须落到其中的具体要求、题目、数据和截止时间上, 不写空泛的通用步骤。"""


CONTRACT_RULE = """8. 区分串行与并行: 被其他任务依赖的未完成任务写 contract(100字内, 下游可直接依赖的接口/文件/字段/数据格式/默认值),
   下游据此用桩先行; 输入里已有的 contract 若仍适用可省略不写。必须等真实产出的依赖(联调、部署、基于真实数据的分析)写进 hard_deps(deps 的子集)。"""


def work_minutes(cfg):
    """规划用的可用分钟数: 设了截止时间就按现在到截止算, 否则用固定时长。至少 30 分钟。"""
    if cfg.get("deadline_ts"):
        return max(30, int((cfg["deadline_ts"] - time.time()) / 60))
    return int(cfg["duration_min"])


def render_sys(kind="dev", **kw):
    # 不能用 str.format: 模板里有 JSON 花括号, format 会抛 KeyError
    s = GENERAL_SYS if kind == "general" else PLAN_SYS   # 第 06 段：通用项目不要求 owns、技术栈和验收命令
    for k, v in kw.items():
        s = s.replace("{%s}" % k, str(v))
    return s


def build_prompt(refs=None):
    cfg = store.conf()
    ms = store.rows("SELECT id,name,skills,COALESCE(ai_experience,'') AS ai_experience,COALESCE(ai_endpoint,'') AS ai_endpoint FROM members WHERE role IN ('admin','member')")
    n = len(ms) or 4
    now = time.time()
    availability = scheduling.prompt_context(ms, scheduling.project_end(cfg, now), now)
    return ms, [
        {"role": "system", "content": render_sys(kind=(__import__("projects").current() or {}).get("kind", "dev"), n=n, mins=work_minutes(cfg), tail=max(20, min(90, work_minutes(cfg) // 5)), lo=max(n, 4), hi=max(n * 3, 6))
         + (scheduling.PLAN_RULE if availability else '')},
        {"role": "user", "content": json.dumps({
            "项目目标": cfg["brief"], "项目分类": cfg["track"],
            "项目所有者要求": __import__('projects').current()['instructions'],
            "成员": [{"姓名": m["name"], "擅长知识与经验": m["skills"], "使用AI经验": m.get("ai_experience", ""), "常用AI工具": m.get("ai_endpoint", "")} for m in ms], **availability,
            **__import__('materials').context(),
            **({"团队记忆（过去项目的经验，仅供参考，以本项目要求为准）": [{"编号": f"M{r['id']}", "标题": r["title"], "内容": r["body"][:400]} for r in refs]} if refs else {})},
            ensure_ascii=False)}]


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


def _best_match(ms, active, task, load):
    """能力优先、负担其次：一项对口的特长抵得过手上多两件任务，但不会无限堆给同一个人。"""
    pool = [m for m in ms if m['id'] in active]
    if not pool:
        return None
    text = f"{task.get('skill', '')} {task.get('title', '')} {str(task.get('detail') or '')[:300]}".lower()

    def fit(m):
        skills = [s for s in re.split(r'[,，、;；/\s]+', f"{m.get('skills') or ''} {m.get('ai_experience') or ''}".lower()) if len(s) > 1]
        hits = 0.0
        for s in skills:
            if s in text:
                hits += 1
            elif not s.isascii():   # 中文按相邻两字比对：「数据处理」能对上「清洗数据」
                pairs = [s[i:i + 2] for i in range(len(s) - 1)]
                hits += .6 * (sum(p in text for p in pairs) > 0)
        return min(hits, 2)
    return min(pool, key=lambda m: (load.get(m['id'], 0) - 2.5 * fit(m), m['id']))['id']


def apply_plan(plan, ms, replan=False, require_confirm=None, expected_version=None, expected_state='active'):
    """把模型给的规划写入任务表。
    规划(replan=False): 清掉所有未完成任务重新生成(已完成的保留)。
    重排(replan=True): 不删除任何有进展的任务。key 为 t<id> 或标题相同的, 原地更新(保留编号、进度、状态和已写代码的归属);
                       模型没提到的 todo 任务才会被移除; doing/blocked/review 的任务即使没被提到也保留, 避免进度丢失、依赖断链。
    2.6.3: 完整校验跨人机依赖图(Agent/人工前置/硬依赖)、保护系统生成的「约定复核」、按项目状态与规划版本原子写回。"""
    import decision_hub
    import orchestration
    import projects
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

    # 第 08 段：通用项目里标 exec=human/web_ai 的任务建成人员任务，不进入电脑端执行队列
    human_rows = []
    if (projects.current() or {}).get('kind') == 'general' and not replan:
        human_rows = [t for t in rows if t.get('exec') in ('human', 'web_ai')]
        if human_rows and len(human_rows) < len(rows):
            moved = {t['key'] for t in human_rows}
            rows = [t for t in rows if t['key'] not in moved]
            for t in rows:
                t['deps'] = [d for d in (t.get('deps') or []) if d not in moved]
        elif human_rows:
            rows = []

    cur_proj = projects.current()
    if expected_state is not None and cur_proj and cur_proj.get("state", "active") != expected_state:
        raise ValueError("项目已暂停或结束，规划结果未写入")

    def ints(v, d):
        try:
            return int(v)
        except (TypeError, ValueError):
            return d
    key_to_id, kept = {}, set()
    cfg = store.conf()
    now = time.time()
    with store.tx() as db:
        jid = jobs.current_id()
        if jid and not db.execute("SELECT 1 FROM jobs WHERE id=? AND state='running'", (jid,)).fetchone():
            raise ValueError('规划已超时，结果未写入')
        if expected_state is not None:
            tx_state = store.get_cfg_in_tx(db, "project_state")
            if tx_state is not None and tx_state != expected_state:
                raise ValueError("项目已暂停或结束，规划结果未写入")
        cur_version = int(store.get_cfg_in_tx(db, "plan_version", 0) or 0)
        if expected_version is not None and cur_version != int(expected_version):
            raise ValueError(f"项目配置或规划版本已更新（当前 v{cur_version}，本次基于 v{expected_version}），较早的规划结果未写入")
        calendar = scheduling.calendars(db)
        active_members = {r[0] for r in db.execute("SELECT id FROM members WHERE role IN ('admin','member')")}
        assigned_count = {mid: 0 for mid in active_members}
        existing = [dict(r) for r in db.execute("SELECT * FROM tasks").fetchall()]
        recheck_map = {t['id']: info for t in existing if (info := orchestration.recheck_info(t))}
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
            if who not in active_members:   # 模型写错姓名：按能力和当前负担补位，不随便塞给在线的人
                who = _best_match(ms, active_members, t, assigned_count)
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
                if assignee in assigned_count:
                    assigned_count[assignee] += 1
                is_recheck = cur["id"] in recheck_map
                new_title = cur["title"] if is_recheck else (t.get("title") or cur["title"])
                new_detail = cur["detail"] if is_recheck else t.get("detail", cur["detail"])
                new_accept = cur["accept"] if is_recheck else t.get("accept", cur["accept"])
                new_owns = json.loads(cur["owns"] or "[]") if (is_recheck or cur["status"] != "todo" or cur["progress"]) else (t.get("owns") or json.loads(cur["owns"] or "[]"))
                db.execute("UPDATE tasks SET title=?, detail=?, assignee=?, status=?, attempts=?, blocked_at=?, priority=?, est_min=?, owns=?, accept=?, assign_reason=?, confirm_state=? WHERE id=?",
                           (new_title, new_detail, assignee, new_status, new_attempts, new_blocked_at,
                            ints(t.get("priority"), cur.get("priority") or 5), ints(t.get("est_min"), cur.get("est_min") or 30),
                            json.dumps(new_owns, ensure_ascii=False),
                            new_accept, reason, cstate, cur["id"]))
                key_to_id[t["key"]] = cur["id"]
                kept.add(cur["id"])
            else:
                if who in assigned_count:
                    assigned_count[who] += 1
                reason = str(t.get("assign_reason") or "").strip()[:240] or decision_hub.explain_match(by_mid.get(who), t)
                cstate = "pending" if (need_confirm and who is not None) else "auto"
                c = db.execute(
                    "INSERT INTO tasks(title,detail,assignee,priority,est_min,deps,owns,accept,assign_reason,confirm_state,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (t.get("title", ""), t.get("detail", ""), who, ints(t.get("priority"), 5), ints(t.get("est_min"), 30), "[]",
                     json.dumps(t.get("owns") or [], ensure_ascii=False), t.get("accept", ""), reason, cstate, now))
                key_to_id[t["key"]] = c.lastrowid
                kept.add(c.lastrowid)
                try:   # 第 35 步：新任务附上相关团队记忆（最多 3 条，标注来源）并记录引用
                    import evolution
                    _mt, _mi = evolution.attach_to_task(store.project_id(), {"id": c.lastrowid, "title": t.get("title", ""), "skill": t.get("skill", ""), "owns": t.get("owns") or []}, kind="plan", now=now)
                    if _mt:
                        db.execute("UPDATE tasks SET detail=? WHERE id=?", ((str(t.get("detail") or "") + chr(10) * 2 + _mt)[:6000], c.lastrowid))
                except Exception:
                    import logging; logging.exception("evolution plan hook failed")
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
                existing_waits = json.loads((row or {}).get('wait_human') or '[]')
                existing_hard = json.loads((row or {}).get('hard_deps') or '[]')
                if any(k not in dependency_ids for k in keys):
                    raise ValueError(f"任务「{t['title']}」的依赖或硬依赖无效")
                resolved_deps = [dependency_ids[k] for k in keys]
                resolved_hard = []
                for hk in hard_keys:
                    if hk in keys:
                        resolved_hard.append(dependency_ids[hk])
                    elif hk.startswith('h') and hk[1:].isdigit() and int(hk[1:]) in existing_waits:
                        resolved_hard.append(hk)
                    else:
                        raise ValueError(f"任务「{t['title']}」的依赖或硬依赖无效")
                # Preserve existing human hard_deps attached to this task's wait_human
                for eh in existing_hard:
                    s_eh = str(eh)
                    if s_eh.startswith('h') and s_eh[1:].isdigit() and int(s_eh[1:]) in existing_waits and s_eh not in resolved_hard:
                        resolved_hard.append(s_eh)
                # Protect required upstream dependency for system-generated 「约定复核」 tasks
                if tid in recheck_map:
                    rc = recheck_map[tid]
                    if rc['upstream_kind'] == 'agent':
                        if rc['upstream_id'] not in resolved_deps:
                            resolved_deps.append(rc['upstream_id'])
                        if rc['upstream_id'] not in resolved_hard:
                            resolved_hard.append(rc['upstream_id'])
                    elif rc['upstream_kind'] == 'human':
                        h_tag = f"h{rc['upstream_id']}"
                        if h_tag not in resolved_hard:
                            resolved_hard.append(h_tag)
                db.execute('UPDATE tasks SET deps=?, hard_deps=? WHERE id=?',
                           (json.dumps(list(dict.fromkeys(resolved_deps))),
                            json.dumps(list(dict.fromkeys(resolved_hard))), tid))
            if isinstance(t.get('contract'), str) and len(t['contract'].strip()) >= 10:
                contracts.append((tid, t.get('title') or '', t['contract'].strip()))

        current = {r['id']: dict(r) for r in db.execute('SELECT id,deps,wait_human,status,progress,assignment_locked,started_at FROM tasks')}
        human_wait_tasks = {r['id']: json.loads(r['wait_tasks'] or '[]')
                            for r in db.execute("SELECT id,wait_tasks FROM human_tasks WHERE status!='cancelled'")}
        graph = {tid: json.loads(t['deps'] or '[]') if t['status'] not in ('done', 'cancelled') else [] for tid, t in current.items()}
        retain = set(current) if not replan else kept | {
            tid for tid, t in current.items() if t['status'] != 'todo' or t['progress'] or t['started_at'] or t['assignment_locked']}
        retain.update(protected.intersection(current))
        retain.update(set(recheck_map).intersection(current))
        pending = list(retain)
        while pending:
            cur_tid = pending.pop()
            for dep in graph.get(cur_tid, ()):
                if dep in graph and dep not in retain:
                    retain.add(dep)
                    pending.append(dep)
            for hid in json.loads(current[cur_tid].get('wait_human') or '[]'):
                for dep in human_wait_tasks.get(hid, ()):
                    if dep in graph and dep not in retain:
                        retain.add(dep)
                        pending.append(dep)
        validate_dependencies({tid: graph[tid] for tid in retain})
        for tid in current.keys() - retain:
            db.execute('DELETE FROM tasks WHERE id=?', (tid,))
        # Full cross-graph validation: Agent tasks + Human tasks + Human gates + Hard dependencies
        orchestration.validate_full_graph(db)
        alternatives = {}
        for t in rows:
            tid = key_to_id[t['key']]
            cur = by_id.get(tid, {})
            if tid not in protected and not cur.get('assignment_locked') and not cur.get('progress'):
                alternatives[tid] = [by_name.get(name) for name in (t.get('alternates') or [])]
        times = scheduling.apply_tasks(db, cfg, calendar, alternatives)
        for tid, title, body in contracts:   # 规划写下的前提约定与架构约定同等效力, 同事务原子生效
            try:
                orchestration.propose({"kind": "agent", "task_id": tid, "title": f"「{title[:60]}」的产出约定", "body": body}, None, now=now, db=db)
            except ValueError:
                pass
        if plan.get("architecture"):
            store.set_cfg_in_tx(db, "architecture", plan["architecture"])
        cur_name = store.get_cfg_in_tx(db, "project_name", "未命名项目")
        if plan.get("project_name") and not replan and (not cur_name or cur_name == "未命名项目"):
            store.set_cfg_in_tx(db, "project_name", plan["project_name"])
        if not store.get_cfg_in_tx(db, "start_ts"):
            store.set_cfg_in_tx(db, "start_ts", now)
            db.execute("INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)",
                       (now, None, None, "clock", "规划完成, 自动开始计时"))
        new_version = store.bump_plan_version(db)
        unassigned = [t.get("title") for t in rows if t.get("assignee") not in by_name]
        db.execute("INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)",
                   (now, None, None, "plan",
                    f"云端AI{'重排' if replan else '生成'} {len(rows)} 个任务 (v{new_version})" + (f", 未匹配成员: {unassigned}" if unassigned else "")))
    for t in human_rows:   # 第 08 段：主事务提交后再建人员任务
        from humans.tasks import create_task
        try:
            create_task(dict(title=t.get('title', ''), detail=t.get('detail', ''), assignee=by_name.get(t.get('assignee')),
                             criteria=[x for x in str(t.get('accept') or '').splitlines() if x.strip()] or [f"完成「{t.get('title', '')}」"],
                             est_min=t.get('est_min'), priority=t.get('priority'), reason='AI 规划',
                             execution_mode='human' if t.get('exec') == 'human' else 'web_ai'), None, 'agent', True)
        except ValueError:
            import logging; logging.exception('plan human task failed')
    return {"tasks": len(rows) + len(human_rows), "unassigned": unassigned, "plan_version": new_version, **(times if calendar else {})}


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
    return llm.chat(msgs, max_tokens=16000, timeout=90, total=600, on_progress=on_progress)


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
    import projects
    proj = projects.current()
    if proj and proj.get("state", "active") != "active":
        raise ValueError("当前项目已暂停或结束，规划已取消")
    snap_version = int(store.conf().get("plan_version") or 0)
    jobs.report("读取项目说明与成员")
    import memory
    cfg = store.conf()
    refs = memory.relevant(f"{cfg.get('brief', '')} {cfg.get('track', '')} {proj.get('name', '') if proj else ''} {proj.get('instructions', '') if proj else ''}",
                           limit=5)   # 第 23 步：相关记忆作为规划参考
    ms, msgs = build_prompt(refs)
    jobs.report("已发送给模型")
    plan = request_plan(msgs)
    jobs.report("写入任务与依赖")
    res = apply_plan(plan, ms, expected_version=snap_version, expected_state="active")
    res["memory_refs"] = memory.brief_list(refs)
    if refs:
        store.event(None, "memory", "本次规划参考了记忆：" + "、".join(f"「{r['title']}」" for r in refs))
    jobs.report("完成")
    return res


@bp.post("/api/admin/plan")
@member_required(admin=True)
@model_account.requires_model
def plan_start():
    import projects
    if projects.is_research():
        return fail("这是科研 · 论文项目，请使用“AI 规划分工”生成章节写作、实验与检索任务", 409)
    proj = projects.current()
    if proj and proj.get("state", "active") != "active":
        return fail("当前项目已暂停或结束，不能发起规划", 409)
    body = request.get_json(silent=True) or {}
    if isinstance(body, dict) and "goal" in body:
        goal, request_id = body["goal"], body.get("request_id")
        if not isinstance(goal, str) or not 1 <= len(goal.strip()) <= 10000:
            return fail("请输入项目目标（最多 10000 字）")
        if not isinstance(request_id, str) or not re.fullmatch(r"[a-f0-9-]{36}", request_id):
            return fail("请重新打开项目目标表单后提交")
        try:
            jid, existing = jobs.start_planning("plan", do_plan, initial_goal=goal.strip(), request_id=request_id)
        except ValueError as exc:
            return fail(str(exc), 409)
        return ok(job_id=jid, existing=existing, goal_saved=True)
    if not str(store.conf()["brief"] or "").strip():
        return fail("请先填写项目目标", goal_required=True)
    jid, existing = jobs.start_planning("plan", do_plan)
    return ok(job_id=jid, existing=existing)


REPLAN_SYS = """你是这个团队的项目助手, 现在要根据当前进度重新安排任务, 保证按时交付。
只输出一个JSON对象, 不要任何解释、不要代码围栏, 格式与首次规划完全相同:
{"architecture":"(可省略, 省略表示不变)",
 "tasks":[{"key":"t12","title":"","detail":"","assignee":"成员姓名","est_min":30,"deps":["t3"],"hard_deps":[],"owns":["backend/"],"accept":"","priority":1,"contract":""}]}
规则:
1. 输入里每个任务有 key(形如 t<编号>)。想保留/调整某个未完成任务, 就原样使用它的 key; 新增任务用新 key(如 n1, n2)。
2. 只输出未完成的任务(已完成的不要输出; 它们可以出现在 deps 里, 用它们的 key)。
3. status 为 doing / blocked / review 的任务正在被队员处理: 必须保留(key 不变, 不要改负责人和 owns), 可以改 detail 来规避它受阻的原因(参见 last_note)。
4. 被卡住(blocked)的任务: 优先拆小、改用桩数据绕开依赖、或砍掉非必要部分, 不要原样照抄。
5. 默认单执行者。仅当任务之间无强数据依赖、owns 不重叠且产物可独立验收时才安排并行。deps 仅引用本次输出或已完成的任务，禁止循环依赖。
6. detail 必须自包含(文件名、接口、字段、验收命令), 因为由本地AI自动执行。
7. 控制输出长度: 每个 detail 不超过 200 字, 总数不超过 {cap} 个任务。
""" + CONTRACT_RULE


def do_replan(note):
    import projects
    proj = projects.current()
    if proj and proj.get("state", "active") != "active":
        raise ValueError("当前项目已暂停或结束，重排已取消")
    snap_version = int(store.conf().get("plan_version") or 0)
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
    state = {"项目所有者要求": proj['instructions'] if proj else '', "剩余分钟": ov["remaining_min"], "架构": (cfg["architecture"] or "")[:1500], "管理员说明": note,
             "未完成任务": tasks, "已完成任务": done,
             "成员": [{"姓名": m["name"], "擅长知识与经验": m.get("skills", ""), "使用AI经验": m.get("ai_experience", ""), "常用AI工具": m.get("ai_endpoint", ""), "在线": m["online"]} for m in ov["members"]]}
    now = time.time()
    availability = scheduling.prompt_context(ov['members'], scheduling.project_end(cfg, now), now)
    state.update(availability)
    cap = max(8, len(tasks) + 4)
    msgs = [{"role": "system", "content": REPLAN_SYS.replace("{cap}", str(cap)) + (scheduling.PLAN_RULE if availability else '')},
            {"role": "user", "content": json.dumps(state, ensure_ascii=False)}]
    jobs.report("已发送给模型")
    plan = request_plan(msgs)
    res = apply_plan(plan, ms, replan=True, expected_version=snap_version, expected_state="active")
    jobs.report("完成")
    return res


@bp.post("/api/admin/replan")
@member_required(admin=True)
@model_account.requires_model
def replan():
    import projects
    if projects.is_research():
        return fail("科研 · 论文项目请使用“按进度调度”和“按截止时间排期”", 409)
    proj = projects.current()
    if proj and proj.get("state", "active") != "active":
        return fail("当前项目已暂停或结束，不能发起重排", 409)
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
