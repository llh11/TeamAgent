"""Central Decision Hub (判断中枢): deterministic + AI-assisted task triage,
plan sanitization for weak/diverse models, and multi-factor assignee scoring.

Keeps core project orchestration reliable regardless of LLM tier:
  1. sanitize_plan(): cleans benign LLM formatting quirks (string vs list,
     leading './', backslashes, self-deps, stray missing deps) before validation.
  2. score_assignee(): scores online members by load, skill match, continuity
     (upstream ownership), and recent reliability (fewer blocked tasks).
"""
import re


def _clean_rel(path):
    s = str(path or '').strip().replace('\\', '/')
    while s.startswith('./'):
        s = s[2:]
    return s


def sanitize_plan(plan):
    """Normalize benign weak-model output quirks without weakening security checks
    (e.g. '..' or absolute paths are preserved so validate_plan_paths still rejects them)."""
    if not isinstance(plan, dict):
        return plan
    tasks = plan.get('tasks')
    if not isinstance(tasks, list):
        return plan
    cleaned = []
    known_keys = set()
    for idx, raw in enumerate(tasks):
        if not isinstance(raw, dict):
            continue
        t = dict(raw)
        key = str(t.get('key') or f't{idx + 1}').strip()
        t['key'] = key
        known_keys.add(key)
        t['title'] = str(t.get('title') or f'任务 {idx + 1}').strip()[:120]
        if isinstance(t.get('owns'), str):
            t['owns'] = [x.strip() for x in re.split(r'[,，\n]+', t['owns']) if x.strip()]
        if isinstance(t.get('owns'), list):
            t['owns'] = [_clean_rel(p) for p in t['owns'] if str(p or '').strip()]
        if isinstance(t.get('deps'), str):
            t['deps'] = [x.strip() for x in re.split(r'[,，\s]+', t['deps']) if x.strip()]
        if isinstance(t.get('hard_deps'), str):
            t['hard_deps'] = [x.strip() for x in re.split(r'[,，\s]+', t['hard_deps']) if x.strip()]
        cleaned.append(t)
    # Remove self-dependencies and unknown keys emitted by weaker models
    for t in cleaned:
        deps = [str(d).strip() for d in (t.get('deps') or []) if str(d).strip() in known_keys and str(d).strip() != t['key']]
        t['deps'] = list(dict.fromkeys(deps))
        if isinstance(t.get('hard_deps'), list):
            t['hard_deps'] = [str(d).strip() for d in t['hard_deps'] if str(d).strip() in t['deps']]
    out = dict(plan)
    out['tasks'] = cleaned
    return out


def _skill_tokens(text):
    return set(re.findall(r'[a-zA-Z0-9_+#.-]{2,}|[\u4e00-\u9fff]{2,}', str(text or '').lower()))


def score_assignee(member, task, load_map, upstream_owners=None, recent_blocks=None):
    """Lower score is better. Balances:
      - current effective load (minutes)
      - domain skill & AI-experience keyword overlap with task title/skill/detail
      - continuity bonus if member owns the immediate upstream task
      - reliability penalty if member has multiple currently blocked tasks
    """
    mid = member['id']
    base_load = float(load_map.get(mid, 0.0))
    need = _skill_tokens(f"{task.get('skill', '')} {task.get('title', '')} {(task.get('detail') or '')[:160]}")
    have_skill = _skill_tokens(member.get('skills', ''))
    have_ai = _skill_tokens(member.get('ai_experience', ''))
    skill_hits = len(need & have_skill)
    ai_hits = len(need & have_ai)
    total_hits = skill_hits + ai_hits
    continuity = -12.0 if (upstream_owners and mid in upstream_owners) else 0.0
    block_penalty = 15.0 * int((recent_blocks or {}).get(mid, 0))
    return (round(base_load - skill_hits * 9.0 - ai_hits * 5.0 + continuity + block_penalty, 2), -total_hits, mid)


def explain_match(member, task):
    """Return a concise explanation of why a member fits a task based on domain & AI experience."""
    if not member:
        return ''
    need = _skill_tokens(f"{task.get('skill', '')} {task.get('title', '')} {(task.get('detail') or '')[:160]}")
    skill_hits = sorted(need & _skill_tokens(member.get('skills', '')))[:3]
    ai_hits = sorted(need & _skill_tokens(member.get('ai_experience', '')))[:2]
    parts = []
    if skill_hits:
        parts.append(f"擅长知识「{'、'.join(skill_hits)}」")
    if ai_hits:
        parts.append(f"AI 经验「{'、'.join(ai_hits)}」")
    if member.get('ai_endpoint'):
        parts.append(f"常用工具 {member['ai_endpoint']}")
    if parts:
        return '匹配' + '，'.join(parts)
    if member.get('skills'):
        return f"结合专业方向（{str(member['skills'])[:28]}）与团队负载分配"
    return '按当前成员负载与连续性均衡分配'
