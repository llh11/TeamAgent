"""人员协同: 云端 AI 拆解需要由人完成的工作并按技能分配, 成员执行后提交成果, 审核人按验收标准终审。

结果可控: 每个任务必须有可核对的验收标准; 提交时逐条自检、附件数达标才能进入审核(确定性门槛);
AI 预审只给出逐条意见供参考, 结论以审核人为准; 审核人不能审核自己提交的成果。
资产统一: 附件进入团队资料库(按内容 SHA-256 去重), 可设为项目内或全团队共享, 支持新版本与定向分发签收。
审计: 关键操作写入团队审计链, 每条记录串联上一条的哈希, 用于发现记录被改动(不是第三方签名)。
人员任务与 Agent 任务分表保存, Agent 执行器不会领取人员任务。"""
import hashlib
import json
import mimetypes
import os
import re
import tempfile
import time
import zipfile

from flask import Blueprint, g, has_request_context, request, send_file

import jobs
import llm
import store
from auth import fail, member_required, ok

bp = Blueprint('humans', __name__)
STATUSES = {'todo': '待开始', 'doing': '进行中', 'submitted': '待审核', 'rework': '退回修改',
            'approved': '已通过', 'rejected': '已驳回', 'cancelled': '已取消'}
OPEN = ('todo', 'doing', 'submitted', 'rework')
AGENT_STATES = {'running': 'Agent 执行中', 'done': 'Agent 成果已上传', 'failed': 'Agent 未产出成果', 'cancelled': 'Agent 代办已取消'}
AGENT_BUNDLE = 6   # Agent 产出超过这么多个文件时打包成一个 zip 上传
MAX_FILE = 50 * 1024 * 1024
QUOTA_MB = 2048
MAX_CRITERIA = 8
TEXT_EXT = {'.txt', '.md', '.csv', '.json', '.yaml', '.yml', '.xml', '.html', '.htm', '.py', '.js', '.ts', '.css',
            '.sql', '.log', '.ini', '.toml'}
INLINE_MIME = {'image/png', 'image/jpeg', 'image/gif', 'image/webp'}  # SVG/HTML 一律下载, 不在本站内联渲染


# ---------- 通用 ----------

def _json(v, default):
    if isinstance(v, (list, dict)):
        return v
    try:
        return json.loads(v) if v else default
    except (TypeError, ValueError):
        return default


def _int(v, default=None):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _is_admin():
    return g.me['role'] == 'admin'


def _project_active():
    import projects
    p = projects.current()
    return bool(p and p['state'] == 'active')


def members():
    return store.rows("SELECT id,name,role,skills,COALESCE(ai_experience,'') AS ai_experience,COALESCE(ai_endpoint,'') AS ai_endpoint FROM members WHERE role IN ('admin','member') ORDER BY id")


def _criteria(v):
    if isinstance(v, str):
        v = v.splitlines()
    if not isinstance(v, list):
        return []
    out = [re.sub(r'^\s*(?:[-*•]|\d+[.、)])\s*', '', str(x)).strip()[:200] for x in v]
    return [x for x in out if x][:MAX_CRITERIA]



# ---------- 按技能分配 ----------

def _words(s):
    return {w.lower() for w in re.split(r'[\s,，、;；/|+()（）]+', s or '') if len(w) >= 2}


def _load():
    out = {}
    for r in store.rows(f"SELECT assignee, COUNT(*) n FROM human_tasks WHERE status IN {OPEN} GROUP BY assignee"):
        out[r['assignee']] = r['n']
    return out


def _review_load():
    return {r['reviewer']: r['n'] for r in store.rows("SELECT reviewer, COUNT(*) n FROM human_tasks WHERE status='submitted' GROUP BY reviewer")}


def suggest(title, detail='', role='', ms=None, load=None):
    """规则分配(无模型成本): 综合领域知识经验与使用AI经验命中最多者优先, 同分取当前人员待办最少者; 审核人取另一位成员, 管理员优先。"""
    ms = ms if ms is not None else members()
    if not ms:
        return None, None, '团队还没有成员'
    load = load if load is not None else _load()
    text = f'{role} {title} {detail}'.lower()
    skill_hits = {m['id']: sorted(w for w in _words(m.get('skills')) if w in text) for m in ms}
    ai_hits = {m['id']: sorted(w for w in _words(m.get('ai_experience')) if w in text) for m in ms}
    hits = {m['id']: sorted(set(skill_hits[m['id']]) | set(ai_hits[m['id']])) for m in ms}
    best = min(ms, key=lambda m: (-(len(skill_hits[m['id']]) * 2 + len(ai_hits[m['id']])), load.get(m['id'], 0), m['id']))
    reviewers = [m for m in ms if m['id'] != best['id']]
    rload = _review_load()
    reviewer = min(reviewers, key=lambda m: (m['role'] != 'admin', -len(hits[m['id']]), rload.get(m['id'], 0), m['id'])) if reviewers else None
    parts = []
    if skill_hits[best['id']]:
        parts.append(f"擅长知识「{'、'.join(skill_hits[best['id']][:3])}」")
    if ai_hits[best['id']]:
        parts.append(f"AI 经验「{'、'.join(ai_hits[best['id']][:2])}」")
    reason = ('匹配' + '、'.join(parts) if parts else '没有技能词命中，按负载分配') + f"，当前人员待办 {load.get(best['id'], 0)} 项"
    return best['id'], reviewer['id'] if reviewer else None, reason



def _names():
    return {m['id']: m['name'] for m in store.rows('SELECT id,name FROM members')}


def _can_review(t, submitter):
    me = g.me['id']
    if me == submitter:
        # 只有一名成员的团队无法回避, 允许管理员自审并在审计里标明
        return _is_admin() and len(members()) == 1
    return me == t['reviewer'] or _is_admin()


def _get(tid):
    return store.row('SELECT * FROM human_tasks WHERE id=?', (tid,))


