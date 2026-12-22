"""任务编排: 把 Agent 任务与人员任务放进同一张依赖图, 区分串行与并行, 并用“前提约定”让串行链保持高效。

- 节点: Agent 任务 a<id>(tasks 表) 与人员任务 h<id>(human_tasks 表)。
- 边: Agent 依赖(tasks.deps)、Agent 等人员(tasks.wait_human)、人员等人员(human_tasks.deps)、人员等 Agent(human_tasks.wait_tasks)。
- 并行: 没有未完成的前置, 或前置已由前提约定覆盖, 可以与同一批任务同时进行。
- 串行: 必须等前置完成。单前驱、单后继首尾相连的一段称为“串行链”, 链上每次交接都是潜在的等待。
- 前提约定(contracts 表): 上游先写下“下游可以依赖什么”——接口签名、文件与字段、数据格式、默认方案与假设。
  约定生效后下游不再等上游完成, 按约定(桩/模拟数据)先行开工; 上游完成即兑现。下游若先于上游完成,
  自动生成一个依赖上游真实产出的“约定复核”任务, 把桩替换为真实实现。
  tasks.hard_deps 里的依赖(联调、部署、基于真实数据的分析等)必须等真实产出, 约定不能替代。
- 默认生效: 上游负责人本人或管理员提出的约定立即生效; Agent 或其他成员提出的约定需要上游负责人确认,
  设置了默认生效时间且到期没人拒绝的, 自动生效, 串行链不会因为等人确认而停摆。
- 关键路径用 CPM 计算: 普通依赖为“完成-开始”, 约定覆盖或已可先行的依赖为“开始-开始”。
  CPM 不考虑同一成员的并发上限, 资源约束下的预计完成时间仍以看板 forecast 为准。analyze_graph() 是纯函数, 便于单测。
- /api/me/todo 汇总所有进行中项目里“需要我本人处理”的事项, 供本地桌面提醒窗和网页使用。"""
import json
import re
import time

from flask import Blueprint, g, request

import store
from auth import fail, member_required, ok

bp = Blueprint('orchestration', __name__)
RECHECK_TITLE_RE = re.compile(r'^\[约定复核\]\s*#(\d+)\s+对照(#|人员\s+)(\d+)')
STATES = {'proposed': '待确认', 'agreed': '已生效', 'fulfilled': '已兑现', 'rejected': '已拒绝', 'withdrawn': '已撤回'}
LIVE = ('proposed', 'agreed')
HUMAN_DONE = ('approved', 'cancelled')
HUMAN_OPEN = ('todo', 'doing', 'submitted', 'rework')
HUMAN_EST = 120          # 人员任务没有填工时时按 2 小时估
DEFAULT_HOURS = {'agent': 0.5, 'human': 4.0}   # 未确认的约定多久后默认生效
MAX_BODY, MAX_ASSUME = 4000, 8
EPS = 0.5                # 富余小于半分钟视为关键路径
KIND_LABEL = {'agent': 'Agent 任务', 'human': '人员任务'}


def _json(v, default):
    if isinstance(v, (list, dict)):
        return v
    try:
        return json.loads(v) if v else default
    except (TypeError, ValueError):
        return default


def _int(v, default=None):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _names():
    return {m['id']: m['name'] for m in store.rows('SELECT id,name FROM members')}


# ---------- 前提约定 ----------

def effective(c, now=None):
    """约定是否已经可以让下游先行: 已生效, 或待确认但默认生效时间已到。"""
    if not c:
        return False
    if c['state'] == 'agreed':
        return True
    return c['state'] == 'proposed' and bool(c.get('default_ts')) and (now or time.time()) >= c['default_ts']


def contract_ok(task_id, dep_id, db=None, now=None):
    """判断 Agent 任务 dep_id 是否已有生效的前提约定可供下游 task_id 先行开工。"""
    now = now or time.time()
    if db is not None:
        row = db.execute("SELECT state, default_ts FROM contracts WHERE kind='agent' AND task_id=? AND state IN ('proposed','agreed') ORDER BY id DESC LIMIT 1",
                         (int(dep_id),)).fetchone()
        c = dict(row) if row else None
    else:
        c = contract_map().get(('agent', int(dep_id)))
    return effective(c, now)


def contract_map(db=None):
    """每个上游(kind, task_id)当前有效的那一份约定(待确认或已生效, 取最新)。"""
    out = {}
    select = db.execute if db is not None else store.rows
    for row in select("SELECT * FROM contracts WHERE state IN ('proposed','agreed') ORDER BY id"):
        c = dict(row)
        out[(c['kind'], c['task_id'])] = c
    return out


def view(c, names=None, now=None):
    names = names if names is not None else _names()
    now = now or time.time()
    v = dict(c)
    v['assumptions'] = _json(c.get('assumptions'), [])
    v['state_label'] = STATES.get(c['state'], c['state'])
    v['effective'] = effective(c, now)
    v['by_default'] = c['state'] == 'proposed' and v['effective']
    v['creator'] = (names.get(c['created_by'], '已移除成员') + (' 的 Agent' if c.get('created_agent') else '')) if c.get('created_by') else '云端AI'
    v['agreed_name'] = names.get(c['agreed_by'], '') if c.get('agreed_by') else ''
    v['kind_label'] = KIND_LABEL.get(c['kind'], c['kind'])
    return v


def _brief(c, title):
    return {'contract': c['id'], 'kind': c['kind'], 'task': c['task_id'], 'title': title, 'name': c['title'],
            'version': c['version'], 'body': c['body'][:MAX_BODY], 'assumptions': _json(c['assumptions'], [])}


def _hard(t):
    return {str(x) for x in _json(t.get('hard_deps'), [])}


def annotate(tasks, db=None, now=None):
    """tasks.all_tasks() 调用: 给每个 Agent 任务标出由前提约定满足的前置。
    contract_ok = 按约定可先行的 Agent 依赖编号; contract_human = 按约定可先行的人员任务编号;
    contract_deps = 交给执行器的约定正文(上游、版本、接口与假设)。"""
    for t in tasks:
        t['contract_ok'], t['contract_human'], t['contract_deps'] = [], [], []
    try:
        cmap = contract_map(db)
    except Exception:  # noqa: BLE001 旧库还没有 contracts 表时不影响调度
        return tasks
    if not cmap:
        return tasks
    now = time.time() if now is None else now
    by_id = {t['id']: t for t in tasks}
    htitles = {}
    if any(k == 'human' for k, _ in cmap):
        select = db.execute if db is not None else store.rows
        htitles = {r['id']: r['title'] for r in select('SELECT id,title FROM human_tasks')}
    for t in tasks:
        if t['status'] == 'done':
            continue
        hard = _hard(t)
        for d in t.get('deps_eff', t['deps']):
            u = by_id.get(d)
            c = cmap.get(('agent', d))
            if u and u['status'] != 'done' and str(d) not in hard and effective(c, now):
                t['contract_ok'].append(d)
                t['contract_deps'].append(_brief(c, u['title']))
        for h in t.get('waiting_human') or []:
            c = cmap.get(('human', h))
            if h not in t.get('gate_wait', []) and f'h{h}' not in hard and effective(c, now):
                t['contract_human'].append(h)
                t['contract_deps'].append(_brief(c, htitles.get(h, f'人员任务 {h}')))
    return tasks


