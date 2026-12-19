"""协同科研写作: 多人与智能体共同完成论文、开题报告、综述等成果。

AI 优先: 默认每章“AI 起草 · 人核改”——章节写作是原有任务表里的 Agent 任务, 由负责人的本地 Agent 领取、起草并推送
paper/p<论文>/sections/s<章节>/draft.md, 服务端写入正文(章节尚未被人改写时直接成为新版本, 否则作为建议), 负责人核改、审核人终审。
AI 做不了的才交给人(实地采集、受试者、审批、作者判断与最终确认)。负责人也可以改为人写 + AI 辅助或人工撰写。
质量规则: AI 不得编造数据和文献, 只能引用文献库中已核实的条目, 数值取自实际运行产生的结果文件, 缺少证据处写【待补：…】;
系统比对 AI 产出与原文、材料中的数字和引用, 有出入时标出提醒。

协作不打架: 每章唯一负责人(其他人提修改建议或批注), 编辑须持有短时租约锁, 保存时校验版本号, 同一章同时只跑
一个 AI 作业; 已提交审核或定稿的章节不能直接改写。分工沿用云端 AI 调度: AI 给出大纲与分工提案、按进度给出
调度提案, 由负责人确认每章写作方式与人选后才生效; 未配置模型时按技能与负载规则分配。"""
import difflib
import io
import json
import os
import re
import time

from flask import Blueprint, Response, g, request

import humans
import jobs
import llm
import store
from auth import fail, member_required, ok

bp = Blueprint('papers', __name__)

KINDS = {'paper': '期刊/会议论文', 'proposal': '开题报告/基金申请', 'review': '文献综述', 'report': '研究报告', 'thesis': '学位论文'}
MODES = {'human': '人工撰写', 'assist': '人写 · AI 辅助', 'ai': 'AI 起草 · 人核改'}
SEC_STATUS = {'todo': '待开始', 'writing': '撰写中', 'review': '待审核', 'rework': '退回修改', 'done': '已定稿'}
SUG_KINDS = {'draft': 'AI 起草', 'polish': 'AI 润色', 'review': 'AI 审读', 'revise': 'AI 按批注修订', 'edit': '成员修改建议', 'agent': 'Agent 草稿'}
REF_KINDS = {'article': 'J', 'inproceedings': 'C', 'conference': 'C', 'book': 'M', 'phdthesis': 'D', 'mastersthesis': 'D',
             'thesis': 'D', 'techreport': 'R', 'misc': 'EB/OL', 'online': 'EB/OL'}
CORE_WORDS = ('方法', '实验', '结果', '数据', '分析', '结论', '讨论', '研究问题', '研究内容', '技术路线', '创新',
              'method', 'experiment', 'result', 'data', 'analysis', 'conclusion', 'discussion')
DEFAULT_POLICY = {'draft': True, 'polish': True, 'review': True}
LOCK_SEC = 120          # 编辑租约: 编辑器每 45 秒续约, 关闭或失联 2 分钟后自动释放
STALL_SEC = 48 * 3600   # 撰写中超过 48 小时没有保存视为停滞, 进入调度检查
MAX_CONTENT = 200000
OPEN_SEC = ('todo', 'writing', 'rework')
CITE = re.compile(r'\[(@[^\[\]]+)\]')
CITE_KEY = re.compile(r'@([A-Za-z0-9_:.\-]+)')
PLACEHOLDER = re.compile(r'【待补[^】]*】|\[待补[^\]]*\]|\bTODO\b')
NUMBER = re.compile(r'(?<![A-Za-z_@])\d+(?:\.\d+)?%?')


# ---------- 通用 ----------

def _json(v, default):
    try:
        return json.loads(v) if v else default
    except ValueError:
        return default


def _int(v, default=None):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _names():
    return {m['id']: m['name'] for m in store.rows('SELECT id,name FROM members')}


def _is_admin():
    return g.me['role'] == 'admin'


def _active():
    import projects
    p = projects.current()
    return bool(p and p['state'] == 'active')


