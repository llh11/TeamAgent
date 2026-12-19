"""论文交付清单、里程碑材料和不可覆盖的提交版本。"""
import hashlib
import json
import io
import math
import time
import zipfile
from pathlib import PurePath
from urllib.parse import urlsplit

from flask import Blueprint, g, request

import humans
import papers
import object_blobs
import store
from auth import fail, member_required, ok

bp = Blueprint('paper_package', __name__)

DOCUMENTS = ('.pdf', '.md', '.txt', '.docx')
ITEMS = {
    'paper': ('论文原型 PDF', ('.pdf',)),
    'code': ('代码仓库', ('.zip', '.tar.gz', '.tgz')),
    'data': ('数据来源说明', DOCUMENTS),
    'evidence': ('实验证据', ('.zip', '.pdf', '.csv', '.json', '.png', '.jpg', '.jpeg')),
    'citations': ('文献引用核验表', (*DOCUMENTS, '.xlsx', '.csv')),
    'agent_log': ('Agent 使用日志', (*DOCUMENTS, '.log', '.json', '.jsonl', '.zip')),
    'reproduce': ('可复现说明', (*DOCUMENTS, '.zip')),
    'division': ('人机分工声明', DOCUMENTS),
    'slides': ('答辩 PPT', ('.pptx', '.ppt', '.pdf')),
    'topic': ('选题备案', (*DOCUMENTS, '.png', '.jpg', '.zip')),
    'checkpoint': ('过程检查点', (*DOCUMENTS, '.zip')),
}
CHECKPOINTS = ('topic', 'checkpoint')
SETTINGS = ('topic_due', 'checkpoint_due', 'freeze_at')


@bp.post('/api/papers/<int:pid>/package/block/<int:lid>')
@member_required()
def generate_block_package(pid,lid):
    p,error=papers._get_paper_or_fail(pid)
    if error:return error
    if error := _write_problem(p):
        return error
    from task_review import approved
    from repo import clean_path
    with store.tx() as db:
        link=db.execute("SELECT * FROM paper_links WHERE paper_id=? AND id=? AND kind='agent' AND block_steps!=''",
                        (pid,lid)).fetchone()
        if not link:return fail('板块不存在',404)
        task=db.execute("SELECT * FROM tasks WHERE id=? AND status='done'",(link['ref_id'],)).fetchone()
        if not task or not approved(db,dict(task)):
            return fail('板块成品需通过独立审核后才能下载',409)
        files=[]
        total=0
        directory=link['prefix']
        for file in db.execute('SELECT path,sha,content,size FROM files WHERE task_id=? AND deleted=0 ORDER BY path',(task['id'],)):
            path=clean_path(file['path'])
            if not path or not path.startswith(directory):
                continue
            total+=file['size']
            if total>40*1024*1024:
                return fail('板块文件超过 40 MB，请在论文工作区查看各成果文件',413)
            files.append((path[len(directory):],object_blobs.repo_content(file)))
        title=task['title'].removeprefix('[论文·板块] ')
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
        for path,content in files:
            z.writestr(path,content)
    raw = buf.getvalue()
    sha = hashlib.sha256(raw).hexdigest()
    fname = f'{title[:60]}-板块成品.zip'
    folder = f'论文/p{pid}'
    cur_proj = store.project_id()
    with store.project_scope('default'):
        existing = store.row('SELECT * FROM assets WHERE project=? AND folder=? AND name=? AND sha=? AND deleted=0 ORDER BY id DESC LIMIT 1',
                             (cur_proj, folder, fname, sha))
    if existing:
        asset = dict(existing)
    else:
        asset = humans.store_upload(io.BytesIO(raw), fname, 'project', folder, 'paper,block',
                                    f'独立审核通过的板块成果 · 任务 #{link["ref_id"]}')
    return ok(asset=asset,files=len(files))


