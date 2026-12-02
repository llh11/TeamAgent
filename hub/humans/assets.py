"""团队资料库：内容寻址去重、版本管理、配额控制与定向分发签收。"""
import hashlib
import mimetypes
import os
import re
import tempfile
import time

from flask import g, request, send_file

import store
from auth import fail, member_required, ok
from .audit import audit
from .common import (
    INLINE_MIME, MAX_FILE, QUOTA_MB, TEXT_EXT, bp,
    _int, _is_admin, _json, _names, _project_active, members,
)

def _asset_dir():
    return os.path.join(os.path.dirname(store.database_path()), 'assets')


def _blob(sha):
    return os.path.join(_asset_dir(), sha[:2], sha)


def _visible(a, pid=None):
    return a and not a['deleted'] and a['project'] in ('', pid or store.project_id())


def get_asset(aid):
    pid = store.project_id()
    with store.project_scope('default'):
        a = store.row('SELECT * FROM assets WHERE id=?', (aid,))
    return a if _visible(a, pid) else None


def _asset_view(a, names):
    a = dict(a)
    a['owner_name'] = names.get(a['owner'], '已移除成员')
    a['scope'] = 'team' if a['project'] == '' else 'project'
    a['previewable'] = a['mime'] in INLINE_MIME or os.path.splitext(a['name'])[1].lower() in TEXT_EXT
    return a


def _quota_used(db=None):
    sql = 'SELECT SUM(size) n FROM (SELECT sha, MAX(size) size FROM assets WHERE deleted=0 GROUP BY sha) AS unique_blobs'
    r = store.row(sql) if db is None else db.execute(sql).fetchone()
    return (r and r['n']) or 0


def _safe_name(name):
    name = os.path.basename(str(name or '').replace('\\', '/')).strip()
    name = re.sub(r'[\x00-\x1f<>:"|?*]', '_', name)[:120]
    return name or 'file'


def store_upload(fh, name, scope, folder, tags, note, replace=None, task_id=None, owner=None, *, idempotent=False):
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
            with store.tx() as db:
                if idempotent:
                    existing = db.execute('SELECT * FROM assets WHERE project=? AND task_id=? AND folder=? AND '
                                          'name=? AND sha=? AND tags=? AND note=? AND deleted=0 ORDER BY id LIMIT 1',
                                          (pid, task_id, folder, name, sha, tags, note)).fetchone()
                    if existing:
                        return dict(existing)
                fresh = not db.execute('SELECT 1 FROM assets WHERE sha=? AND deleted=0', (sha,)).fetchone()
                if fresh and _quota_used(db) + size > quota:
                    raise ValueError('团队资料库空间已满，请清理旧文件或联系管理员调整配额')
                version, parent = 1, None
                if replace:
                    old = db.execute('SELECT * FROM assets WHERE id=?', (replace,)).fetchone()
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
                if not os.path.exists(dest):
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    os.replace(tmp, dest)
                mime = mimetypes.guess_type(name)[0] or 'application/octet-stream'
                aid = db.execute('INSERT INTO assets(name,sha,size,mime,project,folder,tags,note,owner,task_id,state,version,parent,created) '
                                'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                                (name, sha, size, mime, '' if scope == 'team' else pid, str(folder or '')[:80].strip('/ '),
                                 str(tags or '')[:200], str(note or '')[:500], owner if owner is not None else g.me['id'], task_id, 'shared',
                                 version, parent, time.time())).lastrowid
                if parent:
                    db.execute("UPDATE assets SET state='superseded' WHERE id=?", (parent,))
                row = dict(db.execute('SELECT * FROM assets WHERE id=?', (aid,)).fetchone())
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    audit('asset.upload', f'asset:{aid}', {'name': name, 'sha256': sha, 'size': size, 'version': version, 'parent': parent, 'scope': scope})
    return row


@bp.get('/api/assets')
@member_required()
def assets_list():
    pid = store.project_id()
    q = (request.args.get('q') or '').strip().lower()
    folder = request.args.get('folder')
    with store.project_scope('default'):
        rows = store.rows("SELECT * FROM assets WHERE deleted=0 AND project IN ('',?) ORDER BY id DESC", (pid,))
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
        if folder is not None and folder != '' and a['folder'] != folder:
            continue
        if q and q not in f"{a['name']} {a['tags']} {a['note']} {a['folder']}".lower():
            continue
        v = _asset_view(a, names)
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


@bp.get('/api/assets/<int:aid>/file')
@member_required()
def asset_file(aid):
    a = get_asset(aid)
    if not a or not os.path.exists(_blob(a['sha'])):
        return fail('文件不存在', 404)
    inline = request.args.get('inline') == '1' and a['mime'] in INLINE_MIME
    with store.project_scope('default'):
        store.run('UPDATE assets SET downloads=downloads+1 WHERE id=?', (aid,))
        store.run('UPDATE asset_receipts SET read=COALESCE(read,?) WHERE asset_id=? AND member_id=?', (time.time(), aid, g.me['id']))
    if not inline:
        audit('asset.download', f'asset:{aid}', {'name': a['name']})
    resp = send_file(_blob(a['sha']), mimetype=a['mime'] if inline else 'application/octet-stream',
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
    return ok(text=_excerpt(a, 60000), truncated=a['size'] > 60000)


def _excerpt(a, limit):
    try:
        with open(_blob(a['sha']), 'rb') as fh:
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

