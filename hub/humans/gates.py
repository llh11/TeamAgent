"""人工前置事项（先决条件门禁）：创建、阻塞计算与取消。"""
import json
import time

from flask import g, request

import store
from auth import fail, member_required, ok
from .audit import audit
from .common import bp, _criteria, _get, _int, _is_admin, _json, _names, _project_active

# ---------- 前置事项(先决条件) ----------
# 有些工作必须由人先确认, 其他任务才值得开工: 预算、时间安排、选题备案、数据授权、伦理、算力与账号、导师确认。
# 前置事项就是带 gate 标记的人员任务, 走同样的提交与审核; 审核通过(或取消)前, 被它阻塞的 Agent 任务不会派发,
# 被它阻塞的人员任务在编排中排在它之后。gate_scope=all 时阻塞全部尚未开工的任务, 之后新建的任务也会等待它。
GATE_TEMPLATES = {
    'topic': {'title': '选题备案', 'role': '项目负责人', 'deliverable': '备案截图或回执', 'need_files': 1, 'est_min': 60,
              'criteria': ['确定研究问题、赛道与预期成果', '确定主要数据来源', '已在赛事或学校系统完成备案（附截图或回执）']},
    'budget': {'title': '预算确认', 'role': '预算与报销', 'deliverable': '预算表与确认截图', 'need_files': 1, 'est_min': 60,
               'criteria': ['列出算力、数据、差旅、版面费等预算项与金额', '写明经费来源与报销方式', '指导教师或负责人已确认（附截图或签字页）']},
    'schedule': {'title': '时间安排确认', 'role': '项目管理', 'deliverable': '时间表', 'need_files': 0, 'est_min': 45,
                 'criteria': ['确认每位成员可投入的时段与总工时', '确认关键节点日期（选题备案、过程检查点、提交截止）', '时间表已发到团队对话或资料库']},
    'compute': {'title': '算力与账号资源确认', 'role': '算力与账号', 'deliverable': '资源清单', 'need_files': 0, 'est_min': 45,
                'criteria': ['确认可用的 GPU/云资源与模型 API 额度', '账号与权限已发放给需要的成员', '记录资源到期时间与使用上限']},
    'data_auth': {'title': '数据授权与合规确认', 'role': '数据', 'deliverable': '授权与脱敏说明', 'need_files': 1, 'est_min': 90,
                  'criteria': ['列出每个数据集的来源、许可与使用范围', '非公开数据已取得授权（附邮件或协议截图）', '涉及个人信息时写明脱敏方案']},
    'ethics': {'title': '伦理审查与知情同意', 'role': '伦理', 'deliverable': '审批意见或豁免说明', 'need_files': 1, 'est_min': 120,
               'criteria': ['确认研究是否涉及人类受试者或个人信息', '已取得伦理审批或豁免说明（附文件）', '知情同意书模板已定稿（如需要）']},
    'advisor': {'title': '指导教师确认研究方案', 'role': '指导教师沟通', 'deliverable': '确认记录', 'need_files': 1, 'est_min': 60,
                'criteria': ['向指导教师说明研究问题、方法与分工', '记录指导意见与需要调整之处', '指导教师已确认（附聊天或邮件截图）']},
}
GATE_SCOPES = {'all': '阻塞本项目尚未开工的任务', 'paper': '阻塞本论文尚未开工的任务', 'some': '只阻塞指定任务'}
GATE_OPEN = ('todo', 'doing', 'submitted', 'rework', 'rejected')   # 驳回的前置事项仍然挡住后续工作, 需重新安排


def gate_label(gate):
    return (GATE_TEMPLATES.get(gate) or {}).get('title', '前置事项') if gate else ''


