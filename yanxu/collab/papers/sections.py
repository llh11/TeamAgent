"""论文章节管理：CRUD、编辑锁、版本保存、草稿落盘、提交门槛、审核与批注。"""
import json
import time

from flask import g, request

import humans
import jobs
import store
from auth import fail, member_required, ok
from .common import (
    LOCK_SEC, MAX_CONTENT, MODES, OPEN_SEC, PLACEHOLDER, SEC_STATUS, SUG_KINDS, bp,
    _active, _can_edit, _can_manage, _check_mode, _get_paper_or_fail,
    _insert_section, _int, _is_admin, _json, _lock_live, _members, _names,
    _paper, _paper_view, _section, _section_view, _writable_paper_or_fail,
    cite_keys, default_mode, is_core, policy, suggest_owner, words,
)

@bp.post('/api/papers/<int:pid>/sections')
@member_required()
def section_create(pid):
    p, err = _get_paper_or_fail(pid)
    if err:
        return err
    if not _can_manage(p):
        return fail('只有论文发起人或管理员可以调整章节与分工', 403)
    if err := _writable_paper_or_fail(p):
        return err
    d = request.get_json(silent=True) or {}
    title = str(d.get('title') or '').strip()[:200]
    if not title:
        return fail('请填写章节标题')
    if store.row('SELECT 1 x FROM paper_sections WHERE paper_id=? AND title=?', (pid, title)):
        return fail('已有同名章节，请换一个标题，避免两人写重复内容', 409)
    brief = str(d.get('brief') or '')[:4000]
    core = bool(d['core']) if 'core' in d else is_core(title, brief)
    mode = d.get('mode') or default_mode(policy(p))
    msg = _check_mode(p, mode, core, d.get('confirm_core'))
    if msg:
        return fail(msg)
    ids = {m['id'] for m in _members()}
    auto_a, auto_r, reason = suggest_owner(title, brief)
    owner = _int(d.get('owner')) if _int(d.get('owner')) in ids else auto_a
    reviewer = _int(d.get('reviewer')) if _int(d.get('reviewer')) in ids else auto_r
    if reviewer == owner:
        reviewer = auto_r if auto_r != owner else next((i for i in ids if i != owner), None)
    if owner != auto_a:
        reason = '手动指定'
    last = store.row('SELECT MAX(ord) o FROM paper_sections WHERE paper_id=?', (pid,))
    due = d.get('due_ts') if isinstance(d.get('due_ts'), (int, float)) else None
    sid = _insert_section(pid, title, brief, mode, core, owner, reviewer, reason, ((last and last['o']) or 0) + 10,
                          target=d.get('target_words'), due=due)
    if mode == 'ai' and d.get('dispatch', True):
        __import__('paper_work').ensure_writing_task(p, _section(sid), g.me['id'])
    humans.audit('paper.section', f'section:{sid}', {'paper': pid, 'title': title, 'mode': mode, 'owner': owner,
                                                     'reviewer': reviewer, 'core': core, 'confirm_core': bool(d.get('confirm_core'))})
    names = _names()
    store.event(g.me['id'], 'paper', f"论文章节「{title}」由 {names.get(owner, '未分配')} 负责（{MODES[mode]}）")
    return ok(section_id=sid)


