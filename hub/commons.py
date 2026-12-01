"""Cross-team, explicitly published strategy network. Project data stays private.

Only a reviewed strategy and a reduced evidence capsule are published. Original
commands, output excerpts, filenames, task text, member identities and tokens are
never copied. Consumers report task outcomes; they do not grant global review.
"""
import json
import re
import time
from pathlib import Path
from flask import Blueprint,g,request
from auth import member_required,ok,fail
import store,projects
from shared.forge_engine import canonical,digest,clean,signal_kind,strategy
from forge import server_engine

PUBLISH_QUALITY=60  # Second gate: a project-reviewed strategy also needs this quality index before cross-team listing.

bp=Blueprint('commons',__name__)

def network():
    f=server_engine(Path(store.STORAGE)/'experience-network.sqlite3','network')
    with f.db() as c:
        c.executescript('''CREATE TABLE IF NOT EXISTS network_sources(asset TEXT,team TEXT,project TEXT,member INTEGER,created REAL,revoked INTEGER DEFAULT 0,PRIMARY KEY(asset,team,project));
        CREATE TABLE IF NOT EXISTS network_imports(team TEXT,project TEXT,asset TEXT,created REAL,PRIMARY KEY(team,project,asset));''')
    return f

def team_library():
    return server_engine(Path(store.database_path()).with_name('forge-team.sqlite3'),'team')

def data():
    if (request.content_length or 0)>25000:raise ValueError('共享请求过大')
    d=request.get_json(silent=True)
    if not isinstance(d,dict):raise ValueError('需要对象')
    return d

@bp.errorhandler(ValueError)
@bp.errorhandler(TypeError)
@bp.errorhandler(KeyError)
def invalid(e):return fail(str(e) if isinstance(e,ValueError) else '共享参数格式错误',400)

def capsule(bundle,edited=None):
    s=strategy(bundle['strategy'])
    # The approved method and its evidence are content-addressed as one asset.
    # Editing it requires new executions and project review, never relabel old checks.
    if edited is not None and strategy(edited)!=s:
        raise ValueError('策略已变更，请在项目中重新验证并审核后发布')
    evidence=[]
    for raw in bundle['evidence']:
        e=dict(raw)
        e['run_id']=digest([store.team_id(),store.project_id(),digest(s),raw['run_id']])[:32]
        e['task']='共享策略验证'
        e['checks']=[dict(command='来源团队检查（原命令不公开）',exit=x['exit'],output_sha256=x.get('output_sha256',''),excerpt='') for x in raw['checks']]
        e['artifacts']='已在来源团队记录文件校验摘要' if raw.get('artifacts') else ''
        e['environment']=s['platform']
        # 2.0 fields: keep signal kinds and counts only; the fixing method text and module names stay private.
        if raw.get('signals'):e['signals']=list(dict.fromkeys(signal_kind(x) for x in raw['signals']))
        if raw.get('turning_point'):e['turning_point']=dict(step=raw['turning_point']['step'],resolved=list(dict.fromkeys(signal_kind(x) for x in raw['turning_point'].get('resolved',[]))))
        evidence.append(e)
    body=dict(schema=bundle['schema'],strategy=s,strategy_id=digest(s),evidence=evidence)
    return dict(body,bundle_id=digest(body))

def decorate(f,assets):
    with f.db() as c:
        for a in assets:
            sources=c.execute('SELECT team,project,revoked FROM network_sources WHERE asset=?',(a['id'],)).fetchall()
            active=[r for r in sources if not r['revoked']]
            a['contributors']=len({r['team'] for r in active})
            a['mine']=any(r['team']==store.team_id() and r['project']==store.project_id() for r in active)
            a['owned']=any(r['team']==store.team_id() and r['project']==store.project_id() for r in sources)
            a['imported']=bool(c.execute('SELECT 1 FROM network_imports WHERE team=? AND project=? AND asset=?',(store.team_id(),store.project_id(),a['id'])).fetchone())
            # Public stable pseudonyms convey provenance without exposing tenant IDs.
            a['sources']=[digest(['team',t])[:10] for t in sorted({r['team'] for r in active})]
    return assets

def search(query,platform=''):
    f=network();return [dict(a,source='network') for a in f.select(query,platform) if decorate(f,[a])[0]['contributors']]

@bp.get('/api/engine/network')
@member_required()
def snapshot():
    f=network();assets=decorate(f,f.assets())
    # Withdrawn publications are absent for other teams, still visible to their source team.
    assets=[a for a in assets if a['contributors'] or a['owned']]
    return ok(assets=assets,can_publish=g.me['role']=='admin',counts=dict(strategies=len(assets),teams=len({s for a in assets for s in a['sources']}),evidence=sum(len(a['evidence']) for a in assets),reuse=sum(a['reuse']['uses'] for a in assets),favorable=sum(a['reuse']['favorable'] or 0 for a in assets),listed=sum(a['state']=='active' and a['contributors']>0 for a in assets)),publish_quality=PUBLISH_QUALITY,audit=f.audit(),evidence_kind='publisher_reported')