@bp.post('/api/papers/<int:pid>/package/generate')
@member_required()
def generate_draft_package(pid):
    """Assemble the paper the team has now, directly from the project's records."""
    p,error=papers._get_paper_or_fail(pid)
    if error:return error
    if error := _write_problem(p):
        return error
    import paper_work
    import repo
    _,md=papers.export(pid,'md',False)
    _,bib=papers.export(pid,'bib',False)
    links=paper_work.link_states(pid)
    sections=store.rows('SELECT title, words, status FROM paper_sections WHERE paper_id=? ORDER BY ord,id',(pid,))
    gaps=[s['title'] for s in sections if not s['words']]
    progress=['# 初稿交付说明','当前版本供核对和继续写作。','打开 draft.md 查看当前正文；references.bib 来自当前文献库。']
    if not sections:progress.append('当前尚无章节。')
    if gaps:progress.append('尚未撰写：'+'、'.join(gaps))
    for l in links:
        if not l['done']:
            progress.append(f"- {l['title']}：{l['status_label']}"+(' · '+l['note'] if l.get('note') else ''))
    buf=io.BytesIO()
    allowed=(*paper_work.OUTPUT_TEXT,*paper_work.OUTPUT_IMAGE)
    done={l['ref_id'] for l in links if l['done'] and l['kind']=='agent'}
    added,skipped,budget=0,0,18*1024*1024
    def _zip_write(z, name, data):
        info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        z.writestr(info, data)
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
        _zip_write(z,'draft.md',md)
        _zip_write(z,'references.bib',bib)
        for row in store.rows("SELECT path,size,task_id FROM files WHERE deleted=0 AND path LIKE ? ORDER BY path",(f'paper/p{pid}/%',)):
            path=repo.clean_path(row['path'])
            if not path or row['task_id'] not in done or not path.endswith(allowed):continue
            if row['size']>budget or added>=300:
                skipped+=1
                continue
            file=store.row('SELECT sha,content FROM files WHERE path=? AND deleted=0',(path,))
            if not file:continue
            blob=object_blobs.repo_content(file)
            if len(blob)>budget:
                skipped+=1
                continue
            _zip_write(z,path,blob);budget-=len(blob);added+=1
        if skipped:progress.append(f'{skipped} 个成果超过压缩包容量限制，可在团队仓库中打开。')
        _zip_write(z,'README.md','\n\n'.join(progress)+'\n')
    raw = buf.getvalue()
    sha = hashlib.sha256(raw).hexdigest()
    fname = f"{p['title'][:60]}-初稿包.zip"
    folder = f"论文/p{pid}"
    cur_proj = store.project_id()
    with store.project_scope('default'):
        existing = store.row('SELECT * FROM assets WHERE project=? AND folder=? AND name=? AND sha=? AND deleted=0 ORDER BY id DESC LIMIT 1',
                             (cur_proj, folder, fname, sha))
    if existing:
        a = dict(existing)
    else:
        a = humans.store_upload(io.BytesIO(raw), fname, 'project', folder, 'paper,draft', f"系统整理的初稿交付包 · {added} 个已有工作成果")
    return ok(asset=a, missing=gaps, files=added, stage='draft')


REQUIRED_ITEMS = tuple(k for k in ITEMS if k not in CHECKPOINTS)


def _required_items(settings):
    custom = settings.get('required_items')
    if isinstance(custom, list):
        valid = [k for k in custom if k in ITEMS]
        if valid:
            return tuple(valid)
    return REQUIRED_ITEMS