@bp.get('/api/papers/sections/<int:sid>')
@member_required()
def section_detail(sid):
    s = _section(sid)
    if not s:
        return fail('章节不存在', 404)
    p = _paper(s['paper_id'])
    names = _names()
    v = _section_view(s, names, full=True)
    v['can_edit'] = _can_edit(p, s)
    v['can_review'] = s['status'] == 'review' and _can_review(s)
    keys = {r['key'] for r in store.rows('SELECT key FROM paper_refs WHERE paper_id=?', (p['id'],))}
    v['missing_refs'] = [k for k in v['cites'] if k not in keys]
    sugs = []
    for r in store.rows('SELECT * FROM paper_suggestions WHERE section_id=? ORDER BY id DESC LIMIT 30', (sid,)):
        r['detail'] = _json(r['detail'], {})
        r['kind_label'] = SUG_KINDS.get(r['kind'], r['kind'])
        r['requested_by_name'] = names.get(r['requested_by'], '')
        r['decided_by_name'] = names.get(r['decided_by'], '')
        r['stale'] = r['base_rev'] is not None and r['base_rev'] != s['rev']
        sugs.append(r)
    comments = store.rows('SELECT * FROM paper_comments WHERE section_id=? ORDER BY resolved, id DESC LIMIT 100', (sid,))
    for c in comments:
        c['member_name'] = names.get(c['member_id'], '已移除成员')
    revs = store.rows('SELECT id,rev,author,origin,suggestion_id,note,ts,words FROM paper_revisions WHERE section_id=? ORDER BY rev DESC LIMIT 50', (sid,))
    for r in revs:
        r['author_name'] = names.get(r['author'], '')
    deps = [{'id': x['id'], 'title': x['title'], 'status': x['status'], 'status_label': SEC_STATUS.get(x['status'])}
            for x in store.rows('SELECT id,title,status FROM paper_sections WHERE paper_id=?', (p['id'],)) if x['id'] in v['deps']]
    import paper_work
    work = [{k: l.get(k) for k in ('id', 'title', 'category', 'type_label', 'executor', 'status', 'status_label', 'progress', 'assignee_name', 'done', 'prefix', 'cloud_state', 'note')}
            for l in paper_work.link_states(p['id']) if sid in l['sections']]
    v['stale_results'] = paper_work.stale_results(s['content'])
    v['unverified_refs'] = [r['key'] for r in store.rows('SELECT key FROM paper_refs WHERE paper_id=? AND verified=0', (p['id'],)) if r['key'] in v['cites']]
    return ok(section=v, paper=_paper_view(p, names), suggestions=sugs, comments=comments, revisions=revs, deps=deps,
              work=work, outputs=paper_work.outputs(p['id']),
              refs=[{k: x[k] for k in ('key', 'title', 'authors', 'year', 'venue', 'doi', 'verified')} for x in store.rows('SELECT * FROM paper_refs WHERE paper_id=? ORDER BY key', (p['id'],))],
              me=g.me['id'], can_manage=_can_manage(p), ai_ready=bool(store.conf().get('relay_url')),
              audit=humans.audit_entries(f'section:{sid}', 60))


@bp.post('/api/papers/sections/<int:sid>')
@member_required()
def section_edit(sid):
    """章节设置。负责人可以调整写作方式和写作要点; 负责人、审核人、顺序和依赖由论文发起人或管理员调整。"""
    s = _section(sid)
    if not s:
        return fail('章节不存在', 404)
    p = _paper(s['paper_id'])
    if err := _writable_paper_or_fail(p):
        return err
    manage, owner = _can_manage(p), s['owner'] == g.me['id']
    if not (manage or owner):
        return fail('只有章节负责人、论文发起人或管理员可以修改章节设置', 403)
    d = request.get_json(silent=True) or {}
    ch = {}
    if 'title' in d:
        t = str(d['title'] or '').strip()[:200]
        if not t:
            return fail('标题不能为空')
        if t != s['title'] and store.row('SELECT 1 x FROM paper_sections WHERE paper_id=? AND title=? AND id!=?', (p['id'], t, sid)):
            return fail('已有同名章节', 409)
        ch['title'] = t
    if 'brief' in d:
        ch['brief'] = str(d['brief'] or '')[:4000]
    if 'core' in d and manage:
        ch['core'] = int(bool(d['core']))
    if 'target_words' in d:
        ch['target_words'] = max(0, min(50000, _int(d['target_words'], 0) or 0))
    if 'materials' in d and isinstance(d['materials'], list):
        mats = [i for i in dict.fromkeys(_int(x) for x in d['materials']) if i and humans.get_asset(i)][:12]
        ch['materials'] = json.dumps(mats)
    if 'mode' in d and d['mode'] != s['mode']:
        msg = _check_mode(p, d['mode'], ch.get('core', s['core']), d.get('confirm_core'))
        if msg:
            return fail(msg)
        ch['mode'] = d['mode']
    if manage:
        ids = {m['id'] for m in _members()}
        for k in ('owner', 'reviewer'):
            if k in d:
                v = _int(d[k])
                if v not in ids:
                    return fail('成员不存在')
                ch[k] = v
        if ch.get('owner', s['owner']) == ch.get('reviewer', s['reviewer']) and len(ids) > 1:
            return fail('审核人不能与负责人相同')
        if 'ord' in d and isinstance(d['ord'], (int, float)):
            ch['ord'] = float(d['ord'])
        if 'deps' in d and isinstance(d['deps'], list):
            valid = {x['id'] for x in store.rows('SELECT id FROM paper_sections WHERE paper_id=?', (p['id'],))}
            ch['deps'] = json.dumps([i for i in dict.fromkeys(_int(x) for x in d['deps']) if i in valid and i != sid])
        if 'due_ts' in d:
            ch['due_ts'] = float(d['due_ts']) if isinstance(d['due_ts'], (int, float)) else None
    elif any(k in d for k in ('owner', 'reviewer', 'deps', 'ord')):
        return fail('负责人、审核人、顺序和依赖由论文发起人或管理员调整', 403)
    if 'owner' in ch and ch['owner'] != s['owner']:
        if _lock_live(s) and s['lock_by'] != g.me['id']:
            return fail('该章节正在被编辑，等对方保存或锁过期后再改派', 423)
        ch['reason'] = '手动改派'
        ch['lock_by'], ch['lock_until'] = None, 0
    if not ch:
        return ok()
    now = time.time()
    ch['updated'] = now
    migrated_tasks = []
    owner_changed = 'owner' in ch and ch['owner'] != s['owner']
    with store.tx() as db:
        cur_s = db.execute('SELECT * FROM paper_sections WHERE id=?', (sid,)).fetchone()
        if not cur_s:
            return fail('章节不存在', 404)
        if owner_changed and _lock_live(cur_s, now) and cur_s['lock_by'] != g.me['id']:
            return fail('该章节正在被编辑，等对方保存或锁过期后再改派', 423)
        db.execute(f"UPDATE paper_sections SET {','.join(k + '=?' for k in ch)} WHERE id=?", list(ch.values()) + [sid])
        if owner_changed:
            import tasks as T
            names = {r['id']: r['name'] for r in db.execute('SELECT id,name FROM members')}
            links = db.execute(
                "SELECT l.ref_id,l.sections FROM paper_links l WHERE l.paper_id=? AND l.kind='agent' AND l.category='writing'",
                (p['id'],),
            ).fetchall()
            for lk in links:
                if sid not in _json(lk['sections'], []):
                    continue
                trow = db.execute('SELECT * FROM tasks WHERE id=?', (lk['ref_id'],)).fetchone()
                if trow and T.transfer_task_in_tx(
                    db, trow, ch['owner'], reason=f"章节「{cur_s['title']}」改派", now=now, actor_id=g.me['id'], names=names
                ):
                    migrated_tasks.append(trow['id'])
    if ch.get('mode') == 'ai' and not s['words'] and _active():
        __import__('paper_work').ensure_writing_task(p, _section(sid), g.me['id'])
    audit_payload = {k: v for k, v in ch.items() if k not in ('updated', 'brief', 'lock_by', 'lock_until')}
    if d.get('confirm_core') and 'mode' in ch:
        audit_payload['confirm_core'] = True
    if migrated_tasks:
        audit_payload['migrated_tasks'] = migrated_tasks
    humans.audit('paper.section.edit', f'section:{sid}', audit_payload)
    return ok(migrated_tasks=migrated_tasks)


