"""云端 AI 人员任务规划。"""
import json

from flask import g, request

import jobs
import llm
import store
from auth import fail, member_required, ok
from .audit import audit
from .common import OPEN, bp, _criteria, _get, _load, _project_active, members, suggest
from .delegation import HUMAN_ACTION, auto_delegate, queue_agent
from .tasks import create_task

# ---------- 云端 AI 下发 ----------

HPLAN_SYS = """你是团队执行 Agent。用户直接委托目标：优先执行并交付一个最小可用成果，把可以在本地用已有材料完成的工作交给 Agent。
只有线下实测、缺少的非公开原始资料、授权、账号和必须由本人确认等工作才交给人。没有明确要求时不增加流程、调研、签名、扫描件、专家审核。
只输出一个 JSON 对象，不要任何解释:
{"tasks":[{"key":"h1","title":"","execution_mode":"agent|human","detail":"做什么、依赖哪份材料及是否已提供、成果放在哪里","role":"所需技能","assignee":"成员姓名","reviewer":"审核人姓名","deliverable":"交付物形式","criteria":["可客观核对的验收标准"],"need_files":1,"due_hours":24,"priority":1,"reason":"为什么分给此人，30字内"}]}
规则:
1. assignee 和 reviewer 只能使用成员列表里的姓名，两者不能相同；按技能匹配，并参考“当前人员待办”均衡负载；审核人优先选懂该领域的管理员。
2. 每个任务 1-3 条验收标准，必须客观可核对（格式、字段、文件路径、运行证据等），禁止“质量高”“效果好”这类无法判断的表述。
3. 需要文件交付的任务 need_files 至少为 1，并在 deliverable 写明文件格式。
4. 一份成果用一个任务，不要重复已有任务。全程最多 3 项；能沿用已有任务则返回空列表。不要将用户要求的单项交付拆成数个环节。"""


def do_plan(goal, actor):
    jobs.report('读取成员与现有任务')
    cfg = store.conf()
    import projects
    ms = members()
    load = _load()
    existing = [t['title'] for t in store.rows(f"SELECT title FROM human_tasks WHERE status IN {OPEN}")]
    agent_tasks = [t['title'] for t in store.rows("SELECT title FROM tasks WHERE status!='done' ORDER BY priority LIMIT 30")]
    payload = {'本次目标': goal, '项目说明': cfg.get('brief', ''), '项目所有者要求': (projects.current() or {}).get('instructions', ''),
               '成员': [{'姓名': m['name'], '技能': m['skills'], '角色': '管理员' if m['role'] == 'admin' else '成员',
                        '当前人员待办': load.get(m['id'], 0)} for m in ms],
               **__import__('materials').context(8000), '已有人员任务': existing, 'Agent 正在处理的任务(供参考, 不要重复)': agent_tasks}
    msgs = [{'role': 'system', 'content': HPLAN_SYS},
            {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}]
    jobs.report('等待模型响应')
    reply = llm.chat(msgs, max_tokens=8000, timeout=90, total=600,
                     on_progress=lambda text, think: jobs.report('模型生成中', text=text, think_chars=think))
    jobs.report('校验并写入任务', text=reply)
    plan = llm.extract_json(reply)
    occupied={t.strip().casefold() for t in existing+agent_tasks}
    rows = [t for t in (plan.get('tasks') or []) if isinstance(t, dict) and str(t.get('title') or '').strip()][:3]
    by_name = {m['name']: m['id'] for m in ms}
    created = []
    for t in rows:
        title = str(t['title']).strip()
        if title.casefold() in occupied:continue
        occupied.add(title.casefold())
        text=' '.join(str(t.get(k) or '') for k in ('title','detail','deliverable'))
        if any(word in text and word not in goal for word in ('专家意见','专家评审','签名','扫描件','签字','盖章','正式查重')):
            continue
        human=bool(HUMAN_ACTION.search(text)) or t.get('execution_mode')=='human'
        if human and not (t.get('detail') and t.get('deliverable') and _criteria(t.get('criteria'))):
            continue
        auto_a, auto_r, auto_reason = suggest(title, str(t.get('detail') or ''), str(t.get('role') or ''), ms, _load())
        a = by_name.get(t.get('assignee'), auto_a)
        r = by_name.get(t.get('reviewer'))
        if r is None or r == a:
            r = auto_r if auto_r != a else next((m['id'] for m in ms if m['id'] != a), None)
        crit = _criteria(t.get('criteria')) or [f"交付物符合要求：{str(t.get('deliverable') or title)[:150]}"]
        reason = str(t.get('reason') or '').strip()[:120] if t.get('assignee') in by_name else '模型给出的负责人无效，' + auto_reason
        ident=create_task(dict(t,title=title,criteria=crit,assignee=a,reviewer=r,execution_mode='human' if human else 'auto',
                               reason='AI：'+(reason or auto_reason)),actor,'ai',admin=True)
        created.append(ident)
        if not human:queue_agent(_get(ident),{'auto_submit':True,'independent_review':True},actor)
    auto_delegate()
    audit('task.plan', 'plan', {'goal': goal[:500], 'tasks': created}, actor)
    jobs.report('完成')
    return {'tasks': len(created), 'ids': created}


@bp.post('/api/human/plan')
@member_required(admin=True)
def human_plan():
    if not _project_active():
        return fail('当前项目已暂停或结束', 409)
    goal = str((request.get_json(silent=True) or {}).get('goal') or '').strip()[:4000]
    if not goal:
        return fail('请描述这次需要人员完成的目标')
    if not store.conf().get('relay_url'):
        return fail('尚未配置模型，请先在设置中填写上游模型；也可以手动新建任务，系统会按技能自动分配')
    return ok(job_id=jobs.start('human_plan', do_plan, goal, g.me['id']))

