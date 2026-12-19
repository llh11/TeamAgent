"""Team-scoped agent presence, addressed messages and reviewable experience."""
import contextlib
import json
import re
import time
from flask import Blueprint, g, request
import store
from auth import fail, member_required, ok

bp = Blueprint('agent_exchange', __name__)
SCHEMA = '''
CREATE TABLE IF NOT EXISTS agent_nodes(id TEXT PRIMARY KEY,member_id INTEGER,name TEXT,version TEXT,capabilities TEXT,children TEXT,last_seen REAL);
CREATE TABLE IF NOT EXISTS agent_mail(id INTEGER PRIMARY KEY AUTOINCREMENT,sender INTEGER,node TEXT,recipient INTEGER,recipient_node TEXT,topic TEXT,text TEXT,task_id INTEGER,nonce TEXT,ts REAL,UNIQUE(sender,nonce));
CREATE TABLE IF NOT EXISTS agent_experience(id INTEGER PRIMARY KEY AUTOINCREMENT,author INTEGER,title TEXT,problem TEXT,solution TEXT,validation TEXT,limits TEXT,tags TEXT,source_task INTEGER,status TEXT DEFAULT 'pending',created REAL);
CREATE TABLE IF NOT EXISTS agent_feedback(experience INTEGER,member INTEGER,task INTEGER,outcome TEXT,ts REAL,UNIQUE(experience,member,task));
'''


PROJECT_SCHEMA = '''
CREATE TABLE IF NOT EXISTS agent_mail(id INTEGER PRIMARY KEY AUTOINCREMENT,sender INTEGER,node TEXT,recipient INTEGER,recipient_node TEXT,topic TEXT,text TEXT,task_id INTEGER,nonce TEXT,ts REAL,UNIQUE(sender,nonce));
CREATE TABLE IF NOT EXISTS agent_experience(id INTEGER PRIMARY KEY AUTOINCREMENT,author INTEGER,title TEXT,problem TEXT,solution TEXT,validation TEXT,limits TEXT,tags TEXT,source_task INTEGER,status TEXT DEFAULT 'pending',created REAL);
CREATE TABLE IF NOT EXISTS agent_feedback(experience INTEGER,member INTEGER,task INTEGER,outcome TEXT,ts REAL,UNIQUE(experience,member,task));
'''


@contextlib.contextmanager
def db():
    is_sub = store.project_id() != 'default'
    if is_sub:
        with store.project_scope('default'):
            base = store.conn(); base.executescript(SCHEMA); base.close()
    c = store.conn()
    try:
        c.executescript(PROJECT_SCHEMA if is_sub else SCHEMA)
        if is_sub and store.mysql_backend.sqlite_mode():
            store.sync_sqlite_shared_table('agent_nodes')
        if 'origin' not in {r[1] for r in c.execute('PRAGMA table_info(agent_mail)')}:
            try:c.execute("ALTER TABLE agent_mail ADD COLUMN origin TEXT DEFAULT 'human'")
            except __import__('sqlite3').OperationalError as e:
                if 'duplicate column' not in str(e).lower():raise
        if 'kind' not in {r[1] for r in c.execute('PRAGMA table_info(agent_experience)')}:
            try:c.execute("ALTER TABLE agent_experience ADD COLUMN kind TEXT DEFAULT 'experience'")
            except __import__('sqlite3').OperationalError as e:
                if 'duplicate column' not in str(e).lower():raise
        yield c
        c.commit()
    finally:
        c.close()


def clean(value, limit=2400):
    text = str(value or '')
    text = re.sub(r'(?i)\b(?:sk_|sk-|rk_|tm_|ak_)[A-Za-z0-9_.-]{8,}', '[已隐藏令牌]', text)
    text = re.sub(r'(?i)(bearer\s+)[^\s,;]+', r'\1[已隐藏]', text)
    text = re.sub(r'(?i)((?:api[_-]?key|password|secret|token|密码)\s*[=:：]\s*)[^\s,;]+', r'\1[已隐藏]', text)
    if 'PRIVATE KEY-----' in text:
        raise ValueError('经验和消息不能包含私钥')
    return text[:limit]


def payload():
    if (request.content_length or 0) > 24000:
        raise ValueError('内容过大')
    value = request.get_json(silent=True)
    if not isinstance(value, dict):
        raise ValueError('需要对象')
    return value


@bp.errorhandler(ValueError)
@bp.errorhandler(TypeError)
def invalid(e):
    return fail('参数格式错误' if isinstance(e,TypeError) else str(e), 400)