@bp.post('/api/papers/sections/<int:sid>/delete')
@member_required()
def section_delete(sid):
    s = _section(sid)
    if not s:
        return fail('章节不存在', 404)
    p = _paper(s['paper_id'])
    if err := _writable_paper_or_fail(p):
        return err
    if not _can_manage(p):
        return fail('只有论文发起人或管理员可以删除章节', 403)
    if _lock_live(s) and s['lock_by'] != g.me['id']:
        return fail('该章节正在被编辑', 423)
    if s['words'] and not (request.get_json(silent=True) or {}).get('confirm'):
        return fail('该章节已有正文，确认删除请勾选确认；修订历史会保留在审计记录中', 409)
    store.run('DELETE FROM paper_sections WHERE id=?', (sid,))
    humans.audit('paper.section.delete', f'section:{sid}', {'paper': p['id'], 'title': s['title'], 'words': s['words'], 'rev': s['rev']})
    return ok()


# ---------- 编辑租约与保存 ----------

@bp.post('/api/papers/sections/<int:sid>/lock')
@member_required()
def section_lock(sid):
    """获取 / 续约 / 释放编辑租约。同一章节同一时间只有一人编辑; 管理员可以强制解除失联的锁。"""
    d = request.get_json(silent=True) or {}
    names = _names()
    with store.tx() as db:
        s = db.execute('SELECT * FROM paper_sections WHERE id=?', (sid,)).fetchone()
        if not s:
            return fail('章节不存在', 404)
        p = db.execute('SELECT * FROM papers WHERE id=?', (s['paper_id'],)).fetchone()
        if not d.get('release'):
            if err := _writable_paper_or_fail(p):
                return err
        now, me = time.time(), g.me['id']
        if d.get('release'):
            if s['lock_by'] == me:
                db.execute('UPDATE paper_sections SET lock_by=NULL, lock_until=0 WHERE id=?', (sid,))
            return ok(lock=None)
        if d.get('force'):
            if not _can_manage(p):
                return fail('只有论文发起人或管理员可以解除他人的编辑锁', 403)
            db.execute('UPDATE paper_sections SET lock_by=NULL, lock_until=0 WHERE id=?', (sid,))
            broken = s['lock_by']
        else:
            broken = None
            if not _can_edit(p, s):
                return fail('只有章节负责人可以编辑正文；其他成员请提修改建议或批注', 403)
            if s['status'] in ('review', 'done'):
                return fail('章节' + SEC_STATUS[s['status']] + '，不能编辑。' + ('请先重新打开' if s['status'] == 'done' else '等待审核结束'), 409)
            if _lock_live(s, now) and s['lock_by'] != me:
                return fail(f"{names.get(s['lock_by'], '其他成员')} 正在编辑这一章", 423, holder=names.get(s['lock_by'], ''))
            db.execute('UPDATE paper_sections SET lock_by=?, lock_until=? WHERE id=?', (me, now + LOCK_SEC, sid))
    if broken:
        humans.audit('paper.unlock', f'section:{sid}', {'holder': broken})
        return ok(lock=None)
    return ok(lock={'by': me, 'until': now + LOCK_SEC, 'mine': True}, rev=s['rev'], ttl=LOCK_SEC)