def freeze_readiness(pid, db=None):
    """Evaluate formal delivery freeze gates: required materials, final section approval, AI confirmations, and open gates."""
    select = (lambda sql, args=(): [dict(r) for r in db.execute(sql, args).fetchall()]) if db is not None else store.rows
    p_rows = select('SELECT * FROM papers WHERE id=?', (pid,))
    if not p_rows:
        return {'ready': False, 'problems': ['论文不存在'], 'missing_items': [], 'unapproved_sections': [],
                'unconfirmed_ai_sections': [], 'open_gates': [], 'next_step': ''}
    p = p_rows[0]
    settings = _settings(p)
    req_items = _required_items(settings)
    submitted = {r['item'] for r in select('SELECT DISTINCT item FROM paper_package WHERE paper_id=?', (pid,))}
    missing_items = [{'key': k, 'label': ITEMS[k][0]} for k in req_items if k not in submitted]

    secs = select('SELECT * FROM paper_sections WHERE paper_id=? ORDER BY ord, id', (pid,))
    unapproved_sections = []
    for s in secs:
        if s['status'] != 'done':
            unapproved_sections.append({'id': s['id'], 'title': s['title'], 'status': s['status'], 'rev': s['rev']})
        elif s.get('approved_rev') is not None and s['approved_rev'] != s['rev']:
            unapproved_sections.append({'id': s['id'], 'title': s['title'], 'status': 'stale_approval', 'rev': s['rev'], 'approved_rev': s['approved_rev']})

    st = papers.statement(pid, db=db)
    unconfirmed_ai = list(st.get('unconfirmed_sections') or [])

    open_gates = [
        {'id': r['id'], 'title': r['title'], 'status': r['status']}
        for r in select(
            "SELECT h.id,h.title,h.status FROM paper_links l JOIN human_tasks h ON h.id=l.ref_id "
            "WHERE l.paper_id=? AND l.kind='human' AND h.gate!='' AND h.status NOT IN ('approved','cancelled')",
            (pid,),
        )
    ]

    problems = []
    if not secs:
        problems.append('论文尚未建立任何章节')
    if missing_items:
        problems.append('必备材料未齐：缺少 ' + '、'.join(x['label'] for x in missing_items))
    if unapproved_sections:
        problems.append('存在未通过人工终审定稿的章节：' + '、'.join(x['title'] for x in unapproved_sections))
    if unconfirmed_ai:
        problems.append('存在未完成人工逐句核改确认的 AI 章节：' + '、'.join(unconfirmed_ai))
    if open_gates:
        problems.append('存在尚未通过的人工前置/终审门禁：' + '、'.join(x['title'] for x in open_gates))

    next_steps = []
    if missing_items:
        next_steps.append('补齐缺失的交付材料（' + '、'.join(x['label'] for x in missing_items[:4]) + '）')
    if unapproved_sections:
        next_steps.append('完成所有章节的人工审核定稿')
    if unconfirmed_ai:
        next_steps.append('在章节提交时逐句核改并确认 AI 使用声明')
    if open_gates:
        next_steps.append('完成或取消未结束的人工前置/终审事项')
    return {
        'ready': not problems,
        'problems': problems,
        'missing_items': missing_items,
        'unapproved_sections': unapproved_sections,
        'unconfirmed_ai_sections': unconfirmed_ai,
        'open_gates': open_gates,
        'next_step': '请先' + '，再'.join(next_steps) + '后重新冻结正式交付包' if next_steps else '',
    }


