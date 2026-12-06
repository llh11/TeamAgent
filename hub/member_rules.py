"""主动式 AI · 成员侧主动提醒（第 17 步）。

成员提醒只发给本人（audience = member:<id>），内容只涉及与自己有关的任务；成员看不到团队雷达。
- 可以开工：上游已交付，或上游的约定已确认（硬依赖除外）——在 proactive.upstream_delivered 中补全。
- 约定被修改：说明改了哪些字段（标题 / 内容 / 前提），以及影响到你的哪些任务。动作：打开约定对比。
- 验收被退回：列出没有通过的验收项与审核意见；AI 修改建议在成员打开时生成，同一次退回只调用一次模型并缓存，
  生成失败时仍显示未通过的验收项。动作：再次提交入口（跳到任务）。
- 临近截止：你的任务所在项目距截止不到 24 小时且任务未完成（超过预计时长沿用第 10 步 task_overdue，接收人已含本人）。
- 本地助手离线：你的任务可以执行，但你的设备不在线。动作：启动或下载桌面端的引导。
每人每天的提醒数受第 11 步上限约束、同类合并（由 notify.deliver 统一处理）。
"""
from __future__ import annotations

import json
import logging
import time
import uuid

from flask import Blueprint, g

import notify
import proactive
import store
from auth import fail, member_required, ok
from proactive import DONE, Signal, rule

log = logging.getLogger(__name__)
bp = Blueprint("member_rules", __name__)
HOURS = 3600
CONTRACT_WINDOW = 7 * 86400      # 7 天内的约定修订才提醒
FIELD_NAMES = {"title": "标题", "body": "约定内容", "assumptions": "前提假设"}

for key, label, group in (("contract_changed", "约定被修改", "{n} 项约定被修改"),
                          ("review_rejected", "验收被退回", "{n} 个任务被退回"),
                          ("my_deadline", "临近截止", "{n} 个任务临近截止"),
                          ("device_offline", "本地助手离线", "{n} 个任务等待本地助手")):
    notify.register_type(key, label, group)


def _member_sig(snap, type_, mid, subject, severity, evidence, key, actions=()):
    return Signal(type=type_, team=snap["team"], project=snap["project"], subject=subject, severity=severity,
                  audience=[f"member:{mid}"], evidence=evidence, dedupe_key=f"{type_}:{snap['project']}:{key}",
                  suggested_actions=[{"name": n, "args": a} for n, a in actions], created_at=snap["now"])


def _loads(raw, default):
    try:
        v = json.loads(raw or "")
    except (TypeError, ValueError):
        return default
    return v if isinstance(v, type(default)) else default


# ---------------- 规则 ----------------
@rule("contract_changed")
def contract_changed(snap):
    """约定修订（version>1）后 7 天内，提醒受影响的成员：按旧版本开工的任务，以及依赖这个上游、尚未完成的下游任务。"""
    by_id = {t["id"]: t for t in snap["tasks"]}
    out = []
    for c in snap.get("changed_contracts", []):
        if snap["now"] - float(c.get("updated") or 0) > CONTRACT_WINDOW:
            continue
        prev = c.get("previous") or {}
        fields = [FIELD_NAMES[k] for k in FIELD_NAMES if prev and str(prev.get(k) or "") != str(c.get(k) or "")]
        affected = {}
        for t in snap["tasks"]:
            if t["status"] in DONE or t["status"] == "cancelled" or not t.get("assignee"):
                continue
            used = next((u for u in t.get("contract_used") or [] if u.get("contract") == c["id"]), None)
            if (used and int(used.get("version") or 0) < int(c["version"])) or (c.get("task_id") in (t.get("deps") or [])):
                affected.setdefault(t["assignee"], []).append(t)
        up = by_id.get(c.get("task_id")) or {}
        for mid, tasks in affected.items():
            if mid == up.get("assignee"):
                continue   # 修订人自己的上游任务不提醒自己
            names = "、".join(f"「{t.get('title') or ''}」" for t in tasks[:3])
            out.append(_member_sig(snap, "contract_changed", mid, {"kind": "contract", "id": c["id"]}, "warn",
                                   {"headline": f"约定被修改：{c.get('title') or ''}", "contract_id": c["id"], "version": c["version"],
                                    "fields": fields, "tasks": [t["id"] for t in tasks], "task_id": tasks[0]["id"],
                                    "body": f"改了{('、'.join(fields)) or '约定内容'}（v{c['version']}），影响你的任务 {names}。",
                                    "link": f"/app?project={snap['project']}#contract-{c['id']}"},
                                   f"{c['id']}:v{c['version']}:{mid}", [("open_contract_diff", {"contract_id": c["id"]})]))
    return out