def _write(db, s, content, origin, note='', suggestion=None, actor=None, lock=True):
    """在调用方的事务里写入新版本。返回新版本号。actor 缺省为当前请求成员; lock=False 时不占编辑锁(Agent 推送)。"""
    me = actor if actor is not None else g.me['id']
    now = time.time()
    rev = (s['rev'] or 0) + 1
    w = words(content)
    status = 'writing' if s['status'] in ('todo', 'rework') else s['status']
    if origin in ('ai', 'agent'):
        db.execute(
            'UPDATE paper_sections SET content=?, rev=?, words=?, status=?, updated=?, updated_by=?, lock_by=?, lock_until=?, '
            'approved_rev=NULL, ai_confirmed_rev=NULL, ai_confirmed_by=NULL, ai_confirmed_at=NULL WHERE id=?',
            (content, rev, w, status, now, me, me if lock else s['lock_by'], now + LOCK_SEC if lock else s['lock_until'], s['id']),
        )
    else:
        db.execute(
            'UPDATE paper_sections SET content=?, rev=?, words=?, status=?, updated=?, updated_by=?, lock_by=?, lock_until=?, '
            'approved_rev=NULL WHERE id=?',
            (content, rev, w, status, now, me, me if lock else s['lock_by'], now + LOCK_SEC if lock else s['lock_until'], s['id']),
        )
    db.execute('INSERT INTO paper_revisions(section_id,rev,content,author,origin,suggestion_id,note,ts,words) VALUES(?,?,?,?,?,?,?,?,?)',
               (s['id'], rev, content, me, origin, suggestion, note[:300], now, w))
    db.execute('UPDATE papers SET updated=? WHERE id=?', (now, s['paper_id']))
    return rev


def _guard_write(db, sid, base_rev, force=False):
    """写正文前的统一检查: 权限、状态、他人编辑锁和版本号。返回 (section, paper, error_response)。"""
    s = db.execute('SELECT * FROM paper_sections WHERE id=?', (sid,)).fetchone()
    if not s:
        return None, None, fail('章节不存在', 404)
    p = db.execute('SELECT * FROM papers WHERE id=?', (s['paper_id'],)).fetchone()
    if err := _writable_paper_or_fail(p):
        return s, p, err
    if not _can_edit(p, s):
        return s, p, fail('只有章节负责人可以修改正文；其他成员请提修改建议', 403)
    if s['status'] in ('review', 'done'):
        return s, p, fail('章节' + SEC_STATUS[s['status']] + '，不能修改正文', 409)
    if _lock_live(s) and s['lock_by'] != g.me['id']:
        names = _names()
        return s, p, fail(f"{names.get(s['lock_by'], '其他成员')} 正在编辑这一章，请稍后再试", 423)
    if not force and _int(base_rev) != (s['rev'] or 0):
        names = _names()
        return s, p, fail(f"正文已被 {names.get(s['updated_by'], '其他成员')} 更新到第 {s['rev']} 版，请先查看最新内容再合并", 409,
                          conflict={'rev': s['rev'], 'content': s['content'], 'updated_by': names.get(s['updated_by'], '')})
    return s, p, None


@bp.post('/api/papers/sections/<int:sid>/save')
@member_required()
def section_save(sid):
    if not _active():
        return fail('当前项目已暂停或结束', 409)
    d = request.get_json(silent=True) or {}
    content = str(d.get('content') or '')
    if len(content) > MAX_CONTENT:
        return fail('单个章节不能超过 20 万字符，请拆分章节')
    with store.tx() as db:
        s, p, err = _guard_write(db, sid, d.get('base_rev'))
        if err:
            return err
        if content == (s['content'] or ''):
            return ok(rev=s['rev'], unchanged=True)
        origin = 'restore' if d.get('restore') else 'human'
        rev = _write(db, s, content, origin, str(d.get('note') or ''))
    if rev == 1 or rev % 10 == 0 or d.get('note') or d.get('restore'):
        humans.audit('paper.save', f'section:{sid}', {'rev': rev, 'words': words(content), 'origin': origin})
    return ok(rev=rev, words=words(content))


