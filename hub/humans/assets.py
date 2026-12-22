"""团队资料库：内容寻址去重、版本管理、配额控制与定向分发签收。"""
import hashlib
import io
from pathlib import Path
from contextlib import nullcontext
import mimetypes
import os
import re
import tempfile
import time

from flask import g, request, send_file

import object_blobs
import store
from auth import fail, member_required, ok
from .audit import audit
from .common import (
    INLINE_MIME, MAX_FILE, QUOTA_MB, TEXT_EXT, bp,
    _int, _is_admin, _json, _names, _project_active, members,
)

SUBMISSION_DRAFT = 'submission_draft'
SUBMISSION_DRAFT_TTL = 7 * 86400

def _asset_dir():
    return os.path.join(os.path.dirname(store.database_path()), 'assets')


def _blob(sha):
    return os.path.join(_asset_dir(), sha[:2], sha)


def _is_restricted(a):
    tags = {t.strip().lower() for t in re.split(r'[,，\s]+', str((a or {}).get('tags') or '')) if t.strip()}
    return bool(tags & {'restricted', 'private', '受限', '机密'})


def _can_access_asset(a, mid=None, is_admin=None):
    if not a:
        return False
    if not _is_restricted(a):
        return True
    if mid is None:
        me = getattr(g, 'me', None)
        mid = me['id'] if me else None
        if is_admin is None:
            is_admin = bool(me and me.get('role') == 'admin')
    if is_admin or (mid is not None and a.get('owner') == mid):
        return True
    if mid is None:
        return False
    with store.project_scope('default'):
        granted = store.row('SELECT 1 x FROM asset_receipts WHERE asset_id=? AND member_id=?', (a['id'], mid))
    return bool(granted)


def _visible(a, pid=None, *, draft_task=None, draft_owner=None):
    pid = pid or store.project_id()
    if not a or a['deleted'] or a['project'] not in ('', pid):
        return False
    if a['state'] == SUBMISSION_DRAFT:
        return (draft_task is not None and draft_owner is not None and a['project'] == pid
                and a['task_id'] == draft_task and a['owner'] == draft_owner)
    return True


def get_asset(aid, *, check_access=False, draft_task=None, draft_owner=None, db=None):
    pid = store.project_id()
    if db is None:
        with store.project_scope('default'):
            a = store.row('SELECT * FROM assets WHERE id=?', (aid,))
    else:
        row = db.execute('SELECT * FROM team_identity.assets WHERE id=?', (aid,)).fetchone()
        a = dict(row) if row else None
    if not _visible(a, pid, draft_task=draft_task, draft_owner=draft_owner):
        return None
    if check_access and not _can_access_asset(a):
        return None
    return a


def _asset_view(a, names):
    a = dict(a)
    a['owner_name'] = names.get(a['owner'], '已移除成员')
    a['scope'] = 'team' if a['project'] == '' else 'project'
    a['previewable'] = a['mime'] in INLINE_MIME or os.path.splitext(a['name'])[1].lower() in TEXT_EXT
    return a


def _quota_used(db=None, table='assets'):
    sql = f'SELECT SUM(size) n FROM (SELECT sha, MAX(size) size FROM {table} WHERE deleted=0 GROUP BY sha) AS unique_blobs'
    r = store.row(sql) if db is None else db.execute(sql).fetchone()
    return (r and r['n']) or 0


def _safe_name(name):
    name = os.path.basename(str(name or '').replace('\\', '/')).strip()
    name = re.sub(r'[\x00-\x1f<>:"|?*]', '_', name)[:120]
    return name or 'file'


