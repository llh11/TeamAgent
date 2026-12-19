"""第 35 步：自我进化闭环（沉淀 → 调用 → 引用记录 → 反馈）。

- 沉淀：任务验收通过或被退回时，整理“做法 / 退回原因与修正方式”为候选记忆，复用 memory.candidate()，由人确认后入库；
- 调用：规划与开工准备包按项目、能力标签、文件范围检索最多 3 条本团队记忆，标注来源，每次引用写 memory_refs；
- 反馈：引用过记忆的任务一次通过则得分上升；被退回则标记“需复核”，提示负责人修改或下线；
- 不让模型修改已确认的记忆；只检索本团队记忆与本人笔记，不跨团队。
"""
import json
import time

import store

SCHEMA = '''
CREATE TABLE IF NOT EXISTS memory_refs(id INTEGER PRIMARY KEY AUTOINCREMENT, memory_id INTEGER NOT NULL, level TEXT NOT NULL,
  project TEXT NOT NULL, task_id INTEGER, kind TEXT NOT NULL, ts REAL NOT NULL);
CREATE INDEX IF NOT EXISTS ix_memory_refs_task ON memory_refs(project, task_id);
CREATE TABLE IF NOT EXISTS memory_health(memory_id INTEGER PRIMARY KEY, score REAL NOT NULL DEFAULT 0,
  needs_review INTEGER NOT NULL DEFAULT 0, reason TEXT NOT NULL DEFAULT '', updated REAL);
'''
LOCAL_LEVELS = ("team", "personal")


def _ensure():
    with store.project_scope("default"):
        c = store.conn()
        try:
            c.executescript(SCHEMA)
            c.commit()
        finally:
            c.close()


def query_text(task):
    owns = task.get("owns") or []
    if isinstance(owns, str):
        try:
            owns = json.loads(owns)
        except ValueError:
            owns = [owns]
    return " ".join([str(task.get("title") or ""), str(task.get("skill") or ""), " ".join(map(str, owns))])


def related(task, member_id=None, limit=3, now=None):
    """本团队记忆（含本人笔记），排除需复核的条目。不含组织级与其他团队。"""
    import memory
    _ensure()
    items = [m for m in memory.relevant(query_text(task), member_id=member_id, limit=limit + 3, now=now, min_hits=1)
             if m["level"] in LOCAL_LEVELS]
    with store.project_scope("default"):
        flagged = {r["memory_id"] for r in store.rows("SELECT memory_id FROM memory_health WHERE needs_review=1")}
    return [m for m in items if m["id"] not in flagged][:limit]


def record_refs(items, project, task_id, kind, now=None):
    _ensure()
    now = float(now if now is not None else time.time())
    with store.project_scope("default"):
        for m in items:
            store.run("INSERT INTO memory_refs(memory_id,level,project,task_id,kind,ts) VALUES(?,?,?,?,?,?)",
                      (m["id"], m["level"], project, task_id, kind, now))


def render(items):
    if not items:
        return ""
    lines = ["相关团队经验（供参考，来源见括号）："]
    for m in items:
        src = "；".join(s.get("label", "") for s in (m.get("sources") or [])[:2]) or f"记忆 #{m['id']}"
        lines.append(f"- {m['title']}：{str(m['body'])[:160]}（来源：{src}）")
    return "\n".join(lines)


def attach_to_task(project, task, member_id=None, kind="plan", now=None):
    """检索并记录引用，返回 (追加到任务说明的文本, 引用的记忆列表)。"""
    items = related(task, member_id, now=now)
    if items:
        record_refs(items, project, task.get("id"), kind, now)
    return render(items), items


def on_task_result(project, task, passed, note="", now=None, use_model=True):
    """验收通过（passed=True）或被退回（passed=False）时调用：沉淀候选记忆并反馈引用过的记忆。"""
    import memory
    _ensure()
    now = float(now if now is not None else time.time())
    tid, title = task["id"], str(task.get("title") or "")
    rework = int(task.get("rework") or 0)
    tags = [t for t in [str(task.get("skill") or "").strip()] if t]
    src = [{"kind": "task", "project": project, "id": tid, "label": f"任务 #{tid}「{title[:30]}」",
            "link": f"/app?project={project}#task-{tid}"}]
    if passed:
        body = f"任务「{title}」验收通过{'（此前退回 %d 次后修正）' % rework if rework else '，一次通过'}。做法与约定：{note or '见任务交付记录'}。"
        cid = memory.candidate("practice", f"evo:pass:{project}:{tid}", f"做法：{title[:40]}", body, tags, src,
                               {"task": title, "result": "pass", "rework": rework, "note": note}, now, use_model=use_model)
    else:
        body = f"任务「{title}」被退回。退回原因：{note or '未填写'}。修正方式：按退回原因补齐后重新提交，并在交付前自查同类问题。"
        cid = memory.candidate("pitfall", f"evo:back:{project}:{tid}:{rework}", f"退回经验：{title[:36]}", body, tags, src,
                               {"task": title, "result": "rework", "reason": note}, now, use_model=use_model)
    with store.project_scope("default"):
        used = store.rows("SELECT DISTINCT memory_id,level FROM memory_refs WHERE project=? AND task_id=?", (project, tid))
        for r in used:
            if r["level"] not in LOCAL_LEVELS:
                continue
            if passed and not rework:
                day0 = now - now % 86400   # 同一条记忆每天最多加 1 分
                store.run("INSERT INTO memory_health(memory_id,score,updated) VALUES(?,1,?) "
                          "ON CONFLICT(memory_id) DO UPDATE SET score=score+1*(memory_health.updated<?),updated=excluded.updated",
                          (r["memory_id"], now, day0))
            elif not passed:
                store.run("INSERT INTO memory_health(memory_id,needs_review,reason,updated) VALUES(?,1,?,?) "
                          "ON CONFLICT(memory_id) DO UPDATE SET needs_review=1,reason=excluded.reason,updated=excluded.updated",
                          (r["memory_id"], f"引用它的任务 #{tid} 被退回：{note[:80]}", now))
    return cid


def health(memory_id):
    _ensure()
    with store.project_scope("default"):
        r = store.row("SELECT score,needs_review,reason FROM memory_health WHERE memory_id=?", (memory_id,))
    return dict(r) if r else {"score": 0, "needs_review": 0, "reason": ""}
