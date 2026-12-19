"""人员任务的 Agent 代办通道：派发、自动代办、产物回传与取消。"""
import io
import json
import os
import re
import time
import zipfile

from flask import g, request

import store
from auth import fail, member_required, ok
from .assets import store_upload
from .audit import audit
from .common import (
    AGENT_BUNDLE, AGENT_STATES, bp,
    _get, _is_admin, _json, _project_active,
)
from .gates import _start_problem

def _cancel_linked_agent_task(db, linked_id, note='关联人员代办已取消'):
    if linked_id:
        db.execute('DELETE FROM task_leases WHERE task_id=?', (linked_id,))
        db.execute("UPDATE tasks SET status='cancelled',last_note=?,finished_at=?,blocked_at=NULL,"
                   "planned_start=NULL,planned_end=NULL,schedule_issue='',recovery_note='' WHERE id=? AND status!='done'",
                   (note, time.time(), linked_id))



# ---------- Agent 代办: 与人工上传并行的第二条提交通道 ----------

AGENT_GUIDE = ("这是一个分配给人的任务，负责人选择让本人的 Agent 代办。把全部成果写到 owns 目录，完成后系统自动上传到团队资料库"
               "{auto}。\n文档类成果：PPT 用 python-pptx、Word 用 python-docx、表格用 openpyxl 编写生成脚本（缺依赖时 pip install --user），"
               "用 run 执行脚本生成 .pptx/.docx/.xlsx，同时写一份 README.md 说明内容结构、素材来源和生成命令；不要伪造数据、引用或签字，"
               "缺少只有人能提供的素材时，在 README.md 中列出【待补：…】并照常完成其余部分。代码类成果：按验收标准实现并自测。")


def agent_dir(hid):
    return f'deliver/h{hid}/'


def _safe_owns(v, hid):
    out = []
    for p in (v if isinstance(v, list) else [])[:5]:
        p = str(p).replace('\\', '/').strip().lstrip('/')
        if p and '..' not in p.split('/') and ':' not in p and len(p) <= 200:
            out.append(p)
    return out or [agent_dir(hid)]


@bp.post('/api/human/tasks/<int:tid>/agent')
@member_required()
def human_agent(tid):
    """负责人(或管理员)把人员任务交给负责人的 Agent 代办。人工提交通道照常可用: 两边并行, 先审先得, 人工成果优先。
    auto_submit=true 时 Agent 完成后自动提交审核(没有待审成果时); 否则成果作为候选附件, 由人一键采用。cancel=true 取消代办。"""
    if not _project_active():
        return fail('当前项目已暂停或结束', 409)
    t = _get(tid)
    if not t:
        return fail('任务不存在', 404)
    if t['assignee'] != g.me['id'] and not _is_admin():
        return fail('只有负责人或管理员可以安排 Agent 代办', 403)
    d = request.get_json(silent=True) or {}
    linked = store.row('SELECT * FROM tasks WHERE id=?', (t['agent_task'],)) if t.get('agent_task') else None
    if d.get('cancel'):
        with store.tx() as db:
            current = db.execute('SELECT assignee,agent_task,agent_state FROM human_tasks WHERE id=?', (tid,)).fetchone()
            if current['assignee'] != g.me['id'] and not _is_admin():
                return fail('只有负责人或管理员可以安排 Agent 代办', 403)
            if current['agent_state'] != 'running' or current['agent_task'] != t['agent_task']:
                return fail('没有进行中的 Agent 代办', 409)
            _cancel_linked_agent_task(db, current['agent_task'])
            db.execute("UPDATE human_tasks SET agent_state='cancelled',agent_note=?,updated=? WHERE id=?",
                       ('负责人取消了代办', time.time(), tid))
        audit('task.agent_cancel', f'task:{tid}', {'agent_task': t['agent_task']})
        return ok(agent_state='cancelled')
    try:
        return ok(**queue_agent(t,d,g.me['id'],linked))
    except ValueError as e:
        return fail(str(e),409)


