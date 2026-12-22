"""第 08 段 B：网页 AI 执行。文档类任务由云端 AI 直接生成成果（Markdown），进入现有审核流程。
不读写代码仓库、不调用工具、不联网检索，只基于任务说明、验收标准和已上传资料。"""
import io
import json
import logging
import time

from flask import g

import jobs
import store
from auth import fail, member_required, ok

from .common import bp, _get, _json, _project_active

log = logging.getLogger(__name__)
HEADER = '> 由 AI 生成，请审核\n\n'
SYS = ('你是团队的 AI 助手，在网页里直接完成一项文档类任务（方案、报告、调研总结、文案）。'
       '只根据给出的任务说明、验收标准和资料写作，不要编造资料里没有的数据；不确定的地方用【待确认】标出。'
       '直接输出 Markdown 正文，不要解释你在做什么。')


def _refs(t):
    """任务关联的已上传文本资料（只取摘要，控制长度），按当前项目过滤避免跨项目串读。"""
    out = []
    pid = store.project_id()
    try:
        from .assets import _excerpt
        with store.project_scope('default'):
            rows = store.rows(
                "SELECT * FROM assets WHERE task_id=? AND deleted=0 AND project IN ('', ?) ORDER BY id DESC LIMIT 5",
                (t['id'], pid),
            )
        for r in rows:
            txt = _excerpt(dict(r), 3000)
            if txt:
                out.append({'文件': r['name'], '内容摘要': txt})
    except Exception:
        log.exception('Web AI references unavailable')
    return out


def _back_to_todo(tid, note):
    store.run("UPDATE human_tasks SET status='todo', updated=? WHERE id=? AND status='doing'", (time.time(), tid))
    store.event(None, 'human', note[:300])


def run(tid, member):
    import llm
    from .tasks import _record_submission, gate
    t = _get(tid)
    crit = _json(t['criteria'], [])
    user = json.dumps({'任务': t['title'], '说明': t.get('detail') or '', '验收标准': crit, '资料': _refs(t), **__import__('materials').context(12000)}, ensure_ascii=False)
    try:
        text = jobs.model_chat('web_ai', [{'role': 'system', 'content': SYS}, {'role': 'user', 'content': user}],
                               max_tokens=4000, timeout=180, total=300)
    except Exception as e:  # noqa: BLE001
        quota = '额度已用尽' in str(e) or getattr(e, 'status', 0) == 402
        log.exception('Web AI failed for task %s', tid)
        _back_to_todo(tid, f"网页 AI 未能完成「{t['title']}」：" + ('AI 额度已用完，请连接模型账户后重试' if quota else 'AI 暂时没有回应，请稍后重试'))
        return {'ok': False, 'reason_code': 'quota_exceeded' if quota else 'model_failed'}
    body = str(text or '').strip()
    if not body:
        _back_to_todo(tid, f"网页 AI 未返回有效内容，已退回「{t['title']}」")
        return {'ok': False, 'reason_code': 'empty_output'}
    full_md = HEADER + body
    note = full_md[:5800]
    asset_ids = []
    try:
        from .assets import store_upload
        a = store_upload(io.BytesIO(full_md.encode('utf-8')), f"AI成果-{t['id']}.md", 'project', 'AI成果', 'web_ai',
                         '由网页 AI 生成，请审核', task_id=t['id'], owner=member)
        if a and a.get('id'):
            asset_ids.append(a['id'])
    except Exception:
        log.exception('Web AI markdown artifact upload failed for task %s', tid)
    checks = [{'item': c, 'done': True, 'evidence': 'AI 初稿，待人工逐条核验'} for c in crit]
    result = gate(t, note, checks, asset_ids, draft_owner=member)
    sid, _ = _record_submission(dict(_get(tid)), member, note, asset_ids, checks, result, 'web_ai')
    __import__('funnel').record('first_web_ai_done')
    return {'ok': bool(result.get('passed')), 'submission_id': sid, 'assets': asset_ids, 'gate_passed': bool(result.get('passed'))}


@bp.post('/api/human/tasks/<int:tid>/web-ai')
@member_required()
def web_ai_start(tid):
    import model_account
    t = _get(tid)
    if not t:
        return fail('任务不存在', 404)
    if t['assignee'] != g.me['id'] and g.me['role'] != 'admin':
        return fail('只有负责人或管理员可以让 AI 完成这项任务', 403)
    if not _project_active():
        return fail('当前项目已暂停或结束', 409)
    if t['status'] not in ('todo', 'rework'):
        return fail('任务正在进行或已提交，不能再交给 AI', 409)
    if reason := model_account.problem():
        return model_account.refuse(reason)
    submitter = t['assignee'] or g.me['id']
    store.run(
        "UPDATE human_tasks SET status='doing', assignee=COALESCE(assignee,?), started=COALESCE(started,?), updated=? WHERE id=?",
        (submitter, time.time(), time.time(), tid),
    )
    jid = jobs.start('web_ai', run, tid, submitter)
    return ok(job_id=jid)