def words(text):
    """中文按字、英文按词计数。"""
    text = text or ''
    return len(re.findall(r'[\u4e00-\u9fff]', text)) + len(re.findall(r"[A-Za-z0-9]+(?:['\-][A-Za-z0-9]+)*", text))


def cite_keys(text):
    out = []
    for group in CITE.findall(text or ''):
        for k in CITE_KEY.findall(group):
            if k not in out:
                out.append(k)
    return out


def _numbers(text):
    return {n for n in NUMBER.findall(text or '') if len(n.rstrip('%')) > 1 or n.endswith('%')}


def is_core(title, brief=''):
    t = f'{title} {brief}'.lower()
    return any(w in t for w in CORE_WORDS)


def default_mode(pol):
    """AI 优先: 允许 AI 起草就默认 AI 起草 · 人核改。"""
    return 'ai' if pol.get('draft') else 'assist' if pol.get('polish') or pol.get('review') else 'human'


def policy(p):
    out = dict(DEFAULT_POLICY)
    out.update({k: bool(v) for k, v in _json(p['ai_policy'], {}).items() if k in DEFAULT_POLICY})
    return out


def _paper(pid):
    return store.row('SELECT * FROM papers WHERE id=?', (pid,))


def _section(sid):
    return store.row('SELECT * FROM paper_sections WHERE id=?', (sid,))


def _can_manage(p):
    return _is_admin() or p['created_by'] == g.me['id']


def _can_edit(p, s):
    return s['owner'] == g.me['id'] or _can_manage(p)


def _lock_live(s, now=None):
    return bool(s['lock_by'] and (s['lock_until'] or 0) > (now or time.time()))


def _members():
    return humans.members()


def _load(ms=None):
    """成员当前写作负担: 未定稿章节数与剩余目标字数, 加上人员任务待办。用于规则分配与 AI 调度。"""
    ms = ms if ms is not None else _members()
    out = {m['id']: {'sections': 0, 'words_left': 0, 'human': 0} for m in ms}
    for r in store.rows("SELECT s.owner, s.target_words, s.words FROM paper_sections s JOIN papers p ON p.id=s.paper_id "
                        "WHERE p.status='active' AND s.status IN ('todo','writing','rework','review')"):
        if r['owner'] in out:
            out[r['owner']]['sections'] += 1
            out[r['owner']]['words_left'] += max(0, (r['target_words'] or 0) - (r['words'] or 0))
    for mid, n in humans._load().items():
        if mid in out:
            out[mid]['human'] = n
    return out


def _score(load):
    return load['sections'] * 2 + load['human'] + load['words_left'] / 1500


def suggest_owner(title, brief='', ms=None, load=None, exclude=()):
    """规则分配(不调用模型): 技能词命中多者优先, 同分取写作负担最轻者; 审核人为另一位成员, 优先管理员。"""
    ms = [m for m in (ms if ms is not None else _members())]
    if not ms:
        return None, None, '团队还没有成员'
    load = load if load is not None else _load(ms)
    text = f'{title} {brief}'.lower()
    hits = {m['id']: sorted(w for w in humans._words(m['skills']) if w in text) for m in ms}
    pool = [m for m in ms if m['id'] not in exclude] or ms
    empty = {'sections': 0, 'words_left': 0, 'human': 0}
    best = min(pool, key=lambda m: (-len(hits[m['id']]), _score(load.get(m['id'], empty)), m['id']))
    others = [m for m in ms if m['id'] != best['id']]
    reviewer = min(others, key=lambda m: (m['role'] != 'admin', -len(hits[m['id']]), m['id'])) if others else None
    l = load.get(best['id'], empty)
    reason = (f"技能匹配「{'、'.join(hits[best['id']][:3])}」" if hits[best['id']] else '没有技能词命中，按写作负担分配') + \
        f"，在写章节 {l['sections']} 个"
    return best['id'], reviewer['id'] if reviewer else None, reason


# ---------- 视图 ----------