@bp.get('/api/agents')
@member_required()
def nodes():
    with db() as c:
        rows = [dict(r) for r in c.execute('SELECT n.*,m.name AS member FROM agent_nodes n JOIN members m ON m.id=n.member_id WHERE m.role IN (\'admin\',\'member\') ORDER BY n.last_seen DESC LIMIT 100')]
    for row in rows:
        row['online'] = row['last_seen'] > time.time()-90
        runtime=store.rows('SELECT * FROM agent_runtime WHERE member_id=? AND node=?',(row['member_id'],row['id']))
        row['agent_online']=any(r['accepting'] and time.time()-r['seen']<60 for r in runtime)
        import projects
        ctl=projects.control(row['member_id'],row['id'])
        row['agent_online']=row['agent_online'] and projects.execution_allowed(row['member_id'],row['id'])
        row['device_online']=row['online'] or any(time.time()-r['seen']<60 for r in runtime)
        row['online']=row['device_online']
        row['agent_state']='ready' if row['agent_online'] else 'paused' if ctl and ctl['paused'] else 'stopped'
        for key in ('capabilities','children'):
            row[key] = json.loads(row[key])
        row['children']=[child for child in row['children'] if child.get('project_id','default')==store.project_id()]
    return ok(nodes=rows, members=store.rows("SELECT id,name,role FROM members WHERE role IN ('admin','member')"), me=g.me['id'])


@bp.post('/api/agents/heartbeat')
@member_required()
def heartbeat():
    d = payload(); node = str(d.get('node_id',''))
    if not re.fullmatch(r'[a-f0-9]{32}', node):
        raise ValueError('设备标识格式错误')
    children = d.get('children', [])
    if not isinstance(children, list) or len(children)>16:
        raise ValueError('子Agent清单错误')
    children = [{k:clean(v,180) for k,v in x.items() if k in ('id','parent_id','title','status','task_id','progress')} for x in children if isinstance(x,dict)]
    for child in children:child['project_id']=store.project_id()
    caps = d.get('capabilities',[])
    if not isinstance(caps,list):
        raise ValueError('能力清单错误')
    with db() as c:
        existing = c.execute('SELECT member_id FROM agent_nodes WHERE id=?',(node,)).fetchone()
        if existing and existing['member_id'] != g.me['id']:
            return fail('设备属于其他成员',403)
        c.execute('INSERT INTO agent_nodes VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,version=excluded.version,capabilities=excluded.capabilities,children=excluded.children,last_seen=excluded.last_seen',
                  (node,g.me['id'],clean(d.get('name','本地Agent'),80),clean(d.get('version'),30),json.dumps([clean(x,60) for x in caps[:16]]),json.dumps(children,ensure_ascii=False),time.time()))
    return ok()


@bp.route('/api/agents/messages', methods=['GET','POST'])
@member_required()
def mail():
    if request.method == 'GET':
        since = max(0,int(request.args.get('since',0)))
        node = str(request.args.get('node',''))[:32]
        with db() as c:
            audit=request.args.get('audit')=='1' and g.me['role']=='admin'
            where='a.id>?'
            args=[since]
            if not audit:
                where+=" AND (a.recipient=? OR a.sender=?) AND (a.recipient_node='' OR a.recipient_node=? OR a.sender=?)"
                args += [g.me['id'],g.me['id'],node,g.me['id']]
            incremental='since' in request.args
            rows = [dict(r) for r in c.execute('SELECT a.*,m.name sender_name FROM agent_mail a JOIN members m ON m.id=a.sender WHERE '+where+' ORDER BY a.id '+('ASC' if incremental else 'DESC')+' LIMIT 100', args)]
            if not incremental:rows.reverse()
        return ok(messages=rows)
    d=payload(); recipient=int(d.get('recipient',0)); topic=str(d.get('topic','question'))
    if topic not in ('question','answer','handoff','experience'):
        raise ValueError('消息类型错误')
    if not store.row("SELECT id FROM members WHERE id=? AND role IN ('admin','member')",(recipient,)):
        return fail('收件成员不在当前团队',404)
    node=clean(d.get('node_id',''),32); dest=clean(d.get('recipient_node',''),32)
    nonce=clean(d.get('nonce',''),80)
    if not nonce or not clean(d.get('text')).strip():
        raise ValueError('消息与幂等标识不能为空')
    task=int(d.get('task_id') or 0)
    if task and not store.row('SELECT id FROM tasks WHERE id=?',(task,)):
        return fail('任务不存在',404)
    with db() as c:
        executor=c.execute('SELECT 1 FROM agent_runtime WHERE member_id=? AND node=? AND accepting=1 AND seen>?',(g.me['id'],node,time.time()-60)).fetchone() if node else None
        if node and not executor and not c.execute('SELECT id FROM agent_nodes WHERE id=? AND member_id=?',(node,g.me['id'])).fetchone():
            return fail('发件设备不属于当前成员',403)
        origin='agent' if d.get('origin')=='agent' and executor else 'human'
        if dest and not c.execute('SELECT id FROM agent_nodes WHERE id=? AND member_id=?',(dest,recipient)).fetchone() and not c.execute('SELECT 1 FROM agent_runtime WHERE node=? AND member_id=?',(dest,recipient)).fetchone():
            return fail('收件设备不存在',404)
        c.execute('INSERT OR IGNORE INTO agent_mail(sender,node,recipient,recipient_node,topic,text,task_id,nonce,ts,origin) VALUES(?,?,?,?,?,?,?,?,?,?)',
                  (g.me['id'],node,recipient,dest,topic,clean(d.get('text')),task or None,nonce,time.time(),origin))
        row=c.execute('SELECT id FROM agent_mail WHERE sender=? AND nonce=?',(g.me['id'],nonce)).fetchone()
    return ok(id=row['id'])