def _upstream(kind, tid, db=None):
    select = (lambda sql, args: db.execute(sql, args).fetchone()) if db is not None else store.row
    if kind == 'agent':
        r = select('SELECT id,title,assignee,status FROM tasks WHERE id=?', (tid,))
        return (dict(r) if r else None), bool(r and r['status'] == 'done')
    r = select('SELECT id,title,assignee,status FROM human_tasks WHERE id=?', (tid,))
    return (dict(r) if r else None), bool(r and r['status'] in HUMAN_DONE)


def _can_decide(c, actor, admin):
    """确认或拒绝约定: 上游负责人本人或管理员(Agent 身份不行, 约定是对人的承诺)。"""
    up, _ = _upstream(c['kind'], c['task_id'])
    return admin or bool(up and up['assignee'] == actor)


def _audit(kind, cid, detail, actor):
    try:
        import humans
        humans.audit(kind, f'contract:{cid}', detail, actor)
    except Exception:  # noqa: BLE001 审计失败不影响编排
        pass


def propose(d, actor, admin=False, agent=False, now=None, db=None):
    """新建或修订上游任务的前提约定。返回约定 id。
    上游负责人本人(非 Agent)或管理员提出: 立即生效; 其他人或 Agent 提出: 待确认, 到 default_ts 无人拒绝则默认生效。"""
    now = now or time.time()
    kind = 'human' if d.get('kind') == 'human' else 'agent'
    tid = _int(d.get('task_id', d.get('task')))
    up, done = _upstream(kind, tid, db=db) if tid else (None, False)
    if not up:
        raise ValueError('上游任务不存在')
    if done:
        raise ValueError('上游任务已完成，下游可以直接使用真实产出，不需要再写约定')
    title = str(d.get('title') or '').strip()[:120] or f"「{up['title'][:60]}」的产出约定"
    body = str(d.get('body') or '').strip()[:MAX_BODY]
    if len(body) < 10:
        raise ValueError('请写清约定内容（至少 10 个字）：接口/文件/字段/数据格式，以及下游可以先按什么开工')
    raw = d.get('assumptions')
    raw = raw.splitlines() if isinstance(raw, str) else raw if isinstance(raw, list) else []
    assumptions = [str(x).strip()[:200] for x in raw if str(x).strip()][:MAX_ASSUME]
    owner = actor is not None and up['assignee'] == actor
    # 上游负责人本人、管理员, 或上游负责人的 Agent 为自己的 Agent 任务发布接口: 是上游自己的承诺, 立即生效。
    # 关于人员任务的约定要人来兑现, 即使由负责人的 Agent 提出也需本人确认。actor=None: 云端 AI 规划写入, 与架构约定同等效力。
    agreed = actor is None or (not agent and (admin or owner)) or (agent and owner and kind == 'agent')
    hours = d.get('default_hours')
    hours = DEFAULT_HOURS[kind] if hours in (None, '') else max(0.25, min(72.0, float(hours)))
    default_ts = None if agreed or not hours else now + hours * 3600

    def _write(conn):
        cur = conn.execute("SELECT * FROM contracts WHERE kind=? AND task_id=? AND state IN ('proposed','agreed') ORDER BY id DESC LIMIT 1",
                           (kind, tid)).fetchone()
        state = 'agreed' if agreed else 'proposed'
        if cur and cur['body'] == body and cur['title'] == title and _json(cur['assumptions'], []) == assumptions \
                and (cur['state'] == 'agreed' or not agreed):
            return cur['id'], cur['version'], state, True
        if cur and cur['state'] == 'agreed' and not (actor is None or admin or owner):
            raise PermissionError('约定已确认生效，仅上游任务负责人或管理员可修订')
        if cur:
            cid, version = cur['id'], cur['version'] + 1
            # 第 17 步：保留上一版本，供“约定被修改”提醒说明改了哪些字段
            conn.execute('INSERT OR IGNORE INTO contract_versions(contract_id,version,title,body,assumptions,ts) VALUES(?,?,?,?,?,?)',
                         (cid, cur['version'], cur['title'], cur['body'], cur['assumptions'], now))
            conn.execute('UPDATE contracts SET title=?,body=?,assumptions=?,state=?,version=?,default_ts=?,created_by=?,created_agent=?,'
                         'agreed_by=?,agreed_ts=?,note=?,updated=? WHERE id=?',
                         (title, body, json.dumps(assumptions, ensure_ascii=False), state, version, default_ts, actor, int(bool(agent)),
                          actor if agreed else None, now if agreed else None, str(d.get('note') or '')[:300], now, cid))
        else:
            version = 1
            cid = conn.execute('INSERT INTO contracts(kind,task_id,title,body,assumptions,state,version,default_ts,created_by,created_agent,'
                               'agreed_by,agreed_ts,note,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                               (kind, tid, title, body, json.dumps(assumptions, ensure_ascii=False), state, version, default_ts, actor,
                                int(bool(agent)), actor if agreed else None, now if agreed else None, str(d.get('note') or '')[:300],
                                now, now)).lastrowid
        label = '修订' if version > 1 else '提出'
        tail = '，已生效，下游可按约定先行开工' if agreed else (
            f"，等待负责人确认（{time.strftime('%m-%d %H:%M', time.localtime(default_ts))} 起默认生效）" if default_ts else '，等待负责人确认')
        conn.execute('INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)',
                     (now, actor, None, 'contract', f"{label}前提约定 v{version}「{title}」（{KIND_LABEL[kind]} #{tid}）{tail}"[:500]))
        if version > 1:
            for t in conn.execute("SELECT id,title,assignee,contract_used FROM tasks WHERE status NOT IN ('done','cancelled') AND contract_used IS NOT NULL AND contract_used!=''").fetchall():
                old = next((u for u in _json(t['contract_used'], []) if u.get('contract') == cid), None)
                if old and old.get('version', 0) < version:
                    conn.execute('INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)',
                                 (now, t['assignee'], t['id'], 'contract',
                                  f"「{t['title']}」按约定 v{old.get('version')} 开工，约定已修订为 v{version}，请按新版本核对"[:500]))
        return cid, version, state, False

    if db is not None:
        cid, version, state, unchanged = _write(db)
        return cid
    with store.tx() as conn:
        cid, version, state, unchanged = _write(conn)
    if unchanged:
        return cid
    _audit('contract.' + ('amend' if version > 1 else 'propose'), cid,
           {'kind': kind, 'task': tid, 'version': version, 'state': state, 'agent': bool(agent), 'default_ts': default_ts}, actor)
    return cid