def store_upload(fh, name, scope, folder, tags, note, replace=None, task_id=None, owner=None, *, idempotent=False, transaction=None, submission_draft=False):
    """把上传流写入去重存储并登记。返回资产行。owner 默认为当前请求的成员(Agent 代办成果记在任务负责人名下)。"""
    pid = store.project_id()
    os.makedirs(_asset_dir(), exist_ok=True)
    h, size = hashlib.sha256(), 0
    fd, tmp = tempfile.mkstemp(dir=_asset_dir())
    try:
        with os.fdopen(fd, 'wb') as out:
            while True:
                chunk = fh.read(1 << 20)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_FILE:
                    raise ValueError(f'单个文件不能超过 {MAX_FILE // 1024 // 1024} MB')
                h.update(chunk)
                out.write(chunk)
        sha = h.hexdigest()
        name = _safe_name(name)
        with store.project_scope('default'):
            quota = float(store.conf().get('asset_quota_mb') or QUOTA_MB) * 1024 * 1024
            table = 'team_identity.assets' if transaction is not None else 'assets'
            with (nullcontext(transaction) if transaction is not None else store.tx()) as db:
                if submission_draft:
                    db.execute(f"UPDATE {table} SET deleted=1 WHERE state=? AND deleted=0 AND created<?",
                               (SUBMISSION_DRAFT, time.time() - SUBMISSION_DRAFT_TTL))
                    existing = db.execute(f'SELECT * FROM {table} WHERE project=? AND task_id=? AND owner=? '
                                          'AND name=? AND sha=? AND state=? AND deleted=0 ORDER BY id LIMIT 1',
                                          (pid, task_id, owner, name, sha, SUBMISSION_DRAFT)).fetchone()
                    if existing:
                        return dict(existing)
                elif idempotent:
                    existing = db.execute(f'SELECT * FROM {table} WHERE project=? AND task_id=? AND folder=? AND '
                                          'name=? AND sha=? AND tags=? AND note=? AND state!=? AND deleted=0 ORDER BY id LIMIT 1',
                                          (pid, task_id, folder, name, sha, tags, note, SUBMISSION_DRAFT)).fetchone()
                    if existing:
                        return dict(existing)
                fresh = not db.execute(f'SELECT 1 FROM {table} WHERE sha=? AND deleted=0', (sha,)).fetchone()
                if fresh and _quota_used(db, table) + size > quota:
                    raise ValueError('团队资料库空间已满，请清理旧文件或联系管理员调整配额')
                version, parent = 1, None
                if replace:
                    old = db.execute(f'SELECT * FROM {table} WHERE id=?', (replace,)).fetchone()
                    if not _visible(old, pid) or old['state'] == 'superseded':
                        raise ValueError('要更新的文件不存在或已有更新版本')
                    if old['owner'] != g.me['id'] and not _is_admin():
                        raise PermissionError('只能更新自己上传的文件')
                    if old['state'] == 'pending':
                        raise ValueError('该文件正在作为成果审核，审核结束后再更新版本')
                    version, parent = old['version'] + 1, old['id']
                    scope = 'team' if old['project'] == '' else 'project'
                    folder, tags, note = folder or old['folder'], tags or old['tags'], note or old['note']
                dest = _blob(sha)
                if not object_blobs.write_asset(Path(tmp), sha, size) and not os.path.exists(dest):
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    os.replace(tmp, dest)
                mime = mimetypes.guess_type(name)[0] or 'application/octet-stream'
                aid = db.execute(f'INSERT INTO {table}(name,sha,size,mime,project,folder,tags,note,owner,task_id,state,version,parent,created) '
                                'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                                (name, sha, size, mime, '' if scope == 'team' else pid, str(folder or '')[:80].strip('/ '),
                                 str(tags or '')[:200], str(note or '')[:500], owner if owner is not None else g.me['id'], task_id,
                                 SUBMISSION_DRAFT if submission_draft else 'shared',
                                 version, parent, time.time())).lastrowid
                if parent:
                    db.execute(f"UPDATE {table} SET state='superseded' WHERE id=?", (parent,))
                row = dict(db.execute(f'SELECT * FROM {table} WHERE id=?', (aid,)).fetchone())
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    if transaction is None:
        audit('asset.upload', f'asset:{aid}', {'name': name, 'sha256': sha, 'size': size, 'version': version, 'parent': parent, 'scope': scope})
    return row