def untouched_by_people(sid):
    """章节正文还没有人工版本(为空或只有 AI/Agent 写入的版本)。"""
    return not store.row("SELECT 1 x FROM paper_revisions WHERE section_id=? AND origin NOT IN ('ai','agent') LIMIT 1", (sid,))


def land_draft(sid, content, actor, origin='agent', note='', task_id=None, prechecked=False):
    from .ai_assist import _context, _new_suggestion_for, check_text, run_ai
    """AI/Agent 起草的正文落地。章节还没有人工版本且没人正在编辑: 直接成为新版本(AI 起草 · 人核改);
    否则作为建议交给负责人, 不覆盖人工修改。返回 ('content'|'suggestion'|'skipped', id)。"""
    content = (content or '').strip()[:MAX_CONTENT]
    if not content:
        return 'skipped', None
    delivery_key = f'agent-task:{task_id}' if prechecked and task_id is not None else ''
    with store.tx() as db:
        if delivery_key:
            revision = db.execute("SELECT rev FROM paper_revisions WHERE section_id=? AND origin='agent' AND note=? "
                                  "AND content=? ORDER BY rev DESC LIMIT 1", (sid, note, content)).fetchone()
            if revision:
                return 'content', revision['rev']
            suggestion = db.execute("SELECT id FROM paper_suggestions WHERE section_id=? AND instruction=? AND content=? LIMIT 1",
                                    (sid, delivery_key, content)).fetchone()
            if suggestion:
                return 'suggestion', suggestion['id']
        s = db.execute('SELECT * FROM paper_sections WHERE id=?', (sid,)).fetchone()
        if not s or s['mode'] != 'ai' or s['status'] in ('review', 'done'):
            return 'skipped', None
        paper = db.execute('SELECT * FROM papers WHERE id=?', (s['paper_id'],)).fetchone()
        if not paper or paper['status'] != 'active' or not policy(paper)['draft']:
            return 'skipped', None
        last_rev = db.execute('SELECT origin FROM paper_revisions WHERE section_id=? ORDER BY rev DESC LIMIT 1', (sid,)).fetchone()
        same_track = (not (s['content'] or '').strip()) or (last_rev and last_rev['origin'] == origin)
        direct = untouched_by_people(sid) and same_track and not (_lock_live(s) and (origin == 'agent' or s['lock_by'] != actor))
        if direct:
            rev = _write(db, s, content, origin, note or ('Agent 起草' if origin == 'agent' else 'AI 起草'), None, actor, lock=False)
    if direct:
        # 初稿直接进入正文: 核对提醒记录在审计与事件中，不再自动插入阻塞提交的未处理批注
        p = _paper(s['paper_id'])
        keys = {r['key'] for r in store.rows('SELECT key FROM paper_refs WHERE paper_id=?', (s['paper_id'],))}
        warns = check_text(content, '', _context(s, p), keys)
        humans.audit('paper.draft', f'section:{sid}', {'rev': rev, 'origin': origin, 'task': task_id, 'words': words(content), 'warnings': len(warns)}, actor)
        if origin == 'agent' and not prechecked and policy(p)['review'] and store.conf().get('relay_url'):
            jobs.start('paper_ai', run_ai, _new_suggestion_for(sid, 'review', rev, actor, 'Agent 初稿的同行评审式审读'))
        if PLACEHOLDER.findall(content or ''):
            import paper_work
            try:
                paper_work.dispatch_placeholders(p, _section(sid), actor)
            except Exception:
                pass
        store.event(actor, 'paper', f"{'Agent' if origin == 'agent' else '云端 AI'} 完成「{s['title']}」初稿（第 {rev} 版），等待负责人核改")
        return 'content', rev
    keys = {r['key'] for r in store.rows('SELECT key FROM paper_refs WHERE paper_id=?', (s['paper_id'],))}
    p = _paper(s['paper_id'])
    detail = {'notes': [note] if note else [], 'words': words(content),
              'warnings': check_text(content, '', _context(s, p), keys)}
    gid = store.run('INSERT INTO paper_suggestions(section_id,kind,state,content,detail,base_rev,origin,instruction,requested_by,created) '
                    "VALUES(?,'agent','ready',?,?,?,?,?,?,?)", (sid, content, json.dumps(detail, ensure_ascii=False), s['rev'],
                                                               origin, delivery_key, actor, time.time()))
    humans.audit('paper.suggest', f'section:{sid}', {'suggestion': gid, 'agent': True, 'task': task_id, 'words': detail['words']}, actor)
    store.event(actor, 'paper', f"Agent 为「{s['title']}」提交新稿，正文已有人工修改，作为建议等待负责人处理")
    return 'suggestion', gid