def decide(cid, action, actor, admin=False, agent=False, note=''):
    c = store.row('SELECT * FROM contracts WHERE id=?', (cid,))
    if not c:
        raise LookupError('约定不存在')
    if action == 'withdraw':
        if not (admin or c['created_by'] == actor):
            raise PermissionError('只有提出人或管理员可以撤回')
        if c['state'] not in LIVE:
            raise ValueError('约定已' + STATES.get(c['state'], c['state']))
        new = 'withdrawn'
    else:
        if agent and action != 'agree':
            raise PermissionError('拒绝约定需要负责人本人或管理员操作')
        if not _can_decide(c, actor, admin):
            raise PermissionError('只有上游任务负责人或管理员可以确认或拒绝约定')
        if action == 'agree':
            if c['state'] != 'proposed':
                raise ValueError('只有待确认的约定可以确认')
            new = 'agreed'
        elif action == 'reject':
            if c['state'] not in LIVE:
                raise ValueError('约定已' + STATES.get(c['state'], c['state']))
            if not note.strip():
                raise ValueError('拒绝约定时请写明原因，便于提出人修订')
            new = 'rejected'
        else:
            raise ValueError('操作无效')
    now = time.time()
    allowed = ('proposed',) if new == 'agreed' else tuple(LIVE)
    marks = ','.join('?' * len(allowed))
    with store.tx() as db:   # 条件更新：并发确认/拒绝只有一个成功
        cur = db.execute('UPDATE contracts SET state=?,agreed_by=CASE WHEN ?=\'agreed\' THEN ? ELSE agreed_by END,'
                         'agreed_ts=CASE WHEN ?=\'agreed\' THEN ? ELSE agreed_ts END,note=CASE WHEN ?!=\'\' THEN ? ELSE note END,updated=? '
                         f'WHERE id=? AND state IN ({marks})',
                         (new, new, actor, new, now, note, note[:300], now, cid, *allowed))
        if not cur.rowcount:
            raise ContractConflict('约定状态已被他人修改，请刷新后重试')
    outcome = {'agreed': '已确认生效', 'rejected': '被拒绝：' + note[:60], 'withdrawn': '已撤回'}[new]
    store.event(actor, 'contract', f"前提约定「{c['title']}」{outcome}")
    _audit('contract.' + action, cid, {'state': new, 'note': note[:300]}, actor)
    return new


class ContractConflict(ValueError):
    """并发修改冲突，接口返回 409。"""


def fulfil(kind, tid):
    """上游完成: 有效约定标记为已兑现。"""
    n = store.run("UPDATE contracts SET state='fulfilled',updated=? WHERE kind=? AND task_id=? AND state IN ('proposed','agreed')",
                  (time.time(), kind, tid))
    return n


def record_start(task, by_id, db, actor):
    """Persist dependency assumptions in the same transaction that starts the task."""
    import tasks
    used = _json(task.get('contract_used'), [])
    known = {(c['kind'], c['task']) for c in used}
    started_with = [{'kind': c['kind'], 'task': c['task'], 'contract': c['contract'], 'version': c['version'], 'body': c['body']}
                    for c in task.get('contract_deps', [])]
    started_with.extend({'kind': 'agent', 'task': dep, 'stub': True} for dep in tasks.stub_deps(task, by_id))
    additions = [c for c in started_with if (c['kind'], c['task']) not in known]
    if additions:
        used = [*used, *additions]
        db.execute('UPDATE tasks SET contract_used=? WHERE id=?', (json.dumps(used), task['id']))
        db.execute('INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)',
                   (time.time(), actor, task['id'], 'contract', f"「{task['title']}」先行开工，已记录上游约定与桩依赖"[:500]))
    return used


def recheck_info(task):
    """Return structured linkage for a system-generated 「约定复核」 task, supporting legacy title fallback."""
    if not task:
        return None
    src = _int(task.get('recheck_source'))
    up_raw = str(task.get('recheck_upstream') or '').strip()
    if src and ':' in up_raw:
        kind, raw_id = up_raw.split(':', 1)
        up_id = _int(raw_id)
        if kind in ('agent', 'human') and up_id:
            return {
                'source_task': src,
                'upstream_kind': kind,
                'upstream_id': up_id,
                'upstream_key': f'{kind}:{up_id}',
                'contract_id': _int(task.get('recheck_contract')),
            }
    m = RECHECK_TITLE_RE.match(str(task.get('title') or ''))
    if m:
        src_id = _int(m.group(1))
        kind = 'agent' if m.group(2) == '#' else 'human'
        up_id = _int(m.group(3))
        if src_id and up_id:
            return {
                'source_task': src_id,
                'upstream_kind': kind,
                'upstream_id': up_id,
                'upstream_key': f'{kind}:{up_id}',
                'contract_id': _int(task.get('recheck_contract')),
            }
    return None


def recheck_summary(tasks):
    """Build structured recheck tracking records and per-source index for overview/delivery views."""
    by_id = {t['id']: t for t in tasks}
    items, by_source = [], {}
    for t in tasks:
        info = recheck_info(t)
        if not info:
            continue
        src = by_id.get(info['source_task'])
        rec = {
            'id': t['id'],
            'title': t['title'],
            'status': t['status'],
            'assignee': t.get('assignee'),
            'source_task': info['source_task'],
            'source_title': src['title'] if src else f"任务 #{info['source_task']}",
            'upstream_kind': info['upstream_kind'],
            'upstream_id': info['upstream_id'],
            'contract_id': info['contract_id'],
            'pending': t['status'] not in ('done', 'cancelled'),
        }
        items.append(rec)
        by_source.setdefault(info['source_task'], []).append(rec)
    return items, by_source


def _find_open_recheck(db, source_tid, kind, up_id):
    up_key = f'{kind}:{up_id}'
    rows = db.execute(
        "SELECT id,title,status,recheck_source,recheck_upstream,recheck_contract "
        "FROM tasks WHERE status NOT IN ('done','cancelled') AND (recheck_source=? OR title LIKE ?)",
        (source_tid, f"[约定复核] #{source_tid} %"),
    ).fetchall()
    for row in rows:
        info = recheck_info(dict(row))
        if info and info['source_task'] == source_tid and info['upstream_key'] == up_key:
            return row['id']
    return None