def rework_round(t, snap):
    """本次退回的标识：独立 Agent 审核的退回（review_result）或人工审核退回（待审核 → 进行中）。没有退回时返回 None。"""
    rr = t.get("review_result") or {}
    if rr.get("verdict") == "rework" and t["status"] in ("doing", "todo", "blocked"):
        return f"a:{rr.get('digest', '')[:16]}:{int(float(rr.get('ts') or 0))}", rr
    log_ = [e for e in snap.get("status_events", []) if e["task_id"] == t["id"]]
    if len(log_) >= 2 and log_[-1]["kind"] in ("doing", "todo") and log_[-2]["kind"] == "review" and t["status"] in ("doing", "todo"):
        return f"h:{int(float(log_[-1]['ts'] or 0))}", {"summary": t.get("last_note") or "", "checks": []}
    return None


def failed_items(t, rr):
    checks = [c for c in (rr.get("checks") or []) if c.get("verdict") != "pass"]
    items = [{"criterion": c.get("criterion") or "", "evidence": c.get("evidence") or "", "fix": c.get("fix") or ""} for c in checks]
    if not items and t.get("accept"):   # 人工退回没有逐项结果：列出全部验收项
        items = [{"criterion": line.strip(), "evidence": "", "fix": ""} for line in str(t["accept"]).splitlines() if line.strip()][:10]
    return items


@rule("review_rejected")
def review_rejected(snap):
    out = []
    for t in snap["tasks"]:
        if not t.get("assignee"):
            continue
        got = rework_round(t, snap)
        if not got:
            continue
        rnd, rr = got
        items = failed_items(t, rr)
        out.append(_member_sig(snap, "review_rejected", t["assignee"], {"kind": "task", "id": t["id"]}, "warn",
                               {"headline": f"验收被退回：{t.get('title') or ''}", "task_id": t["id"], "round": rnd,
                                "items": items[:10], "summary": str(rr.get("summary") or "")[:300],
                                "body": f"{len(items)} 项验收没有通过。" + (f"审核意见：{str(rr.get('summary'))[:120]}" if rr.get("summary") else ""),
                                "link": f"/app?project={snap['project']}#rework-{t['id']}"},
                               f"{t['id']}:{rnd}", [("resubmit", {"task_id": t["id"]})]))
    return out


@rule("my_deadline")
def my_deadline(snap):
    """项目距截止不到 24 小时，你的任务还没完成。"""
    deadline = (snap.get("project_conf") or {}).get("deadline_ts")
    if not deadline:
        return []
    left = float(deadline) - snap["now"]
    if not 0 < left <= 24 * HOURS:
        return []
    mine = {}
    for t in snap["tasks"]:
        if t.get("assignee") and t["status"] not in DONE and t["status"] != "cancelled":
            mine.setdefault(t["assignee"], []).append(t)
    return [_member_sig(snap, "my_deadline", mid, {"kind": "member", "id": mid}, "high" if left <= 6 * HOURS else "warn",
                        {"headline": f"距截止不到 {max(1, round(left / HOURS))} 小时", "task_id": tasks[0]["id"], "tasks": [t["id"] for t in tasks],
                         "body": f"你还有 {len(tasks)} 个任务未完成：" + "、".join(f"「{t.get('title') or ''}」" for t in tasks[:3]),
                         "link": proactive._link(snap, "task", tasks[0]["id"])},
                        f"{mid}:{int(float(deadline))}") for mid, tasks in mine.items()]


@rule("device_offline")
def device_offline(snap):
    """你的任务可以执行，但你在这个项目没有在线的桌面端（与雷达的“无人接单”同一判断，只发给本人）。"""
    import radar
    out = []
    for s in radar.no_device(snap):
        mid = s.subject["id"]
        out.append(_member_sig(snap, "device_offline", mid, {"kind": "member", "id": mid}, "info",
                               {"headline": "本地助手离线", "task_id": s.evidence["task_id"], "tasks": s.evidence["tasks"],
                                "body": f"你有 {len(s.evidence['tasks'])} 个任务可以执行，但 TeamAgent 桌面端不在线。打开桌面端并在这个项目开始接单即可。",
                                "link": "/app#team-settings/connection"},
                               str(mid), [("open_desktop_guide", {})]))
    return out