@bp.get('/api/assets')
@member_required()
def assets_list():
    pid = store.project_id()
    q = (request.args.get('q') or '').strip().lower()
    folder = request.args.get('folder')
    with store.project_scope('default'):
        rows = store.rows("SELECT * FROM assets WHERE deleted=0 AND state!=? AND project IN ('',?) ORDER BY id DESC", (SUBMISSION_DRAFT, pid))
        names = {m['id']: m['name'] for m in store.rows('SELECT id,name FROM members')}
        receipts = store.rows('SELECT r.*, m.name AS member FROM asset_receipts r LEFT JOIN members m ON m.id=r.member_id')
        used = _quota_used()
        quota = float(store.conf().get('asset_quota_mb') or QUOTA_MB)
    by_asset = {}
    for r in receipts:
        by_asset.setdefault(r['asset_id'], []).append(r)
    history = request.args.get('history') == '1'
    out = []
    for a in rows:
        if a['state'] == 'superseded' and not history:
            continue
        if not _can_access_asset(a):
            continue
        if folder is not None and folder != '' and a['folder'] != folder:
            continue
        if q and q not in f"{a['name']} {a['tags']} {a['note']} {a['folder']}".lower():
            continue
        v = _asset_view(a, names)
        v['restricted'] = _is_restricted(a)
        v['receipts'] = [{'member': r['member'], 'read': r['read']} for r in by_asset.get(a['id'], [])]
        out.append(v)
    folders = sorted({a['folder'] for a in rows if a['folder']})
    return ok(assets=out, folders=folders, used=used, used_mb=round(used / 1024 / 1024, 2), quota_mb=quota,
              max_file_mb=MAX_FILE // 1024 // 1024, me=g.me['id'], admin=_is_admin())


@bp.post('/api/assets')
@member_required()
def assets_upload():
    if (request.content_length or 0) > MAX_FILE * 4 + 1024 * 1024:
        return fail('一次上传的文件总量过大，请分批上传', 413)
    files = request.files.getlist('file')
    if not files:
        return fail('请选择要上传的文件')
    f = request.form
    if 'draft_task' in f:
        return _upload_submission_draft(_int(f.get('draft_task')), files)
    scope = 'team' if f.get('scope') == 'team' else 'project'
    replace = _int(f.get('replace'))
    if replace and len(files) != 1:
        return fail('更新版本时一次只能上传一个文件')
    saved = []
    try:
        for fh in files:
            saved.append(store_upload(fh.stream, fh.filename, scope, f.get('folder', ''), f.get('tags', ''), f.get('note', ''), replace))
    except PermissionError as e:
        return fail(str(e), 403)
    except ValueError as e:
        return fail(str(e), 413 if '超过' in str(e) or '已满' in str(e) else 400, saved=[a['id'] for a in saved])
    if saved:
        store.event(g.me['id'], 'asset', f"上传资料 {'、'.join(a['name'] for a in saved)[:120]}")
    return ok(assets=saved)


def _upload_submission_draft(tid, files):
    if not _project_active():
        return fail('当前项目已暂停或结束', 409)
    if not tid or len(files) > 30:
        return fail('请选择有效的人员任务，每次最多 30 个附件')
    owner = g.me['id']
    try:
        with store.tx() as db:
            task = db.execute('SELECT assignee,status,title FROM human_tasks WHERE id=?', (tid,)).fetchone()
            if not task:
                return fail('任务不存在', 404)
            if task['assignee'] != owner:
                return fail('只有负责人可以上传本次提交的附件', 403)
            pending = task['status'] == 'submitted' and db.execute(
                "SELECT 1 FROM human_submissions WHERE task_id=? AND state='pending' AND origin='agent'", (tid,)).fetchone()
            if task['status'] not in ('todo', 'doing', 'rework') and not pending:
                return fail('当前任务状态不能上传待送审附件', 409)
            saved = [store_upload(fh.stream, fh.filename, 'project', f'成果/#{tid}', '', task['title'],
                                  task_id=tid, owner=owner, transaction=db, submission_draft=True) for fh in files]
    except (ValueError, PermissionError) as exc:
        return fail(str(exc), 413 if '超过' in str(exc) or '已满' in str(exc) else 400)
    return ok(assets=saved)


@bp.post('/api/assets/<int:aid>/signed-url')
@member_required()
def asset_signed_url(aid):
    from urllib.parse import urlencode
    import auth as _auth
    a = get_asset(aid)
    if not a:
        return fail('文件不存在', 404)
    if not _can_access_asset(a):
        return fail('该资料为受限资料，仅上传者、管理员或已授权成员可访问', 403)
    path = f'/api/assets/{aid}/file'
    params = _auth.sign_download(path, g.me['id'], store.team_id(), ttl=300, project_id=store.project_id())
    return ok(url=f"{path}?{urlencode(params)}", expires_in=300)


@bp.get('/api/assets/<int:aid>/file')
def asset_file(aid):
    import auth as _auth
    tok = _auth._token()
    if tok:
        m = _auth.find_member_by_token(tok)
        tid, pid = store.team_id(), store.project_id()
    else:
        m, tid, pid = _auth.verify_download_context(f'/api/assets/{aid}/file')
    if not m:
        return fail('未登录或下载链接已过期', 401)
    g.me = m
    g.me_team = store.team_id()
    with store.team_scope(tid), store.project_scope(pid):
        a = get_asset(aid)
        if not a:
            return fail('文件不存在', 404)
        if not _can_access_asset(a):
            return fail('该资料为受限资料，仅上传者、管理员或已授权成员可访问', 403, next_step='请联系资料上传者或管理员定向授权后再下载')
        try:
            with object_blobs.open_asset(_blob(a['sha']), a['sha'], a['size']) as source:
                payload = io.BytesIO(source.read())
        except FileNotFoundError:
            return fail('资料不存在', 404)
        inline = request.args.get('inline') == '1' and a['mime'] in INLINE_MIME
        with store.project_scope('default'):
            store.run('UPDATE assets SET downloads=downloads+1 WHERE id=?', (aid,))
            store.run('UPDATE asset_receipts SET read=COALESCE(read,?) WHERE asset_id=? AND member_id=?', (time.time(), aid, g.me['id']))
        if not inline:
            audit('asset.download', f'asset:{aid}', {'name': a['name']})
    resp = send_file(payload, mimetype=a['mime'] if inline else 'application/octet-stream',
                     as_attachment=not inline, download_name=a['name'], max_age=0)
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    resp.headers['Content-Security-Policy'] = "default-src 'none'; img-src 'self'; sandbox"
    return resp


@bp.get('/api/assets/<int:aid>/text')
@member_required()
def asset_text(aid):
    a = get_asset(aid)
    if not a or os.path.splitext(a['name'])[1].lower() not in TEXT_EXT:
        return fail('该文件不支持文本预览', 404)
    if not _can_access_asset(a):
        return fail('该资料为受限资料，无权预览', 403)
    return ok(text=_excerpt(a, 60000), truncated=a['size'] > 60000)


def _excerpt(a, limit):
    try:
        with object_blobs.open_asset(_blob(a['sha']), a['sha'], a['size']) as fh:
            return fh.read(limit).decode('utf-8', 'replace')
    except OSError:
        return ''


def _can_manage_asset(a):
    return a['owner'] == g.me['id'] or _is_admin()


@bp.post('/api/assets/<int:aid>')
@member_required()
def asset_edit(aid):
    a = get_asset(aid)
    if not a:
        return fail('文件不存在', 404)
    if not _can_manage_asset(a):
        return fail('只能修改自己上传的文件', 403)
    d = request.get_json(silent=True) or {}
    project = a['project']
    if d.get('scope') in ('team', 'project'):
        if a['state'] == 'pending':
            return fail('待审核的成果附件通过审核后才能共享到全团队', 409)
        project = '' if d['scope'] == 'team' else store.project_id()
    vals = (str(d.get('folder', a['folder']))[:80].strip('/ '), str(d.get('tags', a['tags']))[:200], str(d.get('note', a['note']))[:500], project, aid)
    with store.project_scope('default'), store.tx() as db:
        changed = db.execute('UPDATE assets SET folder=?,tags=?,note=?,project=? WHERE id=? AND deleted=0 '
                             'AND (package_locked=0 OR project=?)', (*vals, project)).rowcount
        if not changed:
            return fail('交付包中的附件不能变更共享范围', 409)
    audit('asset.edit', f'asset:{aid}', {'folder': vals[0], 'tags': vals[1], 'scope': 'team' if project == '' else 'project'})
    return ok()


@bp.post('/api/assets/<int:aid>/delete')
@member_required()
def asset_delete(aid):
    a = get_asset(aid)
    if not a:
        return fail('文件不存在', 404)
    if not _can_manage_asset(a):
        return fail('只能删除自己上传的文件', 403)
    if a['task_id'] and not _is_admin():
        return fail('已作为成果提交的附件是审核证据，只有管理员可以删除', 403)
    with store.project_scope('default'), store.tx() as db:
        if not db.execute('UPDATE assets SET deleted=1 WHERE id=? AND deleted=0 AND package_locked=0', (aid,)).rowcount:
            return fail('交付包中的附件须保留版本记录', 409)
        if a['parent']:
            db.execute("UPDATE assets SET state='shared' WHERE id=? AND state='superseded' AND deleted=0", (a['parent'],))
        if not a['task_id'] and not db.execute('SELECT 1 FROM assets WHERE sha=? AND deleted=0', (a['sha'],)).fetchone():
            try:
                os.remove(_blob(a['sha']))
            except OSError:
                pass
    audit('asset.delete', f'asset:{aid}', {'name': a['name'], 'sha256': a['sha']})
    return ok()


@bp.post('/api/assets/<int:aid>/distribute')
@member_required()
def asset_distribute(aid):
    """定向分发: 把已共享或已审核通过的文件推送给指定成员, 记录签收。待审核的成果不能分发。"""
    a = get_asset(aid)
    if not a:
        return fail('文件不存在', 404)
    if not _can_manage_asset(a):
        return fail('只有上传者或管理员可以分发', 403)
    if a['state'] not in ('shared', 'approved'):
        return fail('只能分发已共享或审核通过的最新版本', 409)
    d = request.get_json(silent=True) or {}
    ids = {m['id'] for m in members()}
    targets = sorted(ids - {g.me['id']}) if d.get('all') else sorted({_int(x) for x in d.get('members') or []} & ids)
    if not targets:
        return fail('请选择接收成员')
    now, note = time.time(), str(d.get('note') or '')[:300]
    with store.project_scope('default'):
        for mid in targets:
            store.run('INSERT INTO asset_receipts(asset_id,member_id,sender,sent,read,note) VALUES(?,?,?,?,NULL,?) '
                      'ON CONFLICT(asset_id,member_id) DO UPDATE SET sender=excluded.sender,sent=excluded.sent,read=NULL,note=excluded.note',
                      (aid, mid, g.me['id'], now, note))
    audit('asset.distribute', f'asset:{aid}', {'name': a['name'], 'members': targets, 'note': note})
    store.event(g.me['id'], 'asset', f"分发资料 {a['name']} 给 {len(targets)} 人")
    return ok(sent=len(targets))


@bp.get('/api/assets/inbox')
@member_required()
def asset_inbox():
    pid = store.project_id()
    with store.project_scope('default'):
        rows = store.rows('SELECT r.*, a.name, a.size, a.project, a.deleted, a.state, m.name sender_name FROM asset_receipts r '
                          'JOIN assets a ON a.id=r.asset_id LEFT JOIN members m ON m.id=r.sender WHERE r.member_id=? ORDER BY r.sent DESC LIMIT 100',
                          (g.me['id'],))
    out = [r for r in rows if not r['deleted'] and r['project'] in ('', pid)]
    return ok(items=out, unread=sum(1 for r in out if not r['read']))


@bp.post('/api/assets/<int:aid>/ack')
@member_required()
def asset_ack(aid):
    if not get_asset(aid):
        return fail('文件不存在', 404)
    with store.project_scope('default'):
        n = store.row('SELECT 1 x FROM asset_receipts WHERE asset_id=? AND member_id=?', (aid, g.me['id']))
        if not n:
            return fail('没有分发给你的这份文件', 404)
        store.run('UPDATE asset_receipts SET read=COALESCE(read,?) WHERE asset_id=? AND member_id=?', (time.time(), aid, g.me['id']))
    audit('asset.ack', f'asset:{aid}', {})
    return ok()