def on_done(tid, db):
    """Close upstream contracts and queue all required integration work atomically (idempotent)."""
    now = time.time()
    db.execute("UPDATE contracts SET state='fulfilled',updated=? WHERE kind='agent' AND task_id=? "
               "AND state IN ('proposed','agreed')", (now, tid))
    t = db.execute('SELECT * FROM tasks WHERE id=?', (tid,)).fetchone()
    if not t:
        return []
    created = []
    for u in _json(t['contract_used'], []):
        kind, up_id = u.get('kind'), _int(u.get('task'))
        if kind not in ('agent', 'human') or not up_id:
            continue
        table = 'tasks' if kind == 'agent' else 'human_tasks'
        up = db.execute(f'SELECT title FROM {table} WHERE id=?', (up_id,)).fetchone()
        if not up:
            continue
        existing_id = _find_open_recheck(db, tid, kind, up_id)
        if existing_id:
            nid = existing_id
        else:
            tag = '#' if kind == 'agent' else '人员 '
            title = f"[约定复核] #{tid} 对照{tag}{up_id}「{up['title'][:40]}」真实产出"
            c = db.execute('SELECT body,version FROM contracts WHERE id=?', (u.get('contract'),)).fetchone()
            body = u.get('body') or (c['body'] if c and c['version'] == u.get('version') else '')
            premise = (f"开工时的前提约定 v{u['version']}" + (f'：{body[:1200]}' if body else '')
                       if u.get('version') else '上游受阻或待审时使用的桩')
            detail = (f"任务 #{tid}「{t['title']}」先行开工。依据：{premise}。"
                      "请读取上游真实产出，替换仍在使用的 STUB，并按原标准重新验证。")
            up_key = f'{kind}:{up_id}'
            nid = db.execute(
                'INSERT INTO tasks(title,detail,assignee,priority,est_min,deps,owns,accept,created_at,wait_human,hard_deps,'
                'recheck_source,recheck_upstream,recheck_contract) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (title, detail, t['assignee'], t['priority'], 10, json.dumps([up_id] if kind == 'agent' else []), t['owns'],
                 '确认未遗留 STUB，按原验收标准重新自测', now, json.dumps([up_id] if kind == 'human' else []),
                 json.dumps([up_id] if kind == 'agent' else [f'h{up_id}']),
                 tid, up_key, _int(u.get('contract'))),
            ).lastrowid
            created.append(nid)
            db.execute('INSERT INTO events(ts,task_id,kind,msg) VALUES(?,?,?,?)',
                       (now, nid, 'contract', f"「{t['title']}」已生成复核任务 #{nid}，等待上游真实产出"[:500]))
        for downstream in list(db.execute("SELECT id,deps,hard_deps FROM tasks WHERE status IN ('todo','blocked') "
                                          "AND started_at IS NULL AND id!=? AND id!=?", (tid, nid))):
            deps = _json(downstream['deps'], [])
            if tid in deps and nid not in deps:
                hard = _json(downstream['hard_deps'], [])
                db.execute('UPDATE tasks SET deps=?,hard_deps=? WHERE id=?',
                           (json.dumps([*deps, nid]), json.dumps([*hard, nid]), downstream['id']))
    return created


def validate_full_graph(db, *, agent_rows=None, human_rows=None):
    """Validate the complete Agent + Human + Gate + Hard-dep dependency graph for cycles and invalid refs.

    Cancelled tasks are excluded per cancellation rules; completed tasks have no outgoing live waits.
    Raises ValueError with an explicit human-readable cycle explanation on deadlock.
    """
    import humans as H
    agents = [dict(r) for r in (agent_rows if agent_rows is not None else db.execute("SELECT * FROM tasks WHERE status!='cancelled'"))]
    humans_all = [dict(r) for r in (human_rows if human_rows is not None else db.execute("SELECT * FROM human_tasks WHERE status!='cancelled'"))]
    agent_gates = H.gate_waits('agent', agents, db)
    human_gates = H.gate_waits('human', humans_all, db)

    labels = {}
    prereqs = {}
    agent_ids = {t['id'] for t in agents}
    human_ids = {h['id'] for h in humans_all}

    for t in agents:
        key = ('agent', t['id'])
        labels[key] = f"#{t['id']}「{t['title']}」"
        if t['status'] in ('done', 'cancelled'):
            prereqs[key] = []
            continue
        deps = [_int(d) for d in _json(t.get('deps'), []) if _int(d) is not None]
        waits = [_int(h) for h in _json(t.get('wait_human'), []) if _int(h) is not None]
        gates = [_int(g_id) for g_id in agent_gates.get(t['id'], ()) if _int(g_id) is not None]
        edges = []
        for d in deps:
            if d in agent_ids:
                edges.append(('agent', d))
        for h in dict.fromkeys([*waits, *gates]):
            if h in human_ids:
                edges.append(('human', h))
        for hd in _json(t.get('hard_deps'), []):
            s = str(hd)
            if s.startswith('h') and s[1:].isdigit():
                hid = int(s[1:])
                if hid in human_ids and ('human', hid) not in edges:
                    edges.append(('human', hid))
            elif s.isdigit():
                aid = int(s)
                if aid in agent_ids and ('agent', aid) not in edges:
                    edges.append(('agent', aid))
        prereqs[key] = list(dict.fromkeys(edges))

    for h in humans_all:
        key = ('human', h['id'])
        labels[key] = f"人员任务#{h['id']}「{h['title']}」"
        if h['status'] in HUMAN_DONE:
            prereqs[key] = []
            continue
        hdeps = [_int(d) for d in _json(h.get('deps'), []) if _int(d) is not None]
        gates = [_int(g_id) for g_id in human_gates.get(h['id'], ()) if _int(g_id) is not None]
        wtasks = [_int(a) for a in _json(h.get('wait_tasks'), []) if _int(a) is not None]
        edges = []
        for d in dict.fromkeys([*hdeps, *gates]):
            if d in human_ids:
                edges.append(('human', d))
        for a in wtasks:
            if a in agent_ids:
                edges.append(('agent', a))
        prereqs[key] = list(dict.fromkeys(edges))

    state = {}  # 0/absent=unvisited, 1=visiting, 2=done
    stack = []
    pos = {}

    def visit(node):
        state[node] = 1
        pos[node] = len(stack)
        stack.append(node)
        for dep in prereqs.get(node, ()):
            if dep not in prereqs:
                continue
            if state.get(dep) == 1:
                cycle = stack[pos[dep]:] + [dep]
                # Reverse to show execution-order loop: prereq -> dependent -> ... -> prereq
                exec_loop = list(reversed(cycle))
                desc = ' → '.join(labels.get(n, str(n)) for n in exec_loop)
                raise ValueError(f'任务依赖存在死环：{desc}，原计划与配置已保留，请调整依赖关系')
            if dep not in state:
                visit(dep)
        stack.pop()
        pos.pop(node, None)
        state[node] = 2

    for node in list(prereqs):
        if node not in state:
            visit(node)


def on_human_closed(hid):
    fulfil('human', hid)


# ---------- 依赖图分析 ----------

