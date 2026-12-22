"""Team-owned project partitions; a request never changes another device's selection."""
import json
import os
import re
import secrets
import time
from flask import Blueprint, g, request
import store
from auth import find_member_by_token
from auth import fail, member_required, ok

bp = Blueprint('projects', __name__)
SCHEMA = '''CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,name TEXT,state TEXT,
 priority INTEGER,instructions TEXT,created REAL);
CREATE TABLE IF NOT EXISTS executor_controls(member_id INTEGER,node TEXT,paused INTEGER,note TEXT,
 actor INTEGER,updated REAL,PRIMARY KEY(member_id,node));'''


def initialize():
    with store.project_scope('default'):
        store.conn().close()


def listing():
    initialize()
    with store.project_scope('default'):
        cfg = store.conf()
        default = dict(id='default',name=cfg['project_name'],state=cfg.get('project_state','active'),
                       priority=cfg.get('project_priority',5),instructions=cfg.get('project_instructions',''),
                       kind=cfg.get('project_kind','dev'))
        rows = store.rows('SELECT * FROM projects ORDER BY priority,created')
        for r in rows:
            r['kind'] = r.get('kind') or 'dev'
        return [default]+rows


def current():
    return next((p for p in listing() if p['id']==store.project_id()), None)


KINDS = {'general': '通用项目', 'dev': '研发项目', 'research': '科研 · 论文项目'}   # 第 06 段：新增通用项目并作为默认


def is_research():
    """项目性质只改变任务清单展示与规划入口; 调度、执行器、经验库和共享代码两类项目共用。"""
    p = current()
    return bool(p and p.get('kind') == 'research')


def owner_id():
    with store.project_scope('default'):
        cfg=store.conf()
        if cfg.get('owner_member'):
            return int(cfg['owner_member'])
        first=store.row("SELECT id FROM members WHERE role='admin' ORDER BY id LIMIT 1")
        if first:
            store.set_cfg('owner_member',first['id'])
            return first['id']


def control(mid, node):
    return store.row('SELECT * FROM executor_controls WHERE member_id=? AND node IN (?,\'\') ORDER BY paused DESC LIMIT 1',(mid,node))


def execution_allowed(mid, node=None):
    p=current()
    if not p or p['state']!='active':return False
    c=control(mid,node if node is not None else request.headers.get('X-Agent-Node','') if request else '')
    return not (c and c['paused'])


def install(app):
    @app.before_request
    def choose_project():
        g.project_context=store._project.set('default')
        if request.path == '/mcp' or request.path.startswith('/api/runner-node/'):
            # 节点凭证路径由 runner_nodes 自行校验凭证并按作业所属项目切换作用域
            return
        if request.args.get('sig') and re.fullmatch(r'/api/assets/\d+/file', request.path):
            from auth import _token as _req_token
            if not _req_token():
                # 无 Bearer Token 的签名下载链接由 asset_file() 验签后自行切换团队与项目作用域
                return
        pid=request.headers.get('X-Project-ID') or request.args.get('project_id') or 'default'
        if pid=='default':
            return
        if not re.fullmatch(r'[a-f0-9]{32}',pid):
            return fail('项目标识无效',400)
        from auth import _token
        if not find_member_by_token(_token(),'id'):
            return fail('未登录或令牌无效',401)
        project=next((p for p in listing() if p['id']==pid),None)
        if not project:
            return fail('项目不存在或不属于当前团队',404,project_not_found=True)
        store._project.set(pid)

    @app.teardown_request
    def clear_project(exc):
        if hasattr(g,'project_context'):
            store._project.reset(g.project_context)


@bp.get('/api/projects')
@member_required()
def get_projects():
    items=listing()
    for p in items:
        with store.project_scope(p['id']):
            p['tasks']=store.row("SELECT COUNT(*) n FROM tasks WHERE status!='cancelled'")['n']
            p['done']=store.row("SELECT COUNT(*) n FROM tasks WHERE status='done'")['n']
    with store.project_scope('default'):
        cfg=store.conf()
    return ok(projects=items,current=store.project_id(),owner_id=owner_id(),kinds=KINDS,
              team_name=cfg.get('team_name') or cfg['project_name'],can_manage=g.me['role']=='admin')


class ProjectLimit(Exception):
    pass


