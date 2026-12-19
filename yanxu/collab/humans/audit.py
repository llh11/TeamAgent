"""团队审计链：串联哈希防篡改日志与查询接口。"""
import hashlib
import json
import time

from flask import g, has_request_context, request

import store
from auth import member_required, ok
from .common import bp, _int, _json

def _digest(prev, ts, project, actor, kind, target, detail):
    raw = json.dumps([prev, ts, project, actor, kind, target, detail], ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def audit(kind, target, detail=None, actor=None):
    """写一条审计记录。调用方不能持有同一数据库的写事务(团队库与默认项目是同一个文件)。"""
    if actor is None and has_request_context() and getattr(g, 'me', None):
        actor = g.me['id']
    pid = store.project_id()
    body = json.dumps(detail or {}, ensure_ascii=False, sort_keys=True)[:4000]
    with store.project_scope('default'):
        with store.tx() as db:
            last = db.execute('SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1').fetchone()
            prev = last['hash'] if last else ''
            ts = round(time.time(), 3)
            db.execute('INSERT INTO audit_log(ts,project,actor,kind,target,detail,prev,hash) VALUES(?,?,?,?,?,?,?,?)',
                       (ts, pid, actor, kind, target, body, prev, _digest(prev, ts, pid, actor, kind, target, body)))


def verify_chain():
    with store.project_scope('default'):
        rows = store.rows('SELECT * FROM audit_log ORDER BY id')
    prev = ''
    for r in rows:
        if r['prev'] != prev or _digest(r['prev'], r['ts'], r['project'], r['actor'], r['kind'], r['target'], r['detail']) != r['hash']:
            return {'ok': False, 'count': len(rows), 'broken_at': r['id']}
        prev = r['hash']
    return {'ok': True, 'count': len(rows), 'broken_at': None}


def audit_entries(target=None, limit=200):
    pid = store.project_id()
    sql, args = 'SELECT * FROM audit_log WHERE project IN (?,?)', [pid, '']
    if target:
        sql += ' AND target=?'
        args.append(target)
    with store.project_scope('default'):
        out = store.rows(sql + ' ORDER BY id DESC LIMIT ?', args + [limit])
        names = {m['id']: m['name'] for m in store.rows('SELECT id,name FROM members')}
    for e in out:
        e['detail'] = _json(e['detail'], {})
        e['actor_name'] = names.get(e['actor'], '云端AI' if e['actor'] is None else '已移除成员')
    return out



@bp.get('/api/human/audit')
@member_required()
def human_audit():
    return ok(entries=audit_entries(request.args.get('target') or None, min(500, _int(request.args.get('limit'), 200))),
              chain=verify_chain())