def analyze_graph(nodes, edges):
    """纯函数。nodes: {key: {dur, done, running, ...}}; edges: [(src, dst, type)]。
    type: required=必须等真实产出; wait=尚未约定(可以通过约定解锁); contract=约定已覆盖; soft=上游已提交待审或改用桩。
    返回每个节点的 mode/wave/es/ef/slack/critical, 串行链, 批次与关键路径。时间单位分钟, 从现在算起。"""
    keys = [k for k in nodes]
    live = {k for k in keys if not nodes[k].get('done')}
    preds, succs, dropped = {k: [] for k in keys}, {k: [] for k in keys}, []
    seen_edge = set()
    for s, d, typ in edges:
        if s in nodes and d in nodes and s != d and (s, d) not in seen_edge:
            seen_edge.add((s, d))
            preds[d].append((s, typ))
            succs[s].append((d, typ))
    # 跨类型依赖可能成环(Agent 等人员、人员又等这个 Agent): DFS 删回边, 并报告出来
    state = {}

    def visit(k):
        state[k] = 1
        for d, typ in list(succs[k]):
            if state.get(d) == 1:
                succs[k].remove((d, typ))
                preds[d].remove((k, typ))
                dropped.append((k, d))
            elif d not in state:
                visit(d)
        state[k] = 2
    for k in keys:
        if k not in state:
            visit(k)
    order, indeg = [], {k: sum(1 for p, _ in preds[k] if p in live) for k in live}
    queue = sorted(k for k in live if not indeg[k])
    while queue:
        k = queue.pop(0)
        order.append(k)
        for d, _ in succs[k]:
            if d in live:
                indeg[d] -= 1
                if not indeg[d]:
                    queue.append(d)
    dur = {k: max(0.0, float(nodes[k].get('dur') or 0)) for k in live}
    finish_start = ('required', 'wait')

    def forward(all_fs):
        es, ef = {}, {}
        for k in order:
            s = 0.0
            for p, typ in preds[k]:
                if p in live:
                    s = max(s, ef[p] if (all_fs and typ != 'soft') or typ in finish_start else es[p])
            es[k], ef[k] = s, s + dur[k]
        return es, ef
    es, ef = forward(False)
    makespan = max(ef.values(), default=0.0)
    makespan_serial = max(forward(True)[1].values(), default=0.0)
    lf = {}
    for k in reversed(order):
        f = makespan
        for d, typ in succs[k]:
            if d in live:
                ls_d = lf[d] - dur[d]
                f = min(f, ls_d if typ in finish_start else ls_d + dur[k])
        lf[k] = f
    level = {}
    for k in order:
        lv = 0
        for p, typ in preds[k]:
            if p in live:
                lv = max(lv, level[p] + 1 if typ in finish_start else level[p])
        level[k] = lv
    out = {}
    for k in keys:
        n = nodes[k]
        if k not in live:
            out[k] = dict(mode='done', wave=None, es=None, ef=None, slack=None, critical=False, blocked_by=[], unlocked_by=[])
            continue
        blocked = [p for p, typ in preds[k] if p in live and typ in finish_start]
        unlocked = [p for p, typ in preds[k] if p in live and typ in ('contract', 'soft')]
        mode = 'running' if n.get('running') else 'serial' if blocked else 'contract' if unlocked else 'parallel'
        slack = max(0.0, lf[k] - dur[k] - es[k])
        out[k] = dict(mode=mode, wave=level[k] + 1, es=round(es[k], 1), ef=round(ef[k], 1), slack=round(slack, 1),
                      critical=slack <= EPS and dur[k] > 0, blocked_by=blocked, unlocked_by=unlocked)
    # 关键路径: 从最晚完成的节点沿“决定了它开始时间”的前驱回溯
    crit = []
    if order:
        cur = max(order, key=lambda k: (ef[k], -order.index(k)))
        while cur:
            crit.append(cur)
            nxt = None
            for p, typ in preds[cur]:
                if p not in live:
                    continue
                bound = ef[p] if typ in finish_start else es[p]
                if abs(bound - es[cur]) <= 1e-6 and (nxt is None or ef[p] > ef[nxt]):
                    nxt = p
            cur = nxt
        crit.reverse()
    # 串行链: 只看必须串行的边(required/wait), 单前驱单后继首尾相连且至少两个节点
    hp = {k: [p for p, typ in preds[k] if p in live and typ in finish_start] for k in live}
    hs = {k: [d for d, typ in succs[k] if d in live and typ in finish_start] for k in live}
    chains, used = [], set()
    for k in order:
        if k in used or (len(hp[k]) == 1 and len(hs[hp[k][0]]) == 1):
            continue
        chain = [k]
        while len(hs[chain[-1]]) == 1 and len(hp[hs[chain[-1]][0]]) == 1:
            chain.append(hs[chain[-1]][0])
        if len(chain) >= 2:
            used.update(chain)
            chains.append(chain)
    waves = {}
    for k in order:
        waves.setdefault(level[k] + 1, []).append(k)
    return {'nodes': out, 'order': order, 'critical': crit, 'chains': chains, 'cycles': dropped,
            'waves': [{'wave': w, 'keys': ks} for w, ks in sorted(waves.items())],
            'makespan': round(makespan, 1), 'makespan_serial': round(makespan_serial, 1)}


def _graph(tasks):
    """从数据库构造 analyze_graph 的输入。"""
    import tasks as T
    import timing
    ratio = timing.calibration(tasks)['ratio']
    by_id = {t['id']: t for t in tasks}
    import humans as H
    humans = store.rows('SELECT * FROM human_tasks')
    human_gates = H.gate_waits('human', humans)
    hby = {h['id']: h for h in humans}
    cmap = contract_map()
    nodes, edges = {}, []
    for t in tasks:
        nodes[f"a{t['id']}"] = dict(kind='agent', id=t['id'], title=t['title'], assignee=t['assignee'], status=t['status'],
                                     progress=t['progress'], done=t['status'] == 'done', running=t['status'] == 'doing',
                                     dur=timing.task_minutes(t, ratio), priority=t['priority'])
    for h in humans:
        closed = h['status'] in HUMAN_DONE
        left = 0 if closed else 0.3 if h['status'] == 'submitted' else 1.0
        nodes[f"h{h['id']}"] = dict(kind='human', id=h['id'], title=h['title'], assignee=h['assignee'], status=h['status'],
                                     progress=None, done=closed, running=h['status'] in ('doing', 'submitted', 'rework'),
                                     dur=(h.get('est_min') or HUMAN_EST) * left, priority=h['priority'], due_ts=h['due_ts'])
    for t in tasks:
        hard = _hard(t)
        for d in t.get('deps_eff', t['deps']):
            if d not in by_id:
                continue
            u = by_id[d]
            typ = ('required' if str(d) in hard else 'contract' if d in t.get('contract_ok', []) else
                   'soft' if u['status'] != 'done' and T.dep_soft_ok(u) else 'wait')
            edges.append((f'a{d}', f"a{t['id']}", typ))
        gates = set(t.get('gate_wait') or [])
        for h in dict.fromkeys([*_json(t.get('wait_human'), []), *sorted(gates)]):
            if _int(h) in hby:
                h = int(h)
                typ = 'required' if h in gates or f'h{h}' in hard else 'contract' if h in t.get('contract_human', []) else 'wait'
                edges.append((f'h{h}', f"a{t['id']}", typ))
    for h in humans:
        gates = set(human_gates.get(h['id']) or [])
        for d in dict.fromkeys([*_json(h.get('deps'), []), *sorted(gates)]):
            d = _int(d)
            if d in hby:
                edges.append((f'h{d}', f"h{h['id']}", 'required'))
        for a in _json(h.get('wait_tasks'), []):
            a = _int(a)
            if a in by_id:
                edges.append((f'a{a}', f"h{h['id']}", 'required'))
    return nodes, edges, cmap