def new_project(name, kind='general', brief='', instructions='', actor=None, kickoff=None, deadline=None):
    """在当前团队里新建项目分区并返回编号（第 20 步：团队负责人同意组织请求后也走这里）。"""
    pid=secrets.token_hex(16)
    initialize()
    with store.project_scope('default'):
        with store.tx() as c:
            if c.execute('SELECT COUNT(*) FROM projects').fetchone()[0]>=100:
                raise ProjectLimit('团队最多 101 个项目')
            os.makedirs(os.path.dirname(store.project_path(pid)),mode=0o700)
            with store.project_scope(pid):
                store.set_cfg('project_name',name)
                store.set_cfg('project_state','active')
                store.set_cfg('plan_version',0)
                store.set_cfg('brief',str(brief or '')[:10000])
                store.set_cfg('deploy_site','work-'+pid[:12])
                import materials
                materials.save(kickoff, deadline)
            c.execute("INSERT INTO projects(id,name,state,priority,instructions,created,kind) VALUES(?,?,'active',5,?,?,?)",
                      (pid,name,str(instructions or '')[:4000],time.time(),kind))
        store.event(actor,'project',f'创建{KINDS[kind]}：'+name)
    return pid


@bp.post('/api/projects')
@member_required(admin=True)
def create():
    d=request.get_json(silent=True) or {}
    name=str(d.get('name') or '').strip()
    if not name or len(name)>80:
        return fail('项目名称需要 1–80 个字符')
    kind=d.get('kind') if d.get('kind') in KINDS else 'general'   # 第 06 段：新建项目默认通用
    import materials
    try:
        deadline=materials.parse_deadline(d.get('deadline_ts'))
        pid=new_project(name,kind,d.get('brief') or '',d.get('instructions') or '',g.me['id'],d.get('kickoff'),deadline)
    except (ProjectLimit,ValueError,TypeError) as e:
        return fail(str(e))
    paper_id=None
    if kind=='research':  # 科研项目自带一篇论文, 套用章节模板(默认 AI 起草 · 人核改)
        import papers
        with store.project_scope(pid):
            paper_id=papers.create_paper(dict(title=str(d.get('paper_title') or name), kind=d.get('paper_kind') or 'paper',
                                              goal=str(d.get('brief') or d.get('instructions') or ''), venue=d.get('venue') or '',
                                              deadline_ts=deadline, template='draft'), g.me['id'])
    return ok(project_id=pid, kind=kind, paper_id=paper_id)


@bp.get('/api/kickoff')
@member_required()
def kickoff_get():
    import materials
    with store.project_scope('default'):
        planned=store.rows("SELECT id,name,skills FROM members WHERE planned=1 AND role='member' ORDER BY id")
    return ok(planned=planned,**materials.view())


@bp.post('/api/kickoff')
@member_required(admin=True)
def kickoff_set():
    """开工后补充场景信息；文件走资料库接口，文件夹为「项目资料」。"""
    import materials
    materials.save(request.get_json(silent=True))
    store.bump_plan_version()
    return ok(**materials.view())


@bp.post('/api/projects/<pid>')
@member_required(mcp=False)
def edit(pid):
    if g.me['role'] != 'admin':
        from enterprise_access import role_for
        if pid != store.project_id() or role_for(g.me) != 'project_owner':
            return fail('需要团队管理员或当前项目负责人权限', 403)
        return edit_owned_project(pid)
    p=next((p for p in listing() if p['id']==pid),None)
    if not p:return fail('项目不存在',404)
    d=request.get_json(silent=True) or {}
    name=str(d.get('name',p['name'])).strip()
    state=d.get('state',p['state'])
    try:priority=int(d.get('priority',p['priority']))
    except (ValueError,TypeError):return fail('项目优先级需要 1–10')
    if state not in ('active','paused','completed','archived') or not 1<=priority<=10 or not name or len(name)>80:
        return fail('项目状态、名称或优先级无效')
    instructions=str(d.get('instructions',p['instructions']))[:4000]
    kind=d.get('kind') if d.get('kind') in KINDS else p.get('kind','dev')
    with store.project_scope('default'):
        if pid=='default':
            for k,v in dict(project_state=state,project_priority=priority,project_instructions=instructions,project_kind=kind).items():store.set_cfg(k,v)
        else:store.run('UPDATE projects SET name=?,state=?,priority=?,instructions=?,kind=? WHERE id=?',(name,state,priority,instructions,kind,pid))
    with store.project_scope(pid):
        with store.tx() as db:
            store.set_cfg_in_tx(db, 'project_name', name)
            store.set_cfg_in_tx(db, 'project_state', state)
            if 'brief' in d:
                store.set_cfg_in_tx(db, 'brief', str(d['brief'])[:10000])
            store.bump_plan_version(db)
            db.execute('INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)',
                       (time.time(), g.me['id'], None, 'project', f'项目调整：{name} · {KINDS[kind]} · {state} · 优先级 {priority}'))
        if kind=='research' and p.get('kind')!='research' and not store.row("SELECT 1 x FROM papers WHERE status!='deleted'"):
            import papers
            papers.create_paper(dict(title=name, goal=str(d.get('brief') or instructions or ''), template='draft'), g.me['id'])
    return ok()