def build_formal_snapshot(pid, db, actor, now):
    """Create an immutable formal delivery snapshot linking all artifacts at the frozen version."""
    p = dict(db.execute('SELECT * FROM papers WHERE id=?', (pid,)).fetchone())
    secs = [dict(r) for r in db.execute('SELECT * FROM paper_sections WHERE paper_id=? ORDER BY ord, id', (pid,)).fetchall()]
    refs = [dict(r) for r in db.execute(
        'SELECT id,key,kind,title,authors,year,venue,doi,url,verified,source FROM paper_refs WHERE paper_id=? ORDER BY key', (pid,)
    ).fetchall()]
    outputs = [dict(r) for r in db.execute(
        "SELECT path,rev,sha,size,author,task_id,updated_at FROM files WHERE deleted=0 AND path LIKE ? ORDER BY path",
        (f'paper/p{pid}/%',),
    ).fetchall()]
    pkg_rows = [dict(r) for r in db.execute(
        'SELECT item,version,origin,asset_id,url,name,sha,size,note,member_id,created FROM paper_package WHERE paper_id=? ORDER BY item, version DESC',
        (pid,),
    ).fetchall()]
    latest_pkg = {}
    for row in pkg_rows:
        latest_pkg.setdefault(row['item'], row)
    st = papers.statement(pid, db=db)
    st_by_sid = {r['section_id']: r for r in st['rows']}
    proj = store.project_id()
    reviews = []
    sec_snaps = []
    for s in secs:
        st_row = st_by_sid.get(s['id'], {})
        sec_snaps.append({
            'id': s['id'],
            'title': s['title'],
            'ord': s['ord'],
            'mode': s['mode'],
            'core': bool(s['core']),
            'owner': s['owner'],
            'reviewer': s['reviewer'],
            'status': s['status'],
            'rev': s['rev'],
            'review_rev': s.get('review_rev'),
            'approved_rev': s.get('approved_rev') if s.get('approved_rev') is not None else s['rev'],
            'words': s['words'],
            'content_sha256': hashlib.sha256((s['content'] or '').encode('utf-8')).hexdigest(),
            'human_confirmed': bool(st_row.get('human_confirmed', True)),
            'confirmed_by': st_row.get('confirmed_by'),
            'confirmed_rev': st_row.get('confirmed_rev'),
        })
        audits = db.execute(
            "SELECT id,ts,actor,kind,detail,hash FROM audit_log WHERE project=? AND target=? AND kind IN ('paper.submit','paper.review') ORDER BY id",
            (proj, f"section:{s['id']}"),
        ).fetchall()
        for a in audits:
            det = papers._json(a['detail'], {})
            if det.get('rev') == s['rev']:
                reviews.append({
                    'audit_id': a['id'], 'section_id': s['id'], 'rev': s['rev'],
                    'kind': a['kind'], 'actor': a['actor'], 'ts': a['ts'], 'detail': det, 'hash': a['hash'],
                })

    import paper_repro
    repro_meta = paper_repro.collect_repro_metadata(pid, db=db)
    exp = repro_meta.get('experiment') or {}
    version = db.execute('SELECT COALESCE(MAX(version),0)+1 FROM paper_snapshots WHERE paper_id=?', (pid,)).fetchone()[0]
    body = {
        'schema_version': '2.7.0',
        'ro_crate_profile': paper_repro.WORKFLOW_PROFILE if exp.get('entrypoint') else None,
        'stage': 'formal_freeze',
        'paper_id': pid,
        'snapshot_version': version,
        'frozen_at': now,
        'frozen_by': actor,
        'paper': {k: p[k] for k in ('id', 'title', 'kind', 'venue', 'authors', 'lang', 'cite_style', 'status')},
        'sections': sec_snaps,
        'refs': refs,
        'outputs': outputs,
        'package_items': latest_pkg,
        'reviews': reviews,
        'ai_statement': {'text': st['text'], 'model': st['model'], 'rows': st['rows'], 'unconfirmed_sections': st['unconfirmed_sections']},
        'repro': {
            'section_revs': {str(s['id']): s['rev'] for s in sec_snaps},
            'code_versions': repro_meta.get('code_versions') or [],
            'data_checksums': repro_meta.get('data_checksums') or [],
            'dependency_locks': repro_meta.get('dependency_locks') or [],
            'env_id': repro_meta.get('env_id') or '',
            'entrypoint': exp.get('entrypoint') or '',
            'experiment': exp,
            'params': exp.get('params') or {},
            'metric_specs': exp.get('metrics') or {},
            'results': repro_meta.get('results') or {},
            'signoffs': [{'audit_id': r['audit_id'], 'section_id': r['section_id'], 'rev': r['rev'], 'actor': r['actor'], 'kind': r['kind']} for r in reviews],
        },
    }
    encoded = json.dumps(body, ensure_ascii=False, sort_keys=True)
    digest = hashlib.sha256(encoded.encode('utf-8')).hexdigest()
    body['digest'] = digest
    snap_id = db.execute(
        'INSERT INTO paper_snapshots(paper_id,version,created_by,created_at,digest,snapshot) VALUES(?,?,?,?,?,?)',
        (pid, version, actor, now, digest, json.dumps(body, ensure_ascii=False)),
    ).lastrowid
    return snap_id, version, digest, body


def _settings(p):
    data = papers._json(p['package'], {})
    return data if isinstance(data, dict) else {}


def _frozen(settings, now):
    return bool(settings.get('frozen') or (settings.get('freeze_at') and now >= settings['freeze_at']))


def _write_problem(p):
    if not p or p['status'] == 'deleted':
        return fail('论文不存在', 404)
    if p['status'] != 'active' or not papers._active():
        return fail('当前项目或论文处于只读状态', 409)
    return None