def evaluate_execution_strategy(tasks):
    """3.3.0 基于任务结构的默认调度策略：单执行者为默认起点，仅在无强依赖、owns 严格不重叠且产物可独立验收时标为可并行。"""
    import tasks as T
    by_id = {t['id']: t for t in tasks}
    active = [t for t in tasks if t.get('status') not in ('done', 'cancelled')]
    out = {}
    for t in tasks:
        tid = t['id']
        if t.get('status') in ('done', 'cancelled'):
            out[tid] = {
                'recommended_strategy': 'done',
                'parallel_eligible': False,
                'dispatch_rationale': '任务已结束，无需调度',
            }
            continue
        reasons = []
        # 1. Check unsatisfied strong dependencies
        unmet_deps = [d for d in (t.get('deps') or []) if d not in by_id or by_id[d].get('status') != 'done']
        if unmet_deps:
            reasons.append(f"存在未完成前置依赖（#{', #'.join(str(x) for x in unmet_deps[:3])}）")
        if t.get('waiting_human') or t.get('gate_wait'):
            reasons.append('存在未完成的人员前置事项')
        # 2. Check exclusive non-overlapping owns
        owns = t.get('owns') or []
        if not owns:
            reasons.append('未声明独占文件所有权 owns')
        else:
            overlaps = [
                o['id'] for o in active
                if o['id'] != tid and o.get('owns') and T.paths_overlap(owns, o.get('owns') or [])
            ]
            if overlaps:
                reasons.append(f"与任务 #{overlaps[0]} 存在 owns 路径重叠")
        # 3. Check independent verifiability
        accept = str(t.get('accept') or '').strip()
        has_verifiable = any(item.get('required', True) and item.get('text') for item in (t.get('accept_items') or [])
                             if isinstance(item, dict)) or bool(accept and not accept.startswith('同步自 '))
        if not has_verifiable:
            reasons.append('缺少独立可验收标准（accept_items / accept）')

        if not reasons:
            out[tid] = {
                'recommended_strategy': 'parallel_eligible',
                'parallel_eligible': True,
                'dispatch_rationale': '满足并行条件：无强依赖、owns 严格不重叠且产物可独立验收',
            }
        else:
            out[tid] = {
                'recommended_strategy': 'single_executor',
                'parallel_eligible': False,
                'dispatch_rationale': '默认单执行者：' + '；'.join(reasons),
            }
    return out


def dispatch_conflict(task, by_id, db):
    """Keep execution serial unless both active and incoming tasks qualify."""
    import tasks as task_model
    if task['status'] == 'doing' or not store.get_cfg_in_tx(db, 'single_executor_dispatch', True):
        return None
    running = [other for other in by_id.values()
               if other['status'] == 'doing' and not task_model.cloud_drafting(other)]
    if not running:
        return None
    strategies = evaluate_execution_strategy(list(by_id.values()))
    return next((other['id'] for other in running
                 if not strategies[task['id']]['parallel_eligible']
                 or not strategies[other['id']]['parallel_eligible']), None)


def analyze(tasks=None):
    """完整编排视图: 节点模式、批次、关键路径、串行链、约定与优化建议。"""
    import tasks as T
    tasks = T.all_tasks() if tasks is None else tasks
    nodes, edges, cmap = _graph(tasks)
    res = analyze_graph(nodes, edges)
    strategy_map = evaluate_execution_strategy(tasks)
    names = _names()
    now = time.time()
    online = sum(1 for r in store.executor_status(now=now).values() if r['online'])
    crit = set(res['critical'])
    out_nodes = []
    for k, n in nodes.items():
        a = res['nodes'][k]
        strat = strategy_map.get(n['id'], {}) if n['kind'] == 'agent' else {}
        out_nodes.append(dict(key=k, kind=n['kind'], id=n['id'], title=n['title'], status=n['status'], assignee=n['assignee'],
                              assignee_name=names.get(n['assignee'], '未分配'), dur=round(n['dur'], 1), on_path=k in crit,
                              due_ts=n.get('due_ts'),
                              recommended_strategy=strat.get('recommended_strategy', 'single_executor'),
                              parallel_eligible=bool(strat.get('parallel_eligible', False)),
                              dispatch_rationale=strat.get('dispatch_rationale', ''),
                              **a))
    title = lambda k: (('#' + str(nodes[k]['id']) + ' ') if nodes[k]['kind'] == 'agent' else '人员·') + nodes[k]['title'][:40]
    suggestions = []
    # 1. 关键路径上的串行等待: 为上游写前提约定, 下游即可先行
    gains = []
    for s, d, typ in edges:
        if typ != 'wait' or s not in res['nodes'] or res['nodes'][s]['mode'] == 'done' or res['nodes'][d]['mode'] == 'done':
            continue
        if (nodes[s]['kind'], nodes[s]['id']) in cmap:   # 已有待确认的约定: 由“待确认”建议提醒, 不重复建议
            continue
        if res['nodes'][d]['critical'] or d in crit:
            gains.append((round(nodes[s]['dur'], 1), s, d))
    for gain, s, d in sorted(gains, reverse=True)[:4]:
        suggestions.append({'kind': 'contract', 'level': 'warn', 'keys': [s, d], 'target': {'kind': nodes[s]['kind'], 'id': nodes[s]['id']},
                            'text': f"关键路径上「{title(d)}」串行等待「{title(s)}」。为上游写一份前提约定（接口/数据格式/默认方案），下游可提前约 {gain:.0f} 分钟开工。"})
    # 2. 待确认的约定
    for c in cmap.values():
        if c['state'] == 'proposed':
            when = time.strftime('%m-%d %H:%M', time.localtime(c['default_ts'])) if c.get('default_ts') else ''
            suggestions.append({'kind': 'confirm', 'level': 'info', 'keys': [f"{'a' if c['kind'] == 'agent' else 'h'}{c['task_id']}"],
                                'contract': c['id'],
                                'text': f"前提约定「{c['title']}」待上游负责人确认" + (f"，{when} 起默认生效" if when and not effective(c, now) else '，已按默认生效' if effective(c, now) else '，未设默认生效时间')})
    # 3. 关键路径上尚未开始的人员任务
    for k in res['critical']:
        n = nodes[k]
        if n['kind'] == 'human' and n['status'] == 'todo' and res['nodes'][k]['mode'] != 'serial':
            suggestions.append({'kind': 'human', 'level': 'warn', 'keys': [k],
                                'text': f"人员任务「{n['title'][:40]}」在关键路径上，{names.get(n['assignee'], '负责人')} 尚未开始；它每晚一分钟，整体就晚一分钟。"})
    # 4. 可并行宽度超过在线执行器
    for w in res['waves']:
        agents_n = sum(1 for k in w['keys'] if nodes[k]['kind'] == 'agent'
                       and strategy_map[nodes[k]['id']]['parallel_eligible'] and res['nodes'][k]['mode'] == 'parallel')
        if agents_n > max(1, online) * 3:
            suggestions.append({'kind': 'capacity', 'level': 'info', 'keys': w['keys'][:12],
                                'text': f"第 {w['wave']} 批有 {agents_n} 个 Agent 任务可以并行，在线 Agent 只有 {online} 个；启动更多成员的 Agent 可以缩短这一批。"})
            break
    # 5. 串行链跨人交接
    chain_views = []
    for ch in res['chains']:
        owners = [nodes[k]['assignee'] for k in ch]
        handoffs = sum(1 for a, b in zip(ch, ch[1:]) if nodes[a]['assignee'] != nodes[b]['assignee'] or nodes[a]['kind'] != nodes[b]['kind'])
        chain_views.append({'keys': ch, 'length': len(ch), 'minutes': round(sum(nodes[k]['dur'] for k in ch), 1), 'handoffs': handoffs,
                            'members': sorted({names.get(o, '未分配') for o in owners})})
        if handoffs >= 2:
            suggestions.append({'kind': 'chain', 'level': 'info', 'keys': ch,
                                'text': f"串行链 {' → '.join(title(k) for k in ch[:4])}{' …' if len(ch) > 4 else ''} 有 {handoffs} 次交接；可为链头写前提约定，或让同一人连续执行。"})
    if res['cycles']:
        suggestions.append({'kind': 'cycle', 'level': 'bad', 'keys': [k for e in res['cycles'] for k in e],
                            'text': '依赖成环：' + '；'.join(f"{title(a)} ↔ {title(b)}" for a, b in res['cycles'][:3]) + '。已在排期中忽略回边，请调整依赖。'})
    contracts = [view(c, names, now) for c in store.rows('SELECT * FROM contracts ORDER BY id DESC LIMIT 200')]
    up_title = {k: n['title'] for k, n in nodes.items()}
    for c in contracts:
        key = f"{'a' if c['kind'] == 'agent' else 'h'}{c['task_id']}"
        c['upstream'] = key
        c['upstream_title'] = up_title.get(key, '')
        c['consumers'] = [d for s, d, typ in edges if s == key]
    counts = {m: sum(1 for k in res['nodes'] if res['nodes'][k]['mode'] == m) for m in ('parallel', 'contract', 'serial', 'running', 'done')}
    rechecks, _ = recheck_summary(tasks)
    parallel_eligible_count = sum(1 for v in strategy_map.values() if v.get('parallel_eligible'))
    single_executor_count = sum(1 for v in strategy_map.values() if v.get('recommended_strategy') == 'single_executor')
    return {'nodes': out_nodes, 'edges': [{'from': s, 'to': d, 'type': t} for s, d, t in edges],
            'waves': res['waves'], 'critical': res['critical'], 'chains': chain_views, 'counts': counts,
            'default_strategy': 'single_executor',
            'parallel_eligible_count': parallel_eligible_count,
            'single_executor_count': single_executor_count,
            'makespan': res['makespan'], 'makespan_serial': res['makespan_serial'],
            'gain': round(max(0.0, res['makespan_serial'] - res['makespan']), 1),
            'contracts': contracts, 'rechecks': rechecks,
            'pending_rechecks': sum(1 for r in rechecks if r['pending']),
            'suggestions': suggestions, 'online': online, 'generated': now}