def gate_waits(kind, tasks, db=None):
    """计算尚未开工的任务正在等待哪些人工先决条件。"""
    waiting = [t for t in tasks if t['status'] in ('todo', 'blocked') and not
               (t.get('started_at') or t.get('started') or t.get('progress') or t.get('gate'))]
    if not waiting:
        return {}
    select = store.rows if db is None else db.execute
    gates = {h['id']: h['gate_scope'] for h in select(
        "SELECT id,gate_scope FROM human_tasks WHERE gate!='' AND status IN (?,?,?,?,?)", GATE_OPEN)}
    if not gates:
        return {}
    project_gates = {hid for hid, scope in gates.items() if scope == 'all'}
    paper_gates = {}
    delegated = {}
    if kind == 'agent':
        delegated = {r['agent_task']: _json(r['deps'], []) for r in select(
            "SELECT agent_task,deps FROM human_tasks WHERE agent_state='running' AND agent_task IS NOT NULL")}
    if 'paper' in gates.values():
        sql = ("SELECT t.ref_id AS tid,g.ref_id AS hid FROM paper_links t JOIN paper_links g "
               "ON t.paper_id=g.paper_id WHERE t.kind=? AND g.kind='human' AND g.category='gate'")
        if delegated:
            sql += (" UNION SELECT h.agent_task AS tid,g.ref_id AS hid FROM human_tasks h JOIN paper_links t "
                    "ON t.ref_id=h.id AND t.kind='human' JOIN paper_links g ON g.paper_id=t.paper_id "
                    "WHERE h.agent_state='running' AND h.agent_task IS NOT NULL AND g.kind='human' AND g.category='gate'")
        for row in select(sql, (kind,)):
            if gates.get(row['hid']) == 'paper':
                paper_gates.setdefault(row['tid'], set()).add(row['hid'])
    field = 'deps' if kind == 'human' else 'wait_human'
    return {t['id']: sorted(project_gates | paper_gates.get(t['id'], set()) |
                            (set([*_json(t.get(field), []), *delegated.get(t['id'], [])]) & gates.keys())) for t in waiting}


def dependency_waits(t, db=None, statuses=None):
    if t.get('started') or t['status'] in ('approved', 'cancelled', 'rejected'):
        return []
    select = store.rows if db is None else db.execute
    waiting = []
    for kind, table, field, terminal in (('human', 'human_tasks', 'deps', ('approved', 'cancelled')),
                                         ('agent', 'tasks', 'wait_tasks', ('done',))):
        ids = _json(t.get(field), [])
        if not ids:
            continue
        states = statuses[kind] if statuses is not None else {
            r['id']: r['status'] for r in select(f"SELECT id,status FROM {table} WHERE id IN ({','.join('?' for _ in ids)})", ids)
        }
        waiting.extend(dict(kind=kind, id=tid, status=states.get(tid) or 'missing')
                       for tid in ids if states.get(tid) not in terminal)
    return waiting


def _start_problem(t, db=None):
    if gate_waits('human', [t], db).get(t['id']):
        return '请等待人工前置事项审核通过或取消'
    waiting = dependency_waits(t, db)
    if any(item['status'] in ('missing', 'cancelled') for item in waiting):
        return '上游任务已取消或不存在，请调整依赖'
    if waiting:
        return '请等待上游任务完成'
    return None


def validate_dependencies(db, tid):
    human = [dict(row) for row in db.execute('SELECT * FROM human_tasks')]
    agent = [dict(row) for row in db.execute('SELECT * FROM tasks')]
    graph = {}
    for kind, rows, prerequisites in (('human', human, (('human', 'deps'), ('agent', 'wait_tasks'))),
                                      ('agent', agent, (('agent', 'deps'), ('human', 'wait_human')))):
        gates = gate_waits(kind, rows, db)
        for row in rows:
            graph[(kind, row['id'])] = [(source, x) for source, field in prerequisites for x in _json(row.get(field), [])]
            graph[(kind, row['id'])].extend(('human', gate) for gate in gates.get(row['id'], ()))
    target = ('human', tid)
    visited, pending = set(), graph.get(target, []).copy()
    while pending:
        node = pending.pop()
        if node == target:
            raise ValueError('任务依赖成环，请检查人员任务和 Agent 任务的上游关系')
        if node not in visited:
            visited.add(node)
            pending.extend(graph.get(node, ()))


