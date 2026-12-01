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
        for file in db.execute('SELECT path,content,size FROM files WHERE task_id=? AND deleted=0 ORDER BY path',(task['id'],)):
            path=clean_path(file['path'])
            if not path or not path.startswith(directory):
                continue
            total+=file['size']
            if total>40*1024*1024:
                return fail('板块文件超过 40 MB，请在论文工作区查看各成果文件',413)
            files.append((path[len(directory):],file['content'] or b''))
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
            file=store.row('SELECT content FROM files WHERE path=? AND deleted=0',(path,))
            if not file:continue
            blob=file['content'] or b''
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
    return ok(asset=a,missing=gaps,files=added)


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
        with open(humans._blob(a['sha']), 'rb') as f:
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
    return ok(settings=settings, frozen=frozen, can_manage=papers._can_manage(p),
              writable=p['status'] == 'active' and papers._active() and not frozen,
              items=[dict(key=k, label=label, extensions=exts, versions=versions[k], link=k == 'code', checkpoint=k in CHECKPOINTS)
                     for k, (label, exts) in ITEMS.items()])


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
    with store.tx() as db:
        p = db.execute('SELECT status,package FROM papers WHERE id=?', (pid,)).fetchone()
        settings = _settings(p)
        if p['status'] != 'active' or _frozen(settings, time.time()):
            return fail('交付包已冻结或论文处于只读状态', 409)
        settings.update(changes)
        dates = [settings[k] for k in SETTINGS if settings.get(k)]
        if dates != sorted(dates):
            return fail('请按选题备案、过程检查点、冻结的顺序设置时间')
        if d.get('freeze') is True:
            settings['frozen'] = True
            settings['frozen_at'] = time.time()
        db.execute('UPDATE papers SET package=? WHERE id=?', (json.dumps(settings), pid))
    humans.audit('paper.package.settings', f'paper:{pid}', settings)
    return ok(settings=settings, frozen=_frozen(settings, time.time()))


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