def flow_index(tasks):
    """overview / ready 用: 每个 Agent 任务的编排标注 {mode, wave, critical, slack, blocked_by, unlocked_by}。失败返回空表。"""
    try:
        nodes, edges, _ = _graph(tasks)
        res = analyze_graph(nodes, edges)
        strategies = evaluate_execution_strategy(tasks)
    except Exception:  # noqa: BLE001 编排标注失败不能影响看板和派活
        return {}
    crit = set(res['critical'])
    out = {}
    for k, a in res['nodes'].items():
        if k.startswith('a'):
            tid = int(k[1:])
            out[tid] = dict(a, critical=a['critical'] or k in crit, **strategies[tid])
    return out


# ---------- 需要我本人处理的事项 ----------

def _todo_here(me, admin, now, project):
    """当前项目里需要 me 本人处理的事项。urgency: 3=紧急 2=重要 1=一般。"""
    import enterprise_access
    import humans as H
    import tasks as T
    items = []
    pid, pname = project['id'], project['name']
    role = enterprise_access.role_for({'id': me, 'role': 'admin' if admin else 'member'})
    if role == 'auditor':
        return items
    single_admin = admin and len(H.members()) == 1

    def add(kind, ident, title, label, urgency, action, due=None, blocking=0, detail='', updated=None):
        if role == 'reviewer' and kind != 'paper_review':
            if kind not in ('human_review', 'issue', 'issue_confirm') or not enterprise_access._desk_member({'id': me}):
                return
            if kind in ('issue', 'issue_confirm'):
                label, action = '协作问题 · 只读', '查看问题'
        items.append({'key': f'{pid}:{kind}:{ident}', 'kind': kind, 'id': ident, 'project_id': pid, 'project': pname,
                      'team_id': store.team_id(), 'member_id': me,
                      'title': title[:120], 'label': label, 'urgency': urgency, 'action': action, 'due_ts': due,
                      'overdue': bool(due and due < now), 'blocking': blocking, 'detail': detail[:200], 'updated': updated})
    agent_tasks = T.all_tasks()
    waiting = {}
    for t in agent_tasks:
        if t['status'] == 'done':
            continue
        for h in t.get('waiting_human') or []:
            if h not in t.get('contract_human', []):
                waiting[h] = waiting.get(h, 0) + 1
    humans = store.rows(f"SELECT * FROM human_tasks WHERE status IN {HUMAN_OPEN} OR (status='rejected' AND gate!='')")
    human_gates = H.gate_waits('human', humans)
    for gates in human_gates.values():
        for hid in gates:
            waiting[hid] = waiting.get(hid, 0) + 1
    hby = {h['id']: h for h in humans}
    by_id = {t['id']: t for t in agent_tasks}
    for h in humans:
        due, block = h['due_ts'], waiting.get(h['id'], 0)
        soon = bool(due and due - now < 6 * 3600)
        if human_gates.get(h['id']):
            continue
        if h['assignee'] == me and h['status'] in ('todo', 'doing', 'rework'):
            if h.get('agent_state')=='running' and h.get('agent_auto') and h.get('execution_mode')=='auto':
                continue
            pre = [d for d in _json(h.get('deps'), []) if _int(d) in hby] + \
                  [a for a in _json(h.get('wait_tasks'), []) if _int(a) in by_id and by_id[_int(a)]['status'] != 'done']
            if pre and h['status'] == 'todo':
                # 前置还没完成: 只在快轮到时提前告知, 方便提前准备, 不算待办
                near = all((by_id.get(_int(a)) or {}).get('status') in ('review', 'done') or (by_id.get(_int(a)) or {}).get('progress', 0) >= 60
                           for a in _json(h.get('wait_tasks'), []) if _int(a) in by_id) and not [d for d in _json(h.get('deps'), []) if _int(d) in hby]
                if near:
                    add('upcoming', h['id'], h['title'], '即将轮到你', 1, '提前准备', due, block, '前置 Agent 任务接近完成')
                continue
            if h.get('agent_state') == 'done' and _json(h.get('agent_assets'), []):
                add('agent_result', h['id'], h['title'], 'Agent 成果待采用', 3 if block else 2, '采用或人工提交', due, block,
                    f"Agent 代办已上传 {len(_json(h.get('agent_assets'), []))} 个文件，核对后一键采用提交，或继续人工上传", h['updated'])
                continue
            urg = 3 if h['status'] == 'rework' or (due and due < now) or block else 2 if soon or h['status'] == 'doing' else 1
            label = {'todo': '待开始', 'doing': '进行中', 'rework': '退回修改'}[h['status']]
            if h.get('agent_state') == 'running':
                label, urg = label + ' · Agent 代办中', min(urg, 1) if not block else urg
            add('human_task', h['id'], h['title'], label, urg, '提交成果' if h['status'] != 'todo' else '开始处理', due, block,
                (f'{block} 项任务在等它' if block else h.get('deliverable') or ''), h['updated'])
        if h['status'] == 'submitted' and (single_admin or h['reviewer'] == me or (h['reviewer'] is None and admin)):
            submission = store.row("SELECT member_id FROM human_submissions WHERE task_id=? AND state='pending' ORDER BY id DESC LIMIT 1",
                                   (h['id'],))
            if submission and (single_admin or submission['member_id'] != me):
                add('human_review', h['id'], h['title'], '待你审核', 3 if block else 2, '审核成果', due, block,
                    f'{block} 项任务在等审核结果' if block else '', h['updated'])
    for i in store.rows("SELECT * FROM issues WHERE assignee=? AND assignee_agent=0 AND status IN ('open','reopened') ORDER BY updated DESC LIMIT 50", (me,)):
        add('issue', i['id'], i['title'] or i['body'][:60], '退回未解决' if i['status'] == 'reopened' else '待你答复',
            3 if i['status'] == 'reopened' else 2, '答复问题', None, 0, '', i['updated'])
    for i in store.rows("SELECT * FROM issues WHERE asker=? AND asker_agent=0 AND status='resolved' ORDER BY updated DESC LIMIT 50", (me,)):
        add('issue_confirm', i['id'], i['title'] or i['body'][:60], '已答复·待你确认', 1, '确认关闭', None, 0, (i['resolution'] or '')[:120], i['updated'])
    for c in store.rows("SELECT * FROM contracts WHERE state='proposed'"):
        up, _ = _upstream(c['kind'], c['task_id'])
        if up and (up['assignee'] == me or (admin and up['assignee'] is None)):
            pending = not effective(c, now)
            add('contract', c['id'], c['title'], '约定待确认' if pending else '约定已默认生效·可复核', 2 if pending else 1, '确认约定',
                c.get('default_ts') if pending else None, 0, c['body'][:120], c['updated'])
    for t in agent_tasks:
        if t['assignee'] == me and t['status'] in ('todo', 'doing', 'blocked') and t.get('confirm_state') == 'pending':
            add('task_confirm', t['id'], t['title'], '待你确认分工', 2, '确认分工', updated=t.get('created_at'))
        if t['assignee'] == me and t['status'] == 'blocked' and (t.get('attempts') or 0) >= T.MAX_ATTEMPTS:
            add('agent_stuck', t['id'], t['title'], 'Agent 已停止重试', 3, '人工处理', None, 0, (t.get('last_note') or '')[:120])
    try:
        for s in store.rows("SELECT s.id,s.title,s.updated FROM paper_sections s JOIN papers p ON p.id=s.paper_id "
                            "WHERE s.status='review' AND p.status='active' AND (s.reviewer=? AND COALESCE(s.owner,0)!=? "
                            "OR s.owner=? AND ?)", (me, me, me, int(single_admin))):
            add('paper_review', s['id'], s['title'], '章节待你审核', 2, '审核章节', None, 0, '', s['updated'])
    except Exception:  # noqa: BLE001 没有论文表的旧库
        pass
    return items