def apply_gate(db, hid, blocks, blocks_human):
    for table, field, started, ids in (('tasks', 'wait_human', 'started_at', blocks),
                                       ('human_tasks', 'deps', 'started', blocks_human)):
        for tid in list(dict.fromkeys(_int(x) for x in ids if _int(x)))[:200]:
            eligible = "AND gate=''" if table == 'human_tasks' else 'AND progress=0'
            t = db.execute(f"SELECT {field} FROM {table} WHERE id=? AND status IN ('todo','blocked') AND {started} IS NULL {eligible}",
                           (tid,)).fetchone()
            if not t:
                raise ValueError(f'任务 #{tid} 不存在或已经开工，请刷新可选任务')
            deps = _json(t[field], [])
            db.execute(f'UPDATE {table} SET {field}=? WHERE id=?', (json.dumps(deps + [hid]), tid))


def gate_blocking(tasks=None):
    """每个前置事项正在挡住的 Agent 任务与人员任务编号。"""
    import tasks as T
    tasks = T.all_tasks() if tasks is None else tasks
    out = {}
    for t in tasks:
        if t['status'] != 'done':
            for h in t.get('waiting_human') or []:
                out.setdefault(h, {'agent': [], 'human': []})['agent'].append(t['id'])
    for tid, waits in gate_waits('human', store.rows('SELECT * FROM human_tasks')).items():
        for h in waits:
            out.setdefault(h, {'agent': [], 'human': []})['human'].append(tid)
    return out




@bp.get('/api/human/gates')
@member_required()
def gates_list():
    from .tasks import _task_view
    """前置事项: 模板、现有前置事项及其正在挡住的任务, 以及可以选择挂上的任务。"""
    import tasks as T
    names = _names()
    all_tasks = T.all_tasks()
    blocking = gate_blocking(all_tasks)
    rows = []
    for t in store.rows("SELECT * FROM human_tasks WHERE gate!='' ORDER BY CASE WHEN status IN ('approved','cancelled') THEN 1 ELSE 0 END, id DESC"):
        v = _task_view(t, names)
        b = blocking.get(t['id']) or {'agent': [], 'human': []}
        v.update(blocks_agent=b['agent'], blocks_human=b['human'], open=t['status'] in GATE_OPEN, scope_label=GATE_SCOPES.get(t['gate_scope'], ''))
        rows.append(v)
    pid = request.args.get('paper_id', type=int)
    linked = None if pid is None else _paper_task_ids(pid)
    if linked is not None:
        rows = [t for t in rows if t['id'] in linked['human']]
    agent = [{'id': t['id'], 'title': t['title'], 'status': t['status'], 'assignee_name': names.get(t['assignee'], '未分配')}
             for t in all_tasks if t['status'] in ('todo', 'blocked') and not (t['started_at'] or t['progress'])
             and (linked is None or t['id'] in linked['agent'])]
    human = [h for h in store.rows("SELECT id,title,status FROM human_tasks WHERE gate='' AND status='todo' AND started IS NULL ORDER BY id")
             if linked is None or h['id'] in linked['human']]
    scopes = {k: v for k, v in GATE_SCOPES.items() if k == 'some' or k == ('paper' if pid else 'all')}
    return ok(templates=GATE_TEMPLATES, scopes=scopes, gates=rows, candidates={'agent': agent, 'human': human},
              can_create=_can_gate(pid), active=_project_active())


def _paper_task_ids(pid):
    rows = store.rows('SELECT kind,ref_id FROM paper_links WHERE paper_id=?', (pid,))
    return {kind: {r['ref_id'] for r in rows if r['kind'] == kind} for kind in ('agent', 'human')}


def _can_gate(pid):
    if pid is not None:
        import papers
        p = papers._paper(pid)
        return bool(p and p['status'] != 'deleted' and papers._can_manage(p))
    return _is_admin()