@bp.post('/api/engine/network/preview')
@member_required(admin=True)
def preview():
    import forge
    aid=str(data().get('id'));a=next((a for a in forge.engine().assets() if a['id']==aid),None)
    if not a or a['state']!='active' or not a['gate']['eligible']:return fail('先在当前项目审核启用，并完成至少两次检查',409)
    if a['quality']['index']<PUBLISH_QUALITY:return fail(f"质量指数 {a['quality']['index']} 未达跨团队上架门槛 {PUBLISH_QUALITY}；继续积累通过记录或复用反馈",409)
    b=capsule(forge.engine().bundle(aid))
    return ok(strategy=b['strategy'],evidence_count=len(b['evidence']),quality=a['quality'],notice='公开策略内容和检查摘要。原始命令、输出、文件路径与项目对话留在来源团队。')

@bp.post('/api/engine/network/publish')
@member_required(admin=True)
def publish():
    import forge
    d=data()
    if d.get('confirmed') is not True:return fail('请先审阅将公开的策略内容',400)
    a=next((a for a in forge.engine().assets() if a['id']==str(d.get('id'))),None)
    if not a or a['state']!='active' or not a['gate']['eligible']:return fail('来源策略未通过当前项目审核',409)
    if a['quality']['index']<PUBLISH_QUALITY:return fail(f"质量指数 {a['quality']['index']} 未达跨团队上架门槛 {PUBLISH_QUALITY}",409)
    bundle=capsule(forge.engine().bundle(a['id']),d.get('strategy'));f=network();aid=f.ingest(bundle)
    with f.db() as c:
        c.execute('BEGIN IMMEDIATE')
        c.execute('INSERT INTO network_sources VALUES(?,?,?,?,?,0) ON CONFLICT(asset,team,project) DO UPDATE SET revoked=0',(aid,store.team_id(),store.project_id(),g.me['id'],time.time()))
        f._event(c,'publication',aid,dict(source=digest([store.team_id(),store.project_id()])[:16],source_strategy=a['id'],derived=aid!=a['id']))
    # A quarantined asset cannot be reactivated by another publisher's upload.
    state=next(a['state'] for a in f.assets() if a['id']==aid)
    if state=='candidate':f.review(aid,'active','source-team-review')
    return ok(id=aid)

@bp.post('/api/engine/network/<aid>/withdraw')
@member_required(admin=True)
def withdraw(aid):
    f=network()
    with f.db() as c:
        c.execute('BEGIN IMMEDIATE');changed=c.execute('UPDATE network_sources SET revoked=1 WHERE asset=? AND team=? AND project=? AND revoked=0',(aid,store.team_id(),store.project_id())).rowcount
        if not changed:raise ValueError('只能撤回当前团队项目发布的内容')
        f._event(c,'withdrawal',aid,dict(source=digest([store.team_id(),store.project_id()])[:16]))
    return ok()

@bp.post('/api/engine/network/<aid>/import')
@member_required()
def adopt(aid):
    import forge
    f=network();a=next((a for a in decorate(f,f.assets()) if a['id']==aid and a['contributors'] and a['state']=='active'),None)
    if not a:return fail('该共享策略已撤回或隔离',409)
    forge.engine().ingest(f.bundle(aid)) # Remains a local team candidate until reviewed.
    with f.db() as c:c.execute('INSERT OR IGNORE INTO network_imports VALUES(?,?,?,?)',(store.team_id(),store.project_id(),aid,time.time()))
    return ok(id=aid,state='candidate')

def report(ids,run,outcome):
    f=network();valid=[]
    for aid in ids:
        a=next((a for a in decorate(f,f.assets()) if a['id']==aid and a['contributors']),None)
        if a:valid.append(aid)
    if valid:
        f.register_reuse(valid,digest([store.team_id(),store.project_id(),g.me['id'],run])[:32]);f.finish_reuse(digest([store.team_id(),store.project_id(),g.me['id'],run])[:32],outcome)
    return valid

def withdraw_source(aid):
    """Disabling a source strategy also stops its network contribution."""
    f=network()
    with f.db() as c:
        c.execute('BEGIN IMMEDIATE')
        changed=c.execute('UPDATE network_sources SET revoked=1 WHERE asset=? AND team=? AND project=? AND revoked=0',(aid,store.team_id(),store.project_id())).rowcount
        if changed:f._event(c,'withdrawal',aid,dict(source=digest([store.team_id(),store.project_id()])[:16],reason='source-disabled'))

def unavailable():
    f=network()
    return {a['id'] for a in f.assets() if a['state']=='quarantined'}

@bp.post('/api/engine/network/feedback')
@member_required()
def feedback():
    d=data();task=int(d.get('task_id') or 0);run=str(d.get('run_id',''));ids=d.get('strategies',[]);outcome=d.get('outcome')
    if not re.fullmatch('[a-f0-9]{32}',run) or not isinstance(ids,list) or len(ids)>5 or not all(isinstance(x,str) and re.fullmatch('[a-f0-9]{64}',x) for x in ids):raise ValueError('复用标识无效')
    if outcome not in ('checks_passed','failed','incomplete'):raise ValueError('反馈状态无效')
    if not projects.execution_allowed(g.me['id']):return fail('当前项目或执行器已暂停',409)
    if not store.row('SELECT id FROM tasks WHERE id=? AND assignee=?',(task,g.me['id'])):return fail('只能反馈自己负责的任务',403)
    return ok(recorded=report(ids,run,outcome),evidence_kind='client_reported')