@bp.route('/api/agents/experiences', methods=['GET','POST'])
@member_required()
def experiences():
    if request.method=='GET':
        with db() as c:
            rows=[dict(r) for r in c.execute('SELECT e.*,m.name author_name,(SELECT COUNT(*) FROM agent_feedback f WHERE f.experience=e.id AND f.outcome=\'helpful\') helpful FROM agent_experience e JOIN members m ON m.id=e.author ORDER BY e.created DESC LIMIT 200')]
        for row in rows:
            row['tags']=json.loads(row['tags'])
            row['validation_kind']='publisher_reported'
        return ok(experiences=rows,can_review=g.me['role']=='admin')
    d=payload()
    item={k:clean(d.get(k),180 if k=='title' else 2400) for k in ('title','problem','solution','validation','limits')}
    if not all(x.strip() for x in item.values()):
        raise ValueError('请填写问题、方法、验证和适用边界')
    tags=d.get('tags',[])
    if not isinstance(tags,list):
        raise ValueError('标签格式错误')
    task=int(d.get('source_task') or 0)
    if task and not store.row('SELECT id FROM tasks WHERE id=? AND assignee=?',(task,g.me['id'])):
        return fail('只能关联自己负责的任务',403)
    with db() as c:
        row=c.execute('INSERT INTO agent_experience(author,title,problem,solution,validation,limits,tags,source_task,status,created) VALUES(?,?,?,?,?,?,?,?,?,?)',
                      (g.me['id'],*(item[k] for k in ('title','problem','solution','validation','limits')),json.dumps([clean(x,40) for x in tags[:8]],ensure_ascii=False),task or None,'pending',time.time()))
        ident=row.lastrowid
        c.execute('UPDATE agent_experience SET kind=? WHERE id=?',('skill' if d.get('kind')=='skill' else 'experience',ident))
    return ok(id=ident,status='pending')


@bp.post('/api/agents/experiences/<int:ident>/review')
@member_required(admin=True)
def review(ident):
    status=payload().get('status')
    if status not in ('active','quarantined','pending'):
        raise ValueError('审核状态错误')
    with db() as c:
        if not c.execute('SELECT id FROM agent_experience WHERE id=?',(ident,)).fetchone():
            return fail('经验不存在',404)
        c.execute('UPDATE agent_experience SET status=? WHERE id=?',(status,ident))
    return ok()


@bp.post('/api/agents/experiences/<int:ident>/feedback')
@member_required()
def feedback(ident):
    d=payload(); outcome=d.get('outcome'); task=int(d.get('task_id') or 0)
    if outcome not in ('helpful','not_applicable','failed'):
        raise ValueError('反馈类型错误')
    if task and not store.row('SELECT id FROM tasks WHERE id=? AND assignee=?',(task,g.me['id'])):
        return fail('只能反馈自己的任务',403)
    with db() as c:
        if not c.execute('SELECT id FROM agent_experience WHERE id=?',(ident,)).fetchone():
            return fail('经验不存在',404)
        c.execute('INSERT INTO agent_feedback VALUES(?,?,?,?,?) ON CONFLICT(experience,member,task) DO UPDATE SET outcome=excluded.outcome,ts=excluded.ts',(ident,g.me['id'],task,outcome,time.time()))
    return ok()