# Preserve the existing MCP admin tool's discovery and dispatch classification.
edit.mcp_role = 'admin'


def edit_owned_project(pid):
    data = request.get_json(silent=True) or {}
    if (not isinstance(data, dict) or not data or data.keys() - {'priority', 'instructions'}
            or ('instructions' in data and not isinstance(data['instructions'], str))
            or ('priority' in data and (type(data['priority']) is not int or not 1 <= data['priority'] <= 10))):
        return fail('项目负责人可调整优先级和工作指引')
    if not execution_allowed(g.me['id']):
        return fail('当前项目处于只读状态', 409)
    with store.project_scope('default'), store.tx() as db:
        if pid == 'default':
            if store.get_cfg_in_tx(db, 'project_state', 'active', for_update=True) != 'active':
                return fail('当前项目处于只读状态', 409)
            for field, value in data.items():
                store.set_cfg_in_tx(db, 'project_' + field, value[:4000] if field == 'instructions' else value)
        else:
            row = db.execute("SELECT state,priority,instructions FROM projects WHERE id=? FOR UPDATE", (pid,)).fetchone()
            if not row or row['state'] != 'active':
                return fail('当前项目处于只读状态', 409)
            db.execute('UPDATE projects SET priority=?,instructions=? WHERE id=?',
                       (data.get('priority', row['priority']), data.get('instructions', row['instructions'] or '')[:4000], pid))
    import humans

    humans.audit('enterprise.project_owner_edit', f'project:{pid}', {'fields': sorted(data)})
    return ok()


@bp.get('/api/projects/next')
@member_required()
def recommend():
    import contextlib
    import tasks
    candidates=[]
    now=time.time()
    for p in listing():
        if p['state']!='active':continue
        with store.project_scope(p['id']):
            if not execution_allowed(g.me['id']):continue
            work=tasks.all_tasks();by_id={t['id']:t for t in work}
            running=[t for t in work if t['status']=='doing']
            with contextlib.closing(store.conn()) as db:
                claimable=[t for t in work if not tasks.eligibility(t,by_id,now) and
                           (t['status']=='doing' or not tasks.running_conflict(t,running,db,now))]
            mine=[t for t in claimable if t['assignee']==g.me['id']]
            runtimes=store.executor_status()
            available=bool(mine) or any(not runtimes.get(t['assignee'],{}).get('online') for t in claimable)
            if available:candidates.append((0 if any(t['status']=='doing' for t in mine) else 1,p['priority'],p['id']))
    return ok(project_id=min(candidates)[2] if candidates else None)


@bp.post('/api/agents/control')
@member_required()
def set_control():
    d=request.get_json(silent=True) or {}
    try:mid=int(d.get('member_id') or g.me['id'])
    except (TypeError,ValueError):return fail('成员无效')
    if mid!=g.me['id'] and g.me['role']!='admin':return fail('只能调控自己的设备',403)
    if not store.row("SELECT id FROM members WHERE id=? AND role IN ('admin','member')",(mid,)):return fail('成员不存在',404)
    if type(d.get('paused')) is not bool:return fail('需要 paused 布尔值')
    node=str(d.get('node') or '')[:64]
    initialize()
    store.run('INSERT INTO executor_controls VALUES(?,?,?,?,?,?) ON CONFLICT(member_id,node) DO UPDATE SET paused=excluded.paused,note=excluded.note,actor=excluded.actor,updated=excluded.updated',
              (mid,node,int(d['paused']),str(d.get('note') or '')[:180],g.me['id'],time.time()))
    store.event(g.me['id'],'control',f'成员 #{mid} Agent '+('暂停接单' if d['paused'] else '允许接单'))
    import recovery
    recovery.run_once(force=True)
    return ok()
