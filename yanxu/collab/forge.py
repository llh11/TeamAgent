"""Project-scoped Forge registry. Client evidence is explicitly publisher reported."""
import json
from pathlib import Path
import re
from flask import Blueprint, g, request
from auth import fail, member_required, ok
import projects
import store
from shared.forge_engine import Forge, clean
from shared import mysql_backend

bp = Blueprint('forge', __name__)


def engine():
    return server_engine(Path(store.project_path()).with_name('forge.sqlite3'), 'project')


def server_engine(path, scope):
    return Forge(path, scope, reported=True, connect=store.connect_file)


def body():
    if (request.content_length or 0) > 100000: raise ValueError('引擎请求过大')
    d = request.get_json(silent=True)
    if not isinstance(d, dict): raise ValueError('需要 JSON 对象')
    return d


@bp.errorhandler(ValueError)
@bp.errorhandler(TypeError)
@bp.errorhandler(KeyError)
def invalid(e):
    return fail(str(e) if isinstance(e, ValueError) else '引擎参数格式错误', 400)


def contribution(assets):
    """Contribution points derived from records (no separate ledger, so nothing is counted twice).

    Admitted strategy: quality index / 10. Each passing reuse by another member: quality / 20 (1–5).
    Admitted strategy whose resolved signals fill a team experience gap: +3 per signal.
    Points are a team display of contribution; they do not convert to model quota or money.
    """
    f = engine(); authors = {}
    with f.db() as c:
        for r in c.execute("SELECT asset,body FROM forge_events WHERE scope=? AND kind='submission' ORDER BY seq", (f.scope,)):
            author = json.loads(r['body']).get('author'); known = authors.setdefault(r['asset'], [])
            if author and author not in known: known.append(author)
        reuse = c.execute("SELECT run,asset FROM forge_reuse WHERE scope=? AND outcome='checks_passed'", (f.scope,)).fetchall()
    failed_signals = {x for a in assets for e in a['evidence'] if e['outcome'] == 'failed' for x in e.get('signals', [])}
    board = {}
    def add(member, kind, points):
        row = board.setdefault(member, dict(member_id=member, points=0, admitted=0, reused=0, gaps=0))
        row['points'] += points; row[kind] += 1
    for a in assets:
        q = a['quality']['index']
        for m in authors.get(a['id'], []):
            if not a['stages']['admitted']: continue
            add(m, 'admitted', round(q / 10))
            for x in {x for e in a['evidence'] if e['outcome'] == 'checks_passed' for x in (e.get('turning_point') or {}).get('resolved', [])} & failed_signals:
                add(m, 'gaps', 3)
        for r in reuse:
            if r['asset'] != a['id']: continue
            user = int(r['run'].split(':')[0]) if ':' in r['run'] and r['run'].split(':')[0].isdigit() else None
            for m in authors.get(a['id'], []):
                if m != user: add(m, 'reused', max(1, round(q / 20)))
    names = {r['id']: r['name'] for r in store.rows('SELECT id,name FROM members')}
    result = [dict(row, name=names.get(row['member_id'], '成员 #' + str(row['member_id']))) for row in board.values()]
    return sorted(result, key=lambda r: -r['points'])[:20]


@bp.get('/api/engine')
@member_required()
def overview():
    snap = engine().snapshot()
    return ok(**snap, contribution=contribution(snap['assets']), points_note='贡献积分按记录推导：准入 = 质量指数/10，他人复用通过 = 质量指数/20（1–5），填补经验缺口 +3；仅用于团队展示，不兑换额度',
              can_review=g.me['role'] == 'admin', project_id=store.project_id())


@bp.post('/api/engine/policy')
@member_required(admin=True)
def configure():
    return ok(policy=engine().configure(body()), actor=g.me['id'])