def queue_agent(t,d,actor,linked=None):
    tid=t['id']
    if t['status'] in ('approved', 'rejected', 'cancelled'):
        raise ValueError('任务已结束')
    if t.get('gate') or t.get('execution_mode')=='human':
        raise ValueError('前置事项须由负责人本人确认并提交')
    if problem := _start_problem(t):
        raise ValueError(problem)
    if t['source'] == 'paper':
        import paper_work
        if reason := paper_work.human_reason(t['title'], t['detail']):
            raise ValueError(reason)
    if linked and linked['status'] != 'done' and t.get('agent_state') == 'running':
        raise ValueError(f"Agent 已在代办（任务 #{linked['id']}），可以等待结果或先取消")
    crit = _json(t['criteria'], [])
    auto = bool(d.get('auto_submit'))
    extra = str(d.get('note') or '').strip()[:1500]
    owns = _safe_owns(d.get('owns'), tid)
    detail = (f"【人员任务 #{tid} · Agent 代办】{t['title']}\n{t['detail'] or ''}\n交付物：{t['deliverable'] or '见验收标准'}\n"
              + (f"负责人补充说明：{extra}\n" if extra else '')
              + AGENT_GUIDE.replace('{auto}', '并自动提交审核' if auto else '，由负责人核对后采用'))
    accept = '；'.join(crit) + ('；' if crit else '') + f"成果文件写在 {'、'.join(owns)}"
    now = time.time()
    with store.tx() as db:
        cur = dict(db.execute('SELECT * FROM human_tasks WHERE id=?', (tid,)).fetchone())
        if any(cur[k] != t[k] for k in ('status', 'agent_task', 'agent_state', 'assignee', 'criteria')):
            raise ValueError('任务状态已变化，请刷新')
        if problem := _start_problem(cur, db):
            raise ValueError(problem)
        aid = db.execute('INSERT INTO tasks(title,detail,assignee,priority,est_min,deps,owns,accept,created_at,review_required) VALUES(?,?,?,?,?,?,?,?,?,?)',
                         (f"[人员任务·Agent代办] {t['title'][:80]}", detail[:4000], t['assignee'], t['priority'],
                          max(10, min(240, (t.get('est_min') or 0) // 3 or 45)), '[]', json.dumps(owns, ensure_ascii=False), accept[:2000], now, int(d.get('independent_review', False)))).lastrowid
        db.execute("UPDATE human_tasks SET agent_task=?,agent_auto=?,agent_state='running',agent_assets='[]',agent_note=?,updated=? WHERE id=?",
                   (aid, int(auto), extra[:300], now, tid))
    audit('task.agent', f'task:{tid}', {'agent_task': aid, 'auto_submit': auto, 'owns': owns}, actor)
    store.event(actor, 'human', f"人员任务「{t['title']}」交给 Agent 代办（任务 #{aid}）" + ('，完成后自动提交审核' if auto else '，成果作为候选附件') + '；人工上传照常可用')
    return dict(agent_task=aid, owns=owns)



DIGITAL_ACTION = re.compile(r'起草|撰写|写作|润色|排版|整理|汇总|制表|生成|制作|绘制|编写|开发|复现|分析|转换|校对|检索|清洗|统计|可视化|补充|计算|建模|脚本|代码|文档|表格|报告|slides?|draft|format|summari[sz]e',re.I)
HUMAN_ACTION = re.compile(r'手工|必须本人|人工完成|签名|签字|扫描件|原件|盖章|授权书|采购|付款|报销|现场|实地|访谈|受试|招募|线下|选题备案|问卷发放|湿实验',re.I)
_AGENT_PLACEHOLDER_RE = re.compile(r'【待补[^】]*】|\[待补[^\]]*\]')


def auto_delegate():
    """Claim ready digital work once. Authentic human requests and gates remain human."""
    if not _project_active() or not store.conf().get('relay_url'):
        return []
    from paper_work import human_reason
    queued=[]
    for t in store.rows("SELECT * FROM human_tasks WHERE status='todo' AND started IS NULL AND gate='' "
                        "AND agent_task IS NULL AND execution_mode!='human' AND source IN ('manual','ai','paper') ORDER BY priority,id"):
        if len(queued)>=8:break
        text=f"{t['title']} {t['detail']}"
        if HUMAN_ACTION.search(text) or human_reason(t['title'],t['detail']):
            continue
        if not DIGITAL_ACTION.search(text):
            continue
        try:
            queued.append(queue_agent(t,{'auto_submit':True,'independent_review':True},t['created_by'])['agent_task'])
        except ValueError:
            continue
    return queued


def on_agent_done(agent_tid, files):
    from .tasks import _record_submission, gate
    """代办的 Agent 任务完成: 收集 owns 目录下的产出上传到资料库, 挂到人员任务上;
    选了自动提交且当前没有待审成果时直接提交审核, 否则留作候选, 人工提交的成果不受影响。"""
    h = store.row("SELECT * FROM human_tasks WHERE agent_task=?", (agent_tid,))
    if not h or h.get('agent_state') in ('cancelled', 'failed'):
        return None
    at = store.row('SELECT last_note,assignee,review_required,review_result FROM tasks WHERE id=?', (agent_tid,)) or {}
    independent = _json(at.get('review_result'), {}) if at.get('review_required') else {}
    now = time.time()
    if not files:
        store.run("UPDATE human_tasks SET agent_state='failed',agent_note=?,updated=? WHERE id=?",
                  ('Agent 完成了任务但目录里没有成果文件', now, h['id']))
        store.event(None, 'human', f"人员任务「{h['title']}」的 Agent 代办没有产出文件，请人工处理")
        return []
    # Preserve the original executor of the delegated Agent task so candidate artifacts & audit
    # never misattribute work after human-task reassignment.
    executor = at.get('assignee') if at.get('assignee') is not None else h['assignee']
    owner = executor
    folder, note = f"成果/#{h['id']}/Agent", f"人员任务 #{h['id']} 的 Agent 代办成果（Agent 任务 #{agent_tid}）"
    uploads = []
    if len(files) > AGENT_BUNDLE:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
            for f in files:
                entry = zipfile.ZipInfo(f['path'])
                z.writestr(entry, bytes(f['content']), compress_type=zipfile.ZIP_DEFLATED)
        buf.seek(0)
        uploads.append((f"h{h['id']}-agent-result.zip", buf, note))
    else:
        uploads = [(f['path'].rsplit('/', 1)[-1], io.BytesIO(bytes(f['content'])), f"{note} · {f['path']}"[:500]) for f in files]
    ids = []
    for name, fh, asset_note in uploads:
        try:
            ids.append(store_upload(fh, name, 'project', folder, 'agent', asset_note, task_id=h['id'],
                                    owner=owner, idempotent=True)['id'])
        except (ValueError, PermissionError) as e:
            store.run("UPDATE human_tasks SET agent_state='failed',agent_note=?,updated=? WHERE id=?", (str(e)[:300], now, h['id']))
            return ids
    # Scan Agent markdown/text outputs for unresolved 【待补：...】 so nothing is silently dropped
    unresolved_ph = []
    for f in files:
        if str(f.get('path') or '').lower().endswith(('.md', '.txt')):
            body = bytes(f.get('content') or b'').decode('utf-8', 'replace')
            for m in _AGENT_PLACEHOLDER_RE.findall(body):
                item = m.strip('【】[]').split('：', 1)[-1].split(':', 1)[-1].strip()
                if item and item not in unresolved_ph:
                    unresolved_ph.append(item[:80])
    summary = (at.get('last_note') or '').strip()
    if unresolved_ph:
        ph_note = '存在待人工补充项：' + '；'.join(unresolved_ph[:5])
        summary = (summary + ' | ' + ph_note) if summary else ph_note
    with store.tx() as db:
        current = db.execute('SELECT agent_task,agent_state FROM human_tasks WHERE id=?', (h['id'],)).fetchone()
        if not current or current['agent_task'] != agent_tid or current['agent_state'] == 'cancelled':
            return None
        db.execute("UPDATE human_tasks SET agent_state='done',agent_assets=?,agent_note=?,updated=? WHERE id=?",
                   (json.dumps(ids), summary[:300], now, h['id']))
    audit('task.agent_result', f"task:{h['id']}", {'agent_task': agent_tid, 'assets': ids, 'files': [f['path'] for f in files][:30], 'placeholders': unresolved_ph[:8]}, owner)
    __import__('funnel').record('first_web_ai_done')   # 第 16 段：第一次网页 AI 完成
    h = _get(h['id'])
    submitted = False
    if h['agent_auto'] and not unresolved_ph and h['status'] in ('todo', 'doing', 'rework') and h['assignee'] == executor:
        crit = _json(h['criteria'], [])
        text = f"Agent 代办成果（Agent 任务 #{agent_tid}）。{summary or '按验收标准生成，详见附件与 README。'}"
        evidence = {x['index']:x for x in independent.get('checks',[]) if x['verdict']=='pass'} if independent.get('criteria') == crit else {}
        checks = [{'item': c, 'done': i in evidence, 'evidence': '：'.join((evidence[i]['path'],evidence[i]['evidence'])) if i in evidence else ''}
                  for i,c in enumerate(crit)] if independent else [
                  {'item': c, 'done': True, 'evidence': '旧版执行器提交，待审核人逐项核对'} for c in crit]
        result = gate(h, text if len(text) >= 10 else text + '，详见附件', checks, ids)
        if result['passed']:
            try:
                _record_submission(h, owner, text, ids, checks, result, 'agent',
                                   independent if independent.get('verdict')=='pass' and h['execution_mode']=='auto' else None)
                submitted = True
            except ValueError:
                pass
    if not submitted:
        store.event(owner, 'human', f"人员任务「{h['title']}」的 Agent 代办成果已上传（{len(ids)} 个文件），可在任务中一键采用提交，或继续人工上传")
    return ids