# ---------------- 快照补充 ----------------
def extend_snapshot(snap):
    with store.project_scope(snap["project"]):
        extra = {r["id"]: r for r in store.rows("SELECT id,detail,accept,last_note,review_result,contract_used,hard_deps FROM tasks")}
        changed = store.rows("SELECT id,task_id,title,body,assumptions,version,state,updated FROM contracts "
                             "WHERE kind='agent' AND version>1 AND state IN ('proposed','agreed') AND updated>?", (snap["now"] - CONTRACT_WINDOW,))
        for c in changed:
            prev = store.row("SELECT title,body,assumptions FROM contract_versions WHERE contract_id=? AND version=?", (c["id"], c["version"] - 1))
            c["previous"] = prev or {}
        snap["changed_contracts"] = changed
        snap["agreed_contracts"] = {r["task_id"]: r["id"] for r in store.rows(
            "SELECT id,task_id FROM contracts WHERE kind='agent' AND state='agreed' AND task_id IS NOT NULL")}
    for t in snap["tasks"]:
        x = extra.get(t["id"]) or {}
        t["accept"] = x.get("accept") or ""
        t["detail"] = x.get("detail") or ""
        t["last_note"] = x.get("last_note") or ""
        t["review_result"] = _loads(x.get("review_result"), {})
        t["contract_used"] = _loads(x.get("contract_used"), [])
        t["hard_deps"] = [str(v) for v in _loads(x.get("hard_deps"), [])]
    return snap


proactive.SNAPSHOT_HOOKS.append(extend_snapshot)


# ---------------- 退回修改建议：同一次退回只调用一次模型 ----------------
ADVICE_PROMPT = ("你是开发任务的审核助手。根据没有通过的验收项、审核意见和任务说明，给出简洁的修改建议（3 到 6 条，每条一句话）。"
                 "只依据给出的内容，不要编造文件或数据。")


def _task_round(tid):
    snap = proactive.build_snapshot(store.project_id())
    t = next((x for x in snap["tasks"] if x["id"] == tid), None)
    if not t:
        return None, None, None
    got = rework_round(t, snap)
    if not got:
        return t, None, None
    return t, got[0], got[1]


@bp.get("/api/tasks/<int:tid>/rework-advice")
@member_required()
def rework_advice(tid):
    """退回详情：未通过的验收项、审核意见与 AI 修改建议。只有任务负责人和管理员能看。"""
    t, rnd, rr = _task_round(tid)
    if not t or (t.get("assignee") != g.me["id"] and g.me["role"] != "admin"):
        return fail("没有找到这个任务，或你不是它的负责人", 404)
    if not rnd:
        return fail("这个任务目前没有被退回", 409)
    items = failed_items(t, rr)
    base = {"task_id": tid, "round": rnd, "items": items, "summary": str(rr.get("summary") or "")}
    owner = uuid.uuid4().hex
    with store.project_scope(store.project_id()):
        store.run("INSERT OR IGNORE INTO rework_advice(task_id,round,state,owner,created_at) VALUES(?,?,?,?,?)",
                  (tid, rnd, "pending", owner, time.time()))
        row = store.row("SELECT * FROM rework_advice WHERE task_id=? AND round=?", (tid, rnd))
    if row["owner"] != owner:   # 已生成或正在生成：直接返回缓存，不重复调用模型
        return ok(**base, advice=row["text"] or "", advice_state=row["state"])
    import llm
    token = llm.USAGE_TAG.set("rework")
    try:
        text = llm.chat([{"role": "system", "content": ADVICE_PROMPT},
                         {"role": "user", "content": json.dumps({"任务": t.get("title"), "任务说明": str(t.get("detail") or "")[:1500],
                                                                 "验收标准": str(t.get("accept") or "")[:1500], "未通过的验收项": items,
                                                                 "审核意见": base["summary"]}, ensure_ascii=False)}],
                        max_tokens=800, temperature=0.2, timeout=60, total=90)
        state, text = ("ready", str(text or "").strip()[:2000]) if str(text or "").strip() else ("failed", "")
    except Exception as e:  # noqa: BLE001  建议生成失败时仍返回未通过的验收项
        log.info("Rework advice unavailable: %s", type(e).__name__)
        state, text = "failed", ""
    finally:
        llm.USAGE_TAG.reset(token)
    with store.project_scope(store.project_id()):
        store.run("UPDATE rework_advice SET state=?,text=? WHERE task_id=? AND round=?", (state, text, tid, rnd))
    return ok(**base, advice=text, advice_state=state)


@bp.get("/api/contracts/<int:cid>/diff")
@member_required()
def contract_diff(cid):
    """约定对比：当前版本与上一版本的标题、内容与前提假设。"""
    c = store.row("SELECT id,task_id,title,body,assumptions,version,state,updated FROM contracts WHERE id=?", (cid,))
    if not c:
        return fail("没有找到这项约定", 404)
    prev = store.row("SELECT title,body,assumptions,version FROM contract_versions WHERE contract_id=? AND version=?", (cid, c["version"] - 1))
    for r in (c, prev):
        if r:
            r["assumptions"] = _loads(r["assumptions"], [])
    changed = [k for k in FIELD_NAMES if prev and prev.get(k) != c.get(k)]
    return ok(current=c, previous=prev, changed=changed, labels=FIELD_NAMES)