@bp.get('/api/papers/sections/<int:sid>/revisions/<int:rev>')
@member_required()
def section_revision(sid, rev):
    r = store.row('SELECT * FROM paper_revisions WHERE section_id=? AND rev=?', (sid, rev))
    if not r:
        return fail('版本不存在', 404)
    r['author_name'] = _names().get(r['author'], '')
    return ok(revision=r)


# ---------- 提交与审核 ----------

def _can_review(s):
    me = g.me['id']
    if me == s['owner']:
        return _is_admin() and len(_members()) == 1
    return me == s['reviewer'] or _is_admin()


def gate(s, p, confirm_ai=True):
    """轻量级 AI-Native 提交检查: 仅对篇幅、占位符、缺失文献与运行中作业做硬拦截;
    质量启发式检查(论据/查重/引用核验/溯源/待核实文献/未处理批注)作为非阻塞参考提示返回 warnings。"""
    problems, warnings = [], []
    content = s['content'] or ''
    if words(content) < 30:
        problems.append('正文过短（少于 30 字），请完成后再提交')
    ph = PLACEHOLDER.findall(content)
    if ph:
        problems.append(f"还有 {len(ph)} 处待补占位（如 {ph[0][:30]}），请补全数据或删除")
    keys = {r['key'] for r in store.rows('SELECT key FROM paper_refs WHERE paper_id=?', (p['id'],))}
    missing = [k for k in cite_keys(content) if k not in keys]
    if missing:
        problems.append('引用了文献库中不存在的条目：' + '、'.join(missing[:6]) + '。请补充文献信息或删除引用')
    ai = store.row("SELECT COUNT(*) n FROM paper_revisions WHERE section_id=? AND origin IN ('ai','agent')", (s['id'],))['n']
    if ai and not confirm_ai:
        problems.append('本章包含 AI 生成或改写记录，提交前须确认已逐句核改')
    open_c = store.row('SELECT COUNT(*) n FROM paper_comments WHERE section_id=? AND resolved=0', (s['id'],))['n']
    if open_c:
        warnings.append(f'还有 {open_c} 条批注未标记处理')
    running = store.row("SELECT COUNT(*) n FROM paper_suggestions WHERE section_id=? AND state='running'", (s['id'],))['n']
    if running:
        problems.append('AI 作业仍在进行，完成后再提交')
    import paper_work
    unverified = [r['key'] for r in store.rows('SELECT key FROM paper_refs WHERE paper_id=? AND verified=0', (p['id'],)) if r['key'] in cite_keys(content)]
    if unverified:
        warnings.append('引用了尚未核实的文献：' + '、'.join(unverified[:6]) + '（建议在文献库中一键核实）')
    blockers = paper_work.section_blockers(p['id'], s['id'])
    if blockers:
        warnings.append('支撑本章的部分工作尚未完成：' + '、'.join(blockers[:5]))
    import paper_quality
    warnings += paper_quality.gate_problems(s, p)
    stale = paper_work.stale_results(content)
    if stale:
        warnings.append('正文插入的结果已更新或删除：' + '、'.join(x['path'].rsplit('/', 1)[-1] for x in stale[:5]) + '（建议重新插入最新结果）')
    return {'passed': not problems, 'problems': problems, 'warnings': warnings, 'ai_revisions': ai}