@bp.get('/api/engine/search')
@member_required()
def search():
    if not projects.execution_allowed(g.me['id']): return ok(matches=[], paused=True)
    import commons
    query=str(request.args.get('q',''))[:2000];platform=str(request.args.get('platform',''))[:40]
    if not engine().configure()['enabled']:return ok(matches=[],paused=True)
    matches=engine().select(query,platform)
    matches += [dict(a,source='team_library') for a in commons.team_library().select(query,platform) if a['id'] not in {m['id'] for m in matches}]
    matches += [a for a in commons.search(query,platform) if a['id'] not in {m['id'] for m in matches}]
    blocked=commons.unavailable()
    matches=[a for a in matches if a['id'] not in blocked and (engine().configure()['mode']!='repair' or a['strategy']['intent']=='repair')]
    matches.sort(key=lambda a:(a['score'],a['gate']['successful_runs']),reverse=True)
    return ok(matches=matches[:5])


@bp.post('/api/engine/bundles')
@member_required()
def submit():
    d = body(); task = int(d.get('source_task') or 0)
    if not projects.execution_allowed(g.me['id']): return fail('当前项目或 Agent 已暂停', 409)
    if task and not store.row('SELECT id FROM tasks WHERE id=? AND assignee=?', (task, g.me['id'])): return fail('只能关联自己当前负责的任务', 403)
    f = engine()
    if not f.configure()['enabled']: return fail('当前项目已停用引擎', 409)
    aid = f.ingest(d.get('bundle'))
    with f.db() as c:
        c.execute('BEGIN IMMEDIATE'); f._event(c, 'submission', aid, dict(author=g.me['id'], task=task, evidence_kind='client_reported'))
    return ok(id=aid, status=next(a['state'] for a in f.assets() if a['id'] == aid), evidence_kind='client_reported')


@bp.post('/api/engine/strategies/<aid>/review')
@member_required(admin=True)
def review(aid):
    import commons
    state=body().get('state');engine().review(aid,state,str(g.me['id']))
    # Team-wide experience survives project boundaries, with the same audit gate.
    library=commons.team_library();library.ingest(commons.capsule(engine().bundle(aid)));library.review(aid,state,str(g.me['id']))
    if state!='active':commons.withdraw_source(aid)
    return ok()


@bp.get('/api/engine/strategies/<aid>/bundle')
@member_required()
def export(aid):
    return ok(bundle=engine().bundle(aid))


@bp.post('/api/engine/feedback')
@member_required()
def feedback():
    d = body(); run = str(d.get('run_id', '')); task = int(d.get('task_id') or 0)
    if not re.fullmatch(r'[a-f0-9]{32}', run): raise ValueError('运行标识无效')
    if not store.row('SELECT id FROM tasks WHERE id=? AND assignee=?', (task, g.me['id'])): return fail('只能反馈自己负责的任务', 403)
    if not projects.execution_allowed(g.me['id']):return fail('当前项目或执行器已暂停',409)
    ids = d.get('strategies', [])
    if not isinstance(ids, list) or len(ids) > 5 or not all(isinstance(x, str) and re.fullmatch('[a-f0-9]{64}', x) for x in ids): raise ValueError('策略清单错误')
    outcome = d.get('outcome')
    if outcome not in ('checks_passed', 'failed', 'incomplete'): raise ValueError('反馈结果无效')
    import commons
    f = engine(); library=commons.team_library(); original_run=run; run = str(g.me['id']) + ':' + run
    library_known={a['id'] for a in library.assets()};library_ids=[a for a in ids if a in library_known]
    with f.db() as c:
        c.execute('BEGIN IMMEDIATE')
        for aid in ids:
            if not c.execute('SELECT 1 FROM forge_assets WHERE scope=? AND id=?', (f.scope, aid)).fetchone():
                if aid in library_known:continue
                raise ValueError('策略不存在')
            c.execute("INSERT OR IGNORE INTO forge_reuse VALUES(?,?,?,'pending')", (f.scope, run, aid))
    f.finish_reuse(run, outcome)
    for a in f.assets():
        if a['id'] in ids and a['state']=='quarantined':commons.withdraw_source(a['id'])
    if library_ids:
        from shared.forge_engine import digest
        library_run=digest([store.project_id(),g.me['id'],original_run])[:32]
        library.register_reuse(library_ids,library_run);library.finish_reuse(library_run,outcome)
    return ok(evidence_kind='client_reported', attribution='task_outcome_not_causation')