def _section_view(s, names, now=None, full=False):
    now = now or time.time()
    v = dict(s)
    v['deps'] = _json(s['deps'], [])
    v['materials'] = _json(s['materials'], [])
    v['owner_name'] = names.get(s['owner'], '未分配')
    v['reviewer_name'] = names.get(s['reviewer'], '管理员')
    v['mode_label'] = MODES.get(s['mode'], s['mode'])
    v['status_label'] = SEC_STATUS.get(s['status'], s['status'])
    live = _lock_live(s, now)
    v['lock'] = {'by': s['lock_by'], 'name': names.get(s['lock_by'], ''), 'until': s['lock_until'],
                 'mine': live and s['lock_by'] == g.me['id']} if live else None
    v['updated_by_name'] = names.get(s['updated_by'], '')
    v['overdue'] = bool(s['due_ts'] and s['due_ts'] < now and s['status'] != 'done')
    v['stalled'] = bool(s['status'] == 'writing' and now - (s['updated'] or now) > STALL_SEC)
    v['placeholders'] = len(PLACEHOLDER.findall(s['content'] or ''))
    v['cites'] = cite_keys(s['content'])
    if not full:
        v.pop('content', None)
    for k in ('lock_by', 'lock_until'):
        v.pop(k, None)
    return v


def _paper_view(p, names):
    v = dict(p)
    v.pop('proposal_claim', None)
    v['ai_policy'] = policy(p)
    v['proposal'] = _pending_proposal(p['proposal'])
    if p.get('plan_job'):
        job = store.row('SELECT state,created_at FROM jobs WHERE id=?', (p['plan_job'],))
        v['plan_state'] = ('failed' if job['state'] == 'running' and time.time() - job['created_at'] >= 960 else job['state']) if job else None
    v['review'] = _json(p['review'], None)
    v['kind_label'] = KINDS.get(p['kind'], p['kind'])
    v['created_by_name'] = names.get(p['created_by'], '')
    return v


def _pending_proposal(raw):
    p = _json(raw, None)
    return p if isinstance(p,dict) and (p.get('compact') or any(p.get(k) for k in ('sections','work','human_tasks','moves'))) else None


def _stats(secs):
    total = len(secs)
    done = sum(1 for s in secs if s['status'] == 'done')
    return {'sections': total, 'done': done, 'review': sum(1 for s in secs if s['status'] == 'review'),
            'words': sum(s['words'] or 0 for s in secs), 'target': sum(s['target_words'] or 0 for s in secs),
            'pct': round(done * 100 / total) if total else 0,
            'modes': {k: sum(1 for s in secs if s['mode'] == k) for k in MODES}}



def _insert_section(pid, title, brief, mode, core, owner, reviewer, reason, ord_, deps=None, target=0, due=None):
    now = time.time()
    return store.run('INSERT INTO paper_sections(paper_id,ord,title,brief,mode,core,owner,reviewer,deps,target_words,due_ts,reason,created,updated) '
                     'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                     (pid, ord_, title[:200], brief[:4000], mode, int(bool(core)), owner, reviewer, json.dumps(deps or []),
                      max(0, min(50000, _int(target, 0) or 0)), due, reason[:200], now, now))


def _get_paper_or_fail(pid):
    p = _paper(pid)
    if not p or p['status'] == 'deleted':
        return None, fail('论文不存在', 404)
    return p, None


def _writable_paper_or_fail(p):
    """Enforce consistent project active + paper non-archived guard across all paper write entry points."""
    if not p or p['status'] == 'deleted':
        return fail('论文不存在', 404)
    if not _active():
        return fail('当前项目已暂停或结束', 409, next_step='请先恢复项目为活跃状态后再操作')
    if p['status'] != 'active':
        return fail('论文已归档，当前为只读状态', 409, next_step='请在论文设置中取消归档恢复为活跃状态后再操作')
    return None



def _check_mode(p, mode, core, confirm):
    if mode not in MODES:
        return '写作方式无效'
    pol = policy(p)
    if mode == 'ai' and not pol['draft']:
        return '这篇论文的 AI 设置不允许 AI 起草正文'
    if mode == 'assist' and not (pol['polish'] or pol['review']):
        return '这篇论文的 AI 设置不允许 AI 辅助'
    return None