@bp.post('/api/papers/sections/<int:sid>/submit')
@member_required()
def section_submit(sid):
    from .ai_assist import _new_suggestion, run_ai
    d = request.get_json(silent=True) or {}
    s = _section(sid)
    if not s:
        return fail('章节不存在', 404)
    p = _paper(s['paper_id'])
    if err := _writable_paper_or_fail(p):
        return err
    if not _can_edit(p, s):
        return fail('只有章节负责人、论文发起人或管理员可以提交审核', 403)
    if s['status'] not in OPEN_SEC:
        return fail('当前状态不能提交：' + SEC_STATUS.get(s['status'], s['status']), 409)
    if _lock_live(s) and s['lock_by'] != g.me['id']:
        return fail('该章节正在被他人编辑', 423)
    req_rev = d.get('rev', d.get('base_rev'))
    if req_rev is not None and _int(req_rev) != (s['rev'] or 0):
        return fail(
            f"章节已更新到第 {s['rev']} 版（你正在提交第 {req_rev} 版），请刷新后重新核对再提交",
            409,
            conflict={'expected_rev': _int(req_rev), 'current_rev': s['rev']},
            next_step='请刷新页面查看最新修订版正文后再提交审核',
        )
    confirm_ai = bool(d.get('confirm_ai', True))
    result = gate(s, p, confirm_ai)
    if not result['passed']:
        next_step = '请逐句核改 AI/Agent 内容并勾选已核改后再提交' if result['ai_revisions'] and not confirm_ai else '请按上方阻断项补齐正文或文献后再提交审核'
        return fail('提交未通过检查：' + '；'.join(result['problems']), 422, gate=result, next_step=next_step)
    now = time.time()
    want_direct = bool(d.get('direct_done'))
    direct_done = want_direct and _can_review(s)
    if want_direct and not direct_done:
        return fail(
            '只有指定审核人、论文发起人或管理员（且非自审作者本人）可以直接定稿，作者请正常提交审核',
            403,
            next_step='请取消直接定稿，使用普通「提交审核」交由审核人审阅',
        )
    new_status = 'done' if direct_done else 'review'
    confirmed_ai_rev = s['rev'] if (confirm_ai and result['ai_revisions']) else s.get('ai_confirmed_rev')
    confirmed_ai_by = g.me['id'] if (confirm_ai and result['ai_revisions']) else s.get('ai_confirmed_by')
    confirmed_ai_at = now if (confirm_ai and result['ai_revisions']) else s.get('ai_confirmed_at')
    with store.tx() as db:
        cur = db.execute('SELECT status, rev FROM paper_sections WHERE id=?', (sid,)).fetchone()
        if cur['status'] not in OPEN_SEC or cur['rev'] != s['rev']:
            return fail(
                '章节已变化，请刷新后再提交',
                409,
                conflict={'expected_rev': s['rev'], 'current_rev': cur['rev']},
                next_step='请刷新页面核对最新修订版后再提交审核',
            )
        if direct_done:
            db.execute(
                "UPDATE paper_sections SET status='done', review_rev=?, approved_rev=?, finished=?, "
                "ai_confirmed_rev=?, ai_confirmed_by=?, ai_confirmed_at=?, lock_by=NULL, lock_until=0, updated=? WHERE id=?",
                (s['rev'], s['rev'], now, confirmed_ai_rev, confirmed_ai_by, confirmed_ai_at, now, sid),
            )
        else:
            db.execute(
                "UPDATE paper_sections SET status='review', review_rev=?, approved_rev=NULL, "
                "ai_confirmed_rev=?, ai_confirmed_by=?, ai_confirmed_at=?, lock_by=NULL, lock_until=0, updated=? WHERE id=?",
                (s['rev'], confirmed_ai_rev, confirmed_ai_by, confirmed_ai_at, now, sid),
            )
    humans.audit('paper.submit', f'section:{sid}', {
        'rev': s['rev'], 'words': s['words'], 'confirm_ai': confirm_ai,
        'confirmed_by': g.me['id'] if (confirm_ai and result['ai_revisions']) else None,
        'confirmed_at': now if (confirm_ai and result['ai_revisions']) else None,
        'ai_revisions': result['ai_revisions'], 'direct_done': direct_done, 'status': new_status,
    })
    if not direct_done and policy(p)['review'] and store.conf().get('relay_url'):  # AI 预审意见供审核人参考, 结论以审核人为准
        sug = _new_suggestion(sid, 'review', s['rev'], 'ai', '提交审核时的 AI 预审')
        jobs.start('paper_ai', run_ai, sug)
    store.event(g.me['id'], 'paper', f"{'直接定稿' if direct_done else '提交审核'}论文章节「{s['title']}」（第 {s['rev']} 版）")
    return ok(gate=result, rev=s['rev'], status=new_status, stage='section_review')