def _file_matches(a, exts):
    suffix = ''.join(PurePath(a['name']).suffixes[-2:]).lower()
    ext = next((ext for ext in exts if suffix.endswith(ext)), '')
    if not (ext and a['size']):
        return False
    try:
        with object_blobs.open_asset(humans._blob(a['sha']), a['sha'], a['size']) as f:
            head = f.read(8)
    except OSError:
        return False
    magic = {'.pdf': b'%PDF-', '.zip': b'PK', '.docx': b'PK', '.xlsx': b'PK', '.pptx': b'PK',
             '.ppt': b'\xd0\xcf\x11\xe0', '.tar.gz': b'\x1f\x8b', '.tgz': b'\x1f\x8b',
             '.png': b'\x89PNG\r\n\x1a\n', '.jpg': b'\xff\xd8\xff', '.jpeg': b'\xff\xd8\xff'}
    return head.startswith(magic[ext]) if ext in magic else not head.startswith((b'MZ', b'\x7fELF'))


@bp.get('/api/papers/<int:pid>/package')
@member_required()
def package_get(pid):
    p, error = papers._get_paper_or_fail(pid)
    if error:
        return error
    settings = _settings(p)
    frozen = _frozen(settings, time.time())
    versions = {key: [] for key in ITEMS}
    names = papers._names()
    for row in store.rows('SELECT * FROM paper_package WHERE paper_id=? ORDER BY version DESC', (pid,)):
        if row['item'] in versions:
            versions[row['item']].append(dict(row, member_name=names.get(row['member_id'], '已移除成员')))
    import paper_repro
    snap_row = store.row('SELECT id,version,created_by,created_at,digest FROM paper_snapshots WHERE paper_id=? ORDER BY version DESC LIMIT 1', (pid,))
    rstatus = paper_repro.repro_status(pid)
    return ok(settings=settings, frozen=frozen, can_manage=papers._can_manage(p),
              writable=p['status'] == 'active' and papers._active() and not frozen,
              stage='formal_freeze' if frozen else 'package_preparing',
              readiness=freeze_readiness(pid),
              snapshot=snap_row,
              repro_status=rstatus,
              items=[dict(key=k, label=label, extensions=exts, versions=versions[k], link=k == 'code', checkpoint=k in CHECKPOINTS)
                     for k, (label, exts) in ITEMS.items()])


@bp.get('/api/papers/<int:pid>/snapshot')
@member_required()
def package_snapshot_get(pid):
    p, error = papers._get_paper_or_fail(pid)
    if error:
        return error
    ver = request.args.get('version', type=int)
    if ver is not None:
        row = store.row('SELECT * FROM paper_snapshots WHERE paper_id=? AND version=?', (pid, ver))
    else:
        row = store.row('SELECT * FROM paper_snapshots WHERE paper_id=? ORDER BY version DESC LIMIT 1', (pid,))
    if not row:
        return fail('尚未生成正式冻结快照', 404, next_step='请先补齐必备材料、完成章节人工终审并在交付包中执行冻结')
    return ok(snapshot=papers._json(row['snapshot'], {}), id=row['id'], version=row['version'], digest=row['digest'])


@bp.post('/api/papers/<int:pid>/package/settings')
@member_required()
def package_settings(pid):
    p = papers._paper(pid)
    if error := _write_problem(p):
        return error
    if not papers._can_manage(p):
        return fail('只有论文发起人或管理员可以设置检查点和冻结交付包', 403)
    d = request.get_json(silent=True) or {}
    changes = {k: d[k] for k in SETTINGS if k in d}
    if any(v is not None and (type(v) not in (int, float) or not 0 < v < 4102444800 or not math.isfinite(v))
           for v in changes.values()):
        return fail('请选择有效的日期与时间')
    snap_meta = None
    with store.tx() as db:
        p = db.execute('SELECT status,package FROM papers WHERE id=?', (pid,)).fetchone()
        settings = _settings(p)
        now = time.time()
        already_frozen = _frozen(settings, now)
        # 若已有冻结快照但章节已修订重审，允许显式 re_freeze 生成新版本不可变快照（v2+）
        re_freeze = bool(d.get('freeze') is True and d.get('re_freeze') is True)
        if p['status'] != 'active' or (already_frozen and not re_freeze):
            return fail('交付包已冻结或论文处于只读状态', 409)
        settings.update(changes)
        dates = [settings[k] for k in SETTINGS if settings.get(k)]
        if dates != sorted(dates):
            return fail('请按选题备案、过程检查点、冻结的顺序设置时间')
        if d.get('freeze') is True:
            readiness = freeze_readiness(pid, db=db)
            if not readiness['ready']:
                return fail(
                    '正式交付冻结未通过门禁：' + '；'.join(readiness['problems']),
                    409,
                    readiness=readiness,
                    next_step=readiness['next_step'],
                )
            snap_id, snap_ver, snap_digest, snap_body = build_formal_snapshot(pid, db, g.me['id'], now)
            settings['frozen'] = True
            settings['frozen_at'] = now
            settings['snapshot_id'] = snap_id
            settings['snapshot_version'] = snap_ver
            settings['snapshot_digest'] = snap_digest
            snap_meta = {'id': snap_id, 'version': snap_ver, 'digest': snap_digest, 'snapshot': snap_body}
        db.execute('UPDATE papers SET package=? WHERE id=?', (json.dumps(settings), pid))
    humans.audit('paper.package.settings', f'paper:{pid}', settings)
    return ok(settings=settings, frozen=_frozen(settings, time.time()),
              stage='formal_freeze' if snap_meta else 'package_preparing',
              **(dict(snapshot=snap_meta['snapshot'], snapshot_id=snap_meta['id'],
                      snapshot_version=snap_meta['version'], snapshot_digest=snap_meta['digest']) if snap_meta else {}))


