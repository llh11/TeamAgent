"""第 33 步：人和智能体同一候选池派任务。

打分是纯函数（score / recommend），不依赖模型；权重从团队设置 candidate_weights 读取，有默认值。
只给出“推荐执行者 + 理由 + 备选”，不落库；管理员确认后走现有改派接口，
owns 不重叠、依赖、租约与 task_lifecycle 规则保持不变。
"""
import json
import re

import store
from auth import member_required, ok
from flask import Blueprint

bp = Blueprint("candidates", __name__)

DEFAULT_WEIGHTS = {"skill": 0.5, "cost": 0.15, "load": 0.25, "online": 0.1}
HUMAN_ONLY = re.compile(r"审核|验收|评审|对外|沟通|客户|签字|面试|谈判|仅人工")
LOAD_CAP = 480.0   # 分钟：负载达到这个值视为满载


def weights():
    w = dict(DEFAULT_WEIGHTS)
    try:
        custom = store.read_project_setting("candidate_weights", {}) or {}
    except Exception:
        custom = {}
    for k, v in custom.items():
        if k in w and isinstance(v, (int, float)) and v >= 0:
            w[k] = float(v)
    total = sum(w.values()) or 1.0
    return {k: v / total for k, v in w.items()}


def _tokens(text):
    return {t.lower() for t in re.findall(r"[A-Za-z][A-Za-z0-9+#.]*|[一-鿿]{2,}", str(text or ""))}


def human_only(task):
    if task.get("human_only") or task.get("kind") == "human":
        return True
    return bool(HUMAN_ONLY.search(f"{task.get('title', '')} {task.get('skill', '')}"))


def skip_reason(task, cand):
    """不参与打分的原因；可参与时返回空串。"""
    if cand["type"] == "agent":
        if human_only(task):
            return "需要人工判断，不派给智能体"
        if cand.get("status") == "paused":
            return "智能体已暂停"
        if not cand.get("online"):
            return "智能体离线"
        if cand.get("quota_cny", 0) > 0 and cand.get("quota_left", 0) < cand.get("est_cost", 0):
            return "智能体额度不足"
    elif not cand.get("online") and cand.get("offline_long"):
        return "长期离线"
    return ""


def score(task, cand, w):
    """返回 (分数 0–1, 匹配到的能力)。"""
    want = _tokens(f"{task.get('title', '')} {task.get('skill', '')} {' '.join(task.get('owns') or [])}")
    have = _tokens(" ".join(cand.get("tags") or []) + " " + str(cand.get("skills") or ""))
    shown = {}
    for t in re.findall(r"[A-Za-z][A-Za-z0-9+#.]*|[一-鿿]{2,}", " ".join(cand.get("tags") or []) + " " + str(cand.get("skills") or "")):
        shown.setdefault(t.lower(), t)   # 展示时保留原始大小写
    hit = sorted(shown.get(t, t) for t in want & have)
    skill = len(hit) / max(1, min(len(want), 4))
    load = 1.0 - min(cand.get("load", 0.0), LOAD_CAP) / LOAD_CAP
    cost = 1.0 if cand["type"] == "agent" else 0.6   # 智能体单位成本低于人工时
    online = 1.0 if cand.get("online") else 0.0
    s = w["skill"] * min(skill, 1.0) + w["load"] * load + w["cost"] * cost + w["online"] * online
    return round(s, 4), hit


def _reason(cand, hit):
    parts = [f"能力匹配「{'、'.join(hit[:3])}」" if hit else "能力无直接匹配",
             f"当前负载 {cand.get('load', 0):.0f} 分钟", "在线" if cand.get("online") else "离线"]
    return f"{cand['label']}：" + "，".join(parts)


def recommend(task, cands, w=None):
    w = w or weights()
    ranked, skipped = [], []
    for c in cands:
        why = skip_reason(task, c)
        if why:
            skipped.append({"id": c["id"], "label": c["label"], "reason": why})
            continue
        s, hit = score(task, c, w)
        ranked.append((s, c, hit))
    ranked.sort(key=lambda x: (-x[0], x[1]["type"] != "human", x[1]["id"]))
    if not ranked:
        return {"task": task["id"], "recommended": None, "reason": "没有可用的执行者", "alternates": [], "skipped": skipped}
    best = ranked[0]
    return {"task": task["id"], "title": task.get("title", ""), "human_only": human_only(task),
            "recommended": {"id": best[1]["id"], "label": best[1]["label"], "type": best[1]["type"],
                            "member_id": best[1]["member_id"], "score": best[0]},
            "reason": _reason(best[1], best[2]),
            "alternates": [{"id": c["id"], "label": c["label"], "type": c["type"], "score": s} for s, c, _ in ranked[1:3]],
            "skipped": skipped}


def _pool():
    import dispatch, timing, agents
    cfg, tasks, by_id, members, now = dispatch._snapshot()
    cal = timing.calibration(tasks)
    load = {m["id"]: 0.0 for m in members}
    for t in tasks:
        if t["status"] != "done" and t["assignee"] in load:
            load[t["assignee"]] += timing.task_minutes(t, cal["ratio"])
    cands = [{"id": f"m{m['id']}", "type": "human", "member_id": m["id"], "label": m["name"], "skills": m["skills"],
              "online": m["online"], "offline_long": m["offline_long"], "load": load.get(m["id"], 0.0)} for m in members]
    names = {m["id"]: m for m in members}
    agents.migrate()
    c = agents._db()
    try:
        rows = [dict(r) for r in c.execute("SELECT * FROM agents")]
        spend = {r["id"]: float(r["budget_cny"] or 0) - float(r["spent_cny"] or 0)
                 for r in c.execute("SELECT id,budget_cny,spent_cny FROM members")}
    finally:
        c.close()
    for a in rows:
        owner = names.get(a["owner"])
        if not owner:
            continue
        cands.append({"id": f"a{a['id']}", "type": "agent", "member_id": a["owner"], "label": f"{a['name']} · {owner['name']}",
                      "tags": json.loads(a["tags"] or "[]"), "status": a["status"], "online": owner["online"],
                      "load": load.get(a["owner"], 0.0), "quota_cny": a["quota_cny"],
                      "quota_left": min(a["quota_cny"], spend.get(a["owner"], 0.0)), "est_cost": 0.5})
    return [t for t in tasks if dispatch._untouched(t)], cands


@bp.get("/api/admin/candidates")
@member_required(admin=True)
def candidates_view():
    """只给建议、不落库。管理员逐项确认后走 /api/tasks/<id>/reassign。"""
    tasks, cands = _pool()
    w = weights()
    return ok(weights=w, items=[recommend(t, cands, w) for t in tasks])
