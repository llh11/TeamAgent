"""论文项目生命周期：列表、创建、模板初始化、全文手稿、详情与编辑。"""
import json
import time

from flask import g, request

import humans
import store
from auth import fail, member_required, ok
from .common import (
    DEFAULT_POLICY, KINDS, MODES, OPEN_SEC, REF_KINDS, SEC_STATUS, SUG_KINDS, bp,
    _active, _can_edit, _can_manage, _get_paper_or_fail, _insert_section, _int,
    _is_admin, _json, _load, _members, _names, _paper, _paper_view,
    _pending_proposal, _section_view, _stats, cite_keys, default_mode, is_core,
    policy, suggest_owner,
)
from .sections import _can_review

@bp.get('/api/papers')
@member_required()
def papers_list():
    names = _names()
    out = []
    for p in store.rows("SELECT * FROM papers WHERE status!='deleted' ORDER BY status='archived', updated DESC"):
        secs = store.rows('SELECT status, words, target_words, mode, owner FROM paper_sections WHERE paper_id=?', (p['id'],))
        v = _paper_view(p, names)
        v.pop('proposal')
        v.pop('review')
        v['stats'] = _stats(secs)
        v['mine'] = sum(1 for s in secs if s['owner'] == g.me['id'] and s['status'] in OPEN_SEC)
        out.append(v)
    me = g.me['id']
    solo_admin = _is_admin() and len(_members()) == 1
    review = store.row("SELECT COUNT(*) n FROM paper_sections s JOIN papers p ON p.id=s.paper_id WHERE p.status='active' "
                       "AND s.status='review' AND (s.reviewer=? OR (? AND (? OR s.owner!=?)))", (me, int(_is_admin()), int(solo_admin), me))['n']
    return ok(papers=out, kinds=KINDS, modes=MODES, statuses=SEC_STATUS, me=me, admin=_is_admin(), active=_active(),
              ai_ready=bool(store.conf().get('relay_url')), counts={'mine': sum(p['mine'] for p in out), 'review': review})


@bp.post('/api/papers')
@member_required()
def paper_create():
    if not _active():
        return fail('当前项目已暂停或结束，不能新建论文', 409)
    d = request.get_json(silent=True) or {}
    if not str(d.get('title') or '').strip():
        return fail('请填写论文题目')
    return ok(paper_id=create_paper(d, g.me['id']))


def create_paper(d, actor):
    """新建论文(当前项目内)。template=True 时套用该类型的章节模板, 默认 AI 起草 · 人核改, 按技能分配负责人。"""
    title = str(d.get('title') or '').strip()[:200] or '未命名论文'
    kind = d.get('kind') if d.get('kind') in KINDS else 'paper'
    pol = {k: bool((d.get('ai_policy') or {}).get(k, v)) for k, v in DEFAULT_POLICY.items()}
    dl = d.get('deadline_ts')
    dl = float(dl) if isinstance(dl, (int, float)) and dl > time.time() else None
    now = time.time()
    pid = store.run('INSERT INTO papers(title,kind,venue,authors,goal,lang,cite_style,deadline_ts,ai_policy,created_by,created,updated) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (title, kind, str(d.get('venue') or '')[:200], str(d.get('authors') or '')[:500], str(d.get('goal') or '')[:6000],
                     'en' if d.get('lang') == 'en' else 'zh', 'author-year' if d.get('cite_style') == 'author-year' else 'numeric',
                     dl, json.dumps(pol), actor, now, now))
    if d.get('template'):
        template=_template(kind,d.get('lang'))
        if d['template']=='draft' and kind=='paper':
            template=([('Abstract',0),('Introduction',0),('Method',1),('Findings and limitations',1)]
                      if d.get('lang')=='en' else [('摘要',0),('引言',0),('研究方法',1),('结果与讨论',1)])
        for i, (t, core) in enumerate(template):
            a, r, reason = suggest_owner(t)
            _insert_section(pid, t, '', default_mode(pol), core, a, r, reason, (i + 1) * 10)
    humans.audit('paper.create', f'paper:{pid}', {'title': title, 'kind': kind, 'ai_policy': pol}, actor)
    store.event(actor, 'paper', f'新建论文「{title}」')
    return pid


def _template(kind, lang):
    en = lang == 'en'
    base = {
        'paper': [('Abstract', 0), ('Introduction', 0), ('Related Work', 0), ('Method', 1), ('Experiments', 1), ('Results and Discussion', 1), ('Conclusion', 1)]
        if en else [('摘要', 0), ('引言', 0), ('相关工作', 0), ('研究方法', 1), ('实验设计', 1), ('结果与讨论', 1), ('结论', 1)],
        'proposal': [('立项依据与研究意义', 0), ('国内外研究现状', 0), ('研究目标与研究内容', 1), ('研究方法与技术路线', 1),
                     ('可行性分析', 1), ('创新点', 1), ('研究计划与预期成果', 0)],
        'review': [('摘要', 0), ('引言', 0), ('文献检索与筛选方法', 1), ('研究进展', 0), ('问题与挑战', 1), ('展望', 1)],
        'report': [('摘要', 0), ('背景', 0), ('研究内容', 1), ('研究方法', 1), ('结果', 1), ('结论与建议', 1)],
        'thesis': [('摘要', 0), ('绪论', 0), ('相关理论与技术', 0), ('研究方法', 1), ('实验与分析', 1), ('总结与展望', 1)],
    }
    return base.get(kind, base['paper'])



@bp.get('/api/papers/<int:pid>/manuscript')
@member_required()
def manuscript(pid):
    p, err = _get_paper_or_fail(pid)
    if err:
        return err
    return ok(title=p['title'], sections=store.rows(
        'SELECT id,title,content,status FROM paper_sections WHERE paper_id=? ORDER BY ord,id', (pid,)))