@bp.post('/api/papers/<int:pid>/package')
@member_required()
def package_submit(pid):
    p = papers._paper(pid)
    if error := _write_problem(p):
        return error
    d = request.get_json(silent=True) or {}
    item = d.get('item')
    if not isinstance(item, str) or item not in ITEMS:
        return fail('交付物类型无效')
    aid = humans._int(d.get('asset_id'))
    url = str(d.get('url') or '').strip()
    if bool(aid) == bool(url):
        return fail('请提供一个附件或代码仓库链接')
    if url:
        try:
            u = urlsplit(url)
            valid = u.scheme in ('http', 'https') and u.hostname and not (u.username or u.password)
        except ValueError:
            valid = False
        if item != 'code' or not valid or len(url) > 1000 or '\\' in url or any(ch.isspace() or ord(ch) < 32 for ch in url):
            return fail('只有代码仓库可以使用 HTTP(S) 链接')
    member = g.me['id']
    if aid:
        # Initialize the team database before using it from an attached project database.
        with store.project_scope('default'):
            store.conn().close()
    with store.tx() as db:
        current = db.execute('SELECT status,package FROM papers WHERE id=?', (pid,)).fetchone()
        now = time.time()
        if current['status'] != 'active' or _frozen(_settings(current), now):
            return fail('交付包已冻结或论文处于只读状态', 409)
        name, sha, size = url, '', 0
        if aid:
            table = store.shared_table(db, 'assets')
            a = db.execute(f'SELECT * FROM {table} WHERE id=? AND deleted=0 AND project=?', (aid, store.project_id())).fetchone()
            if not a or a['owner'] != member or a['state'] not in ('shared', 'approved', 'superseded'):
                return fail('请选择你上传到本项目且可用的文件', 403)
            if not _file_matches(a, ITEMS[item][1]):
                return fail('附件为空、不可用或格式不符合此交付项', 422)
            name, sha, size = a['name'], a['sha'], a['size']
            saved = db.execute('SELECT version FROM paper_package WHERE paper_id=? AND item=? AND asset_id=?',
                               (pid, item, aid)).fetchone()
            if saved:
                return ok(version=saved['version'])
            db.execute(f'UPDATE {table} SET package_locked=1 WHERE id=?', (aid,))
        version = db.execute('SELECT COALESCE(MAX(version),0)+1 FROM paper_package WHERE paper_id=? AND item=?',
                             (pid, item)).fetchone()[0]
        db.execute('INSERT INTO paper_package(paper_id,item,version,origin,asset_id,url,name,sha,size,note,member_id,created) '
                   'VALUES(?,?,?,?,?,?,?,?,?,?,?,?)', (pid, item, version, 'upload' if aid else 'link', aid, url, name, sha, size,
                                                        str(d.get('note') or '')[:1000], member, now))
    humans.audit('paper.package.submit', f'paper:{pid}', {'item': item, 'version': version, 'asset_id': aid, 'sha256': sha})
    return ok(version=version)