@bp.post('/api/papers/sections/<int:sid>/review')
@member_required()
def section_review(sid):
    s = _section(sid)
    if not s:
        return fail('章节不存在', 404)
    p = _paper(s['paper_id'])
    if err := _writable_paper_or_fail(p):
        return err
    if s['status'] != 'review':
        return fail('该章节不在待审核状态', 409, next_step='请刷新页面查看章节最新状态')
    if not _can_review(s):
        return fail('只有指定审核人或管理员可以审核，且不能审核自己负责的章节', 403)
    d = request.get_json(silent=True) or {}
    decision = d.get('decision')
    comment = str(d.get('comment') or '').strip()[:2000]
    if decision not in ('approve', 'rework'):
        return fail('审核结论无效')
    if decision == 'rework' and not comment:
        return fail('退回时请写明修改要求', next_step='请填写具体修改意见后再点击退回修改')
    req_rev = d.get('rev', d.get('base_rev', d.get('review_rev')))
    req_rev_int = _int(req_rev) if req_rev is not None else None
    now = time.time()
    status = 'done' if decision == 'approve' else 'rework'
    with store.tx() as db:
        cur = db.execute('SELECT status, rev, review_rev FROM paper_sections WHERE id=?', (sid,)).fetchone()
        if cur['status'] != 'review':
            return fail('该章节已经审核过了', 409, next_step='请刷新页面查看最新审核结果')
        if req_rev_int is not None and (req_rev_int != cur['rev'] or (cur['review_rev'] is not None and req_rev_int != cur['review_rev'])):
            return fail(
                f"章节已更新到第 {cur['rev']} 版（当前审阅页面为第 {req_rev_int} 版），请刷新后重新核对再提交审核",
                409,
                conflict={'expected_rev': req_rev_int, 'current_rev': cur['rev'], 'review_rev': cur['review_rev']},
                next_step='请点击刷新重新载入最新版本正文，核对无误后再提交审核结论',
            )
        if cur['review_rev'] is not None and cur['review_rev'] != cur['rev']:
            return fail(
                f"送审后正文已从第 {cur['review_rev']} 版变更为第 {cur['rev']} 版，请重新送审或刷新核对",
                409,
                conflict={'expected_rev': cur['review_rev'], 'current_rev': cur['rev'], 'review_rev': cur['review_rev']},
                next_step='请刷新并确认最新版本后再完成审核',
            )
        reviewed_rev = cur['rev']
        db.execute(
            'UPDATE paper_sections SET status=?, approved_rev=?, finished=?, updated=? WHERE id=?',
            (status, reviewed_rev if status == 'done' else None, now if status == 'done' else None, now, sid),
        )
        if comment:
            db.execute('INSERT INTO paper_comments(section_id,member_id,quote,text,resolved,created) VALUES(?,?,?,?,?,?)',
                       (sid, g.me['id'], '', f'审核意见（第 {reviewed_rev} 版）：' + comment, 1 if status == 'done' else 0, now))
    humans.audit('paper.review', f'section:{sid}', {
        'decision': decision, 'comment': comment, 'rev': reviewed_rev,
        'review_rev': cur['review_rev'] or reviewed_rev,
        'self_review': g.me['id'] == s['owner'],
    })
    store.event(g.me['id'], 'paper', f"审核{'通过' if status == 'done' else '退回'}论文章节「{s['title']}」（第 {reviewed_rev} 版）" + (f'：{comment[:60]}' if comment else ''))
    return ok(status=status, rev=reviewed_rev, decision=decision, stage='section_review')


@bp.post('/api/papers/sections/<int:sid>/reopen')
@member_required()
def section_reopen(sid):
    s = _section(sid)
    if not s:
        return fail('章节不存在', 404)
    p = _paper(s['paper_id'])
    if err := _writable_paper_or_fail(p):
        return err
    if s['status'] != 'done':
        return fail('只有已定稿的章节需要重新打开', 409)
    if not _can_edit(p, s):
        return fail('只有章节负责人、论文发起人或管理员可以重新打开', 403)
    reason = str((request.get_json(silent=True) or {}).get('reason') or '').strip()[:300]
    if not reason:
        return fail('请写明重新打开的原因')
    store.run("UPDATE paper_sections SET status='writing', approved_rev=NULL, finished=NULL, updated=? WHERE id=?", (time.time(), sid))
    store.run("UPDATE paper_suggestions SET state='dismissed' WHERE section_id=? AND kind='review' AND state='running'", (sid,))
    humans.audit('paper.reopen', f'section:{sid}', {'reason': reason, 'rev': s['rev']})
    return ok(rev=s['rev'])


# ---------- 批注 ----------

@bp.post('/api/papers/sections/<int:sid>/comments')
@member_required()
def comment_add(sid):
    s = _section(sid)
    if not s:
        return fail('章节不存在', 404)
    p = _paper(s['paper_id'])
    if err := _writable_paper_or_fail(p):
        return err
    d = request.get_json(silent=True) or {}
    text = str(d.get('text') or '').strip()[:2000]
    if not text:
        return fail('请填写批注内容')
    cid = store.run('INSERT INTO paper_comments(section_id,member_id,quote,text,created) VALUES(?,?,?,?,?)',
                    (sid, g.me['id'], str(d.get('quote') or '')[:500], text, time.time()))
    if s['owner'] != g.me['id']:
        store.event(g.me['id'], 'paper', f"批注论文章节「{s['title']}」：{text[:60]}")
    return ok(comment_id=cid)


@bp.post('/api/papers/comments/<int:cid>/resolve')
@member_required()
def comment_resolve(cid):
    c = store.row('SELECT * FROM paper_comments WHERE id=?', (cid,))
    if not c:
        return fail('批注不存在', 404)
    s = _section(c['section_id'])
    p = _paper(s['paper_id'])
    if err := _writable_paper_or_fail(p):
        return err
    if not (c['member_id'] == g.me['id'] or s['owner'] == g.me['id'] or _can_manage(p)):
        return fail('只有批注人、章节负责人或论文发起人可以处理批注', 403)
    store.run('UPDATE paper_comments SET resolved=1, resolved_by=?, resolved_at=? WHERE id=?', (g.me['id'], time.time(), cid))
    return ok()