@bp.get('/api/papers/<int:pid>')
@member_required()
def paper_detail(pid):
    p, err = _get_paper_or_fail(pid)
    if err:
        return err
    names = _names()
    now = time.time()
    secs = store.rows('SELECT * FROM paper_sections WHERE paper_id=? ORDER BY ord, id', (pid,))
    refs = store.rows('SELECT * FROM paper_refs WHERE paper_id=? ORDER BY key', (pid,))
    used = set()
    for s in secs:
        used.update(cite_keys(s['content']))
    keys = {r['key'] for r in refs}
    for r in refs:
        r['used'] = r['key'] in used
    sugs = {r['section_id']: r['n'] for r in store.rows(
        "SELECT section_id, COUNT(*) n FROM paper_suggestions WHERE state IN ('ready','running') AND section_id IN "
        "(SELECT id FROM paper_sections WHERE paper_id=?) GROUP BY section_id", (pid,))}
    comments = {r['section_id']: r['n'] for r in store.rows(
        'SELECT section_id, COUNT(*) n FROM paper_comments WHERE resolved=0 AND section_id IN '
        '(SELECT id FROM paper_sections WHERE paper_id=?) GROUP BY section_id', (pid,))}
    me = g.me['id']
    import paper_work
    feeding = {}
    for l in paper_work.link_states(pid):
        for x in l['sections']:
            feeding.setdefault(x, []).append(l['done'])
    unverified = {r['key'] for r in refs if not r['verified']}
    views = []
    for s in secs:
        v = _section_view(s, names, now)
        v['work_total'], v['work_done'] = len(feeding.get(s['id'], [])), sum(feeding.get(s['id'], []))
        v['unverified_refs'] = [k for k in v['cites'] if k in unverified]
        v['missing_refs'] = [k for k in v['cites'] if k not in keys]
        v['suggestions'] = sugs.get(s['id'], 0)
        v['comments'] = comments.get(s['id'], 0)
        v['can_edit'] = _can_edit(p, s)
        v['can_review'] = s['status'] == 'review' and _can_review(s)
        views.append(v)
    ms = _members()
    load = _load(ms)
    return ok(paper=_paper_view(p, names), sections=views, refs=refs, stats=_stats(secs), me=me, admin=_is_admin(),
              can_manage=_can_manage(p), active=_active(), ai_ready=bool(store.conf().get('relay_url')), modes=MODES,
              statuses=SEC_STATUS, kinds=KINDS,
              members=[{'id': m['id'], 'name': m['name'], 'role': m['role'], 'skills': m['skills'],
                        'load': load.get(m['id'])} for m in ms])


@bp.post('/api/papers/<int:pid>')
@member_required()
def paper_edit(pid):
    p, err = _get_paper_or_fail(pid)
    if err:
        return err
    if not _can_manage(p):
        return fail('只有论文发起人或管理员可以修改论文设置', 403)
    d = request.get_json(silent=True) or {}
    ch = {}
    for k, n in (('title', 200), ('venue', 200), ('authors', 500), ('goal', 6000)):
        if k in d:
            ch[k] = str(d[k] or '').strip()[:n]
    if 'title' in ch and not ch['title']:
        return fail('题目不能为空')
    if d.get('kind') in KINDS:
        ch['kind'] = d['kind']
    if d.get('lang') in ('zh', 'en'):
        ch['lang'] = d['lang']
    if d.get('cite_style') in ('numeric', 'author-year'):
        ch['cite_style'] = d['cite_style']
    if 'deadline_ts' in d:
        ch['deadline_ts'] = float(d['deadline_ts']) if isinstance(d['deadline_ts'], (int, float)) else None
    if isinstance(d.get('ai_policy'), dict):
        pol = policy(p)
        pol.update({k: bool(v) for k, v in d['ai_policy'].items() if k in DEFAULT_POLICY})
        ch['ai_policy'] = json.dumps(pol)
    if d.get('status') in ('active', 'archived'):
        ch['status'] = d['status']
    if p['status'] == 'archived':
        # Archived papers are read-only except for explicitly restoring status -> 'active'.
        if ch.get('status') != 'active' or any(k != 'status' for k in ch):
            return fail('论文已归档，当前为只读状态', 409, next_step='请先将论文状态恢复为活跃（status=active），再修改设置或内容')
    if not ch:
        return ok()
    ch['updated'] = time.time()
    store.run(f"UPDATE papers SET {','.join(k + '=?' for k in ch)} WHERE id=?", list(ch.values()) + [pid])
    if p['status'] == 'archived' and ch.get('status') == 'active':
        from tasks import resume_paper_deliveries
        resume_paper_deliveries(pid)
    humans.audit('paper.edit', f'paper:{pid}', {k: v for k, v in ch.items() if k not in ('updated', 'goal')})
    return ok()



@bp.get('/api/papers/mine')
@member_required()
def papers_mine():
    """当前成员负责、尚未定稿的章节, 供 teamctl paper 与本地 Agent 使用。"""
    names = _names()
    rows = store.rows("SELECT s.*, p.title paper_title FROM paper_sections s JOIN papers p ON p.id=s.paper_id "
                      "WHERE p.status='active' AND s.owner=? AND s.status IN ('todo','writing','rework') ORDER BY s.due_ts IS NULL, s.due_ts, s.id",
                      (g.me['id'],))
    out = []
    for s in rows:
        v = _section_view(s, names)
        v['paper_title'] = s['paper_title']
        out.append(v)
    return ok(sections=out)