@bp.post('/api/human/gates')
@member_required()
def gates_create():
    from .tasks import create_task
    """新建前置事项: 按模板(可改)或自定义标题与验收标准, 指定阻塞范围。"""
    if not _project_active():
        return fail('当前项目已暂停或结束，不能新建前置事项', 409)
    d = request.get_json(silent=True) or {}
    pid = _int(d.get('paper_id'))
    if ('paper_id' in d and not pid) or not _can_gate(pid):
        return fail('只有管理员或论文发起人可以设置前置事项', 403)
    if pid:
        import papers
        if papers._paper(pid)['status'] != 'active':
            return fail('当前论文处于只读状态', 409)
    scope = d.get('scope') or ('paper' if pid else 'all')
    if scope not in ('some', 'paper' if pid else 'all'):
        return fail('无效的阻塞范围')
    selection = {key: d.get(key) or [] for key in ('blocks', 'blocks_human')}
    if scope == 'some':
        if any(not isinstance(v, list) or len(v) > 200 or any(not _int(x) for x in v) for v in selection.values()):
            return fail('请选择有效的任务编号')
        if not any(selection.values()):
            return fail('请至少选择一个需要等待的任务')
        if pid:
            linked = _paper_task_ids(pid)
            if any(_int(x) not in linked[kind] for kind, key in [('agent', 'blocks'), ('human', 'blocks_human')] for x in selection[key]):
                return fail('只能为当前论文的工作项设置前置事项', 403)
    key = str(d.get('template') or '')
    tpl = GATE_TEMPLATES.get(key, {})
    body = {k: d.get(k) if d.get(k) not in (None, '', []) else tpl.get(k) for k in ('title', 'role', 'deliverable', 'criteria', 'need_files', 'est_min')}
    body.update(detail=d.get('detail') or '必须先由人确认的先决步骤。审核通过前，被它阻塞的 Agent 任务不会派发，人员任务排在它之后。',
                assignee=d.get('assignee'), reviewer=d.get('reviewer'), priority=d.get('priority') or 2,
                due_hours=d.get('due_hours'), due_ts=d.get('due_ts'), gate=key if tpl else 'custom',
                gate_scope=scope, reason='前置事项', **selection)
    try:
        link = dict(paper_id=pid, category='gate', hours=max(0.25, (_int(body['est_min'], 0) or 60) / 60), reason='前置事项') if pid else None
        hid = create_task(body, g.me['id'], 'manual', True, paper_link=link)
    except ValueError as e:
        return fail(str(e))
    b = gate_blocking().get(hid) or {'agent': [], 'human': []}
    store.event(g.me['id'], 'human', f"新增前置事项「{body['title']}」，{GATE_SCOPES[body['gate_scope']]}")
    return ok(task_id=hid, blocks_agent=b['agent'], blocks_human=b['human'])


@bp.post('/api/human/gates/<int:tid>/cancel')
@member_required()
def gates_cancel(tid):
    from .tasks import _closed
    t = _get(tid)
    if not t or not t['gate']:
        return fail('前置事项不存在', 404)
    linked = store.row("SELECT paper_id FROM paper_links WHERE kind='human' AND category='gate' AND ref_id=?", (tid,))
    if not (_is_admin() or (linked and t['gate_scope'] != 'all' and _can_gate(linked['paper_id']))):
        return fail('只有管理员或论文发起人可以取消该前置事项', 403)
    with store.tx() as db:
        if not db.execute("UPDATE human_tasks SET status='cancelled',updated=? WHERE id=? AND status IN (?,?,?,?,?)",
                          (time.time(), tid, *GATE_OPEN)).rowcount:
            return fail('前置事项已结束', 409)
        db.execute("UPDATE human_submissions SET state='superseded' WHERE task_id=? AND state='pending'", (tid,))
    audit('task.edit', f'task:{tid}', {'status': 'cancelled', 'gate': t['gate']})
    _closed(tid)
    return ok()