def todo_feed(me, admin):
    import projects
    now = time.time()
    items, errors = [], []
    for p in projects.listing():
        if p.get('state', 'active') != 'active':
            continue
        try:
            with store.project_scope(p['id']):
                items += _todo_here(me, admin, now, p)
        except Exception as e:  # noqa: BLE001 某个项目读取失败不影响其他项目
            errors.append({'project': p['id'], 'error': str(e)[:120]})
    items.sort(key=lambda x: (-x['urgency'], not x['overdue'], x['due_ts'] or 9e18, -(x['updated'] or 0)))
    counts = {'total': sum(1 for x in items if x['kind'] != 'upcoming'), 'urgent': sum(1 for x in items if x['urgency'] >= 3),
              'upcoming': sum(1 for x in items if x['kind'] == 'upcoming')}
    return {'items': items[:60], 'counts': counts, 'errors': errors, 'generated': now}


# ---------- 接口 ----------

@bp.get('/api/orchestration')
@member_required()
def orchestration_get():
    return ok(orchestration=analyze(), me=g.me['id'], admin=g.me['role'] == 'admin')


@bp.get('/api/contracts')
@member_required()
def contracts_list():
    sql, args = 'SELECT * FROM contracts WHERE 1=1', []
    if request.args.get('kind') in ('agent', 'human'):
        sql += ' AND kind=?'; args.append(request.args['kind'])
    if _int(request.args.get('task')):
        sql += ' AND task_id=?'; args.append(_int(request.args['task']))
    if request.args.get('live'):
        sql += " AND state IN ('proposed','agreed')"
    names = _names()
    return ok(contracts=[view(c, names) for c in store.rows(sql + ' ORDER BY id DESC LIMIT 200', args)], states=STATES)


def _is_agent_caller(d):
    return bool(d.get('agent')) or bool(getattr(g, 'mcp_auth', False)) or bool(request.headers.get('X-TeamAgent-Executor'))


@bp.post('/api/contracts')
@member_required()
def contracts_create():
    import projects
    p = projects.current()
    if not p or p['state'] != 'active':
        return fail('当前项目已暂停或结束', 409)
    d = request.get_json(silent=True) or {}
    try:
        cid = propose(d, g.me['id'], g.me['role'] == 'admin', _is_agent_caller(d))
    except PermissionError as e:
        return fail(str(e), 403)
    except (ValueError, TypeError) as e:
        return fail(str(e))
    import proactive
    proactive.mark_dirty()   # 约定变更：主动式 AI 下一轮立即评估
    return ok(contract=view(store.row('SELECT * FROM contracts WHERE id=?', (cid,))))


@bp.post('/api/contracts/<int:cid>/<action>')
@member_required()
def contracts_action(cid, action):
    if action not in ('agree', 'reject', 'withdraw'):
        return fail('操作无效', 404)
    d = request.get_json(silent=True) or {}
    try:
        state = decide(cid, action, g.me['id'], g.me['role'] == 'admin', _is_agent_caller(d), str(d.get('note') or '')[:300])
    except LookupError as e:
        return fail(str(e), 404)
    except PermissionError as e:
        return fail(str(e), 403)
    except ValueError as e:
        return fail(str(e), 409)
    import proactive
    proactive.mark_dirty()
    return ok(state=state, contract=view(store.row('SELECT * FROM contracts WHERE id=?', (cid,))))


@bp.get('/api/me/todo')
@member_required()
def my_todo():
    import projects
    me, admin = g.me['id'], g.me['role'] == 'admin'
    scope = {'team_id': store.team_id(), 'project_id': store.project_id(), 'me': {'id': me, 'name': g.me['name']}}
    target = request.args.get('target')
    if target is not None:
        project = projects.current()
        match = re.fullmatch(r'([a-z_]{1,20}):([1-9][0-9]{0,17})', target)
        if not match or not project or project['state'] != 'active':
            return fail('该待办已处理或当前项目不可用', 404)
        kind, ident = match[1], int(match[2])
        item = next((item for item in _todo_here(me, admin, time.time(), project)
                     if item['kind'] == kind and item['id'] == ident), None)
        if item is None:
            return fail('该待办已处理或你已没有处理权限', 404)
        return ok(item=item, **scope)
    import daily
    import twin
    with store.project_scope('default'):
        preps = store.rows("SELECT project,task_id,created FROM twin_preps WHERE member_id=? ORDER BY created DESC LIMIT 5", (me,))
    # 第 18 步：「我的待办」顶部的今日计划；第 21 步：本人的开工准备包（只列标题与链接，内容只在本人打开时读取）
    return ok(**todo_feed(me, admin), **scope, plan=daily.today_plan(me), twin=dict(settings=twin.settings(me), preps=preps))
