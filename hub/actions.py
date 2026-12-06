"""主动式 AI · 一键执行动作卡片（第 12 步）。

“提醒 + 一键执行”：信号给出已填好参数的现成操作，由人在确认框里核对后执行；系统绝不自动改任务。
- 动作只来自白名单 ACTIONS；写操作一律通过内部子请求调用已有接口（同样的登录、权限与业务校验），不新写绕过校验的写路径。
- 执行时服务端重新校验：当前用户角色、动作前置条件（如任务仍超时、负责人未变）、信号仍然有效；任一不满足返回
  “情况已变化，此建议已过期”，不写入任何数据。
- 同一条通知的动作只能成功执行一次：notify_actions 以通知编号为主键抢占，重复点击或并发请求返回同一结果。
- 成功后回写 notifications.acted_at，信号标记为已处理，并写团队审计链（谁、来自哪条提醒、做了什么、参数）。
"""
from __future__ import annotations

import json
import time
import uuid

from flask import Blueprint, current_app, g, request

import store
from auth import fail, member_required, ok

bp = Blueprint("actions", __name__)
EXPIRED = "情况已变化，此建议已过期"


# ---------------- 内部子请求：复用已有接口 ----------------
def _call(method, path, body, project):
    headers = {"X-Project-ID": project}
    if request.headers.get("Authorization"):
        headers["Authorization"] = request.headers["Authorization"]
    app = current_app._get_current_object()
    with app.app_context():   # 新的应用上下文：子请求有自己的 g 与团队/项目作用域，不影响外层请求
        r = app.test_client().open(path, method=method, json=body if method != "GET" else None, headers=headers)
        return r.status_code, (r.get_json(silent=True) or {})


def _task(project, tid):
    with store.project_scope(project):
        return store.row("SELECT id,title,assignee,status,started_at,est_min,detail,accept FROM tasks WHERE id=?", (tid,))


def _members():
    with store.project_scope("default"):
        return store.rows("SELECT id,name,role FROM members WHERE role IN ('admin','member') ORDER BY id")


# ---------------- 前置条件 ----------------
def _same_task(sig, params, project):
    """任务仍存在、负责人未变、仍是信号发出时的状态。"""
    t = _task(project, params["task_id"])
    ev = sig["evidence"]
    if not t or str(params["task_id"]) not in (str(sig["subject_id"]), str(ev.get("task_id"))):
        return EXPIRED
    if ev.get("assignee") is not None and t["assignee"] != ev["assignee"]:
        return EXPIRED
    if ev.get("status") and t["status"] != ev["status"]:
        return EXPIRED
    return None


# ---------------- 执行 ----------------
def _remind(sig, p, project):
    t = _task(project, p["task_id"])
    owner = next((m for m in _members() if m["id"] == t["assignee"]), None)
    text = str(p.get("text") or "").strip()
    if not text:
        raise ValueError("请填写催办内容")
    if owner and f"@{owner['name']}" not in text:
        text = f"提醒 @{owner['name']}：{text}"
    if text[:1] in ("@", "＠"):   # 以 @ 开头会被当作“问某人的 Agent”，催办只发普通消息
        text = "提醒 " + text
    return _call("POST", "/api/chat", {"text": text}, project)


def _reassign(sig, p, project):
    if not p.get("assignee"):
        raise ValueError("请选择改派给谁")
    return _call("POST", f"/api/tasks/{int(p['task_id'])}/reassign",
                 {"assignee": int(p["assignee"]), "note": str(p.get("note") or "主动提醒：任务超时，改派处理")[:240]}, project)


def _create_review(sig, p, project):
    body = {"title": str(p.get("title") or "")[:120], "accept": str(p.get("accept") or "")[:1000],
            "detail": str(p.get("detail") or "")[:4000]}
    if p.get("assignee"):
        body["assignee"] = int(p["assignee"])
    return _call("POST", "/api/tasks", body, project)


def _reschedule(sig, p, project):
    return _call("POST", "/api/schedules/apply", {"dry_run": False}, project)


def _reschedule_preview(sig, p, project):
    return _call("POST", "/api/schedules/apply", {"dry_run": True}, project)


def _navigate(target):
    def run(sig, p, project):
        return 200, {"navigate": target(sig, p, project)}
    return run


def _task_link(sig, p, project):
    return f"/app?project={project}#task-{int(p['task_id'])}"


def _split_link(sig, p, project):
    t = _task(project, p["task_id"]) or {}
    return {"form": "new_task", "project": project, "prefill": {
        "title": f"拆分：{t.get('title', '')}"[:120], "detail": f"从任务 #{p['task_id']} 拆出的一部分。\n\n{t.get('detail') or ''}"[:4000],
        "accept": (t.get("accept") or "")[:1000]}}


ACTIONS = {
    "remind_owner": {
        "label": "催办", "role": "member", "kind": "write", "params": {"task_id": int, "text": str},
        "consequence": "在团队对话中发一条消息并 @ 任务负责人；不修改任务，不调用模型。",
        "check": _same_task, "run": _remind},
    "open_review": {
        "label": "打开审核", "role": "member", "kind": "navigate", "params": {"task_id": int},
        "consequence": "跳转到任务审核，不写入任何数据。", "check": None, "run": _navigate(_task_link)},
    "reassign": {
        "label": "改派", "role": "admin", "kind": "write", "params": {"task_id": int, "assignee": int, "note": str},
        "consequence": "把任务改派给你选择的成员，原负责人和新负责人会在团队动态里看到；不调用模型。",
        "check": _same_task, "run": _reassign, "candidates": True},
    "create_contract_review": {
        "label": "生成约定复核任务", "role": "member", "kind": "write",
        "params": {"title": str, "accept": str, "detail": str, "assignee": int},
        "consequence": "新建一项复核约定的任务（与在任务区新建任务相同），通知被分配的成员；不调用模型。",
        "check": None, "run": _create_review},
    "reschedule": {
        "label": "排期调整", "role": "admin", "kind": "write", "params": {},
        "consequence": "按成员日程重新排期尚未开始的任务；确认前先预览，预览不写入；不调用模型。",
        "check": None, "run": _reschedule, "preview": _reschedule_preview},
    "open_topup": {
        "label": "打开充值页", "role": "admin", "kind": "navigate", "params": {},
        "consequence": "打开团队设置 → 模型账户，在那里发起 TokenDance 充值；此处不扣款。",
        "check": None, "run": _navigate(lambda s, p, pr: "/app#team-settings/model")},
    "split_task": {
        "label": "拆分任务", "role": "member", "kind": "navigate", "params": {"task_id": int},
        "consequence": "打开新建任务表单并预填内容，由你修改后再创建；不会直接创建任务。",
        "check": _same_task, "run": _navigate(_split_link)},
    "open_contract_diff": {
        "label": "打开约定对比", "role": "member", "kind": "navigate", "params": {"contract_id": int},
        "consequence": "查看约定这次改了什么，不写入任何数据。", "check": None,
        "run": _navigate(lambda s, p, pr: f"/app?project={pr}#contract-{int(p['contract_id'])}")},
    "resubmit": {
        "label": "去修改并再次提交", "role": "member", "kind": "navigate", "params": {"task_id": int},
        "consequence": "打开退回详情与修改建议，改完后在任务里再次提交；此处不写入数据。", "check": None,
        "run": _navigate(lambda s, p, pr: f"/app?project={pr}#rework-{int(p['task_id'])}")},
    "open_desktop_guide": {
        "label": "启动桌面端", "role": "member", "kind": "navigate", "params": {},
        "consequence": "打开团队设置 → 连接，按引导启动或下载 TeamAgent 桌面端；此处不写入数据。", "check": None,
        "run": _navigate(lambda s, p, pr: "/app#team-settings/connection")},
    "start_task": {
        "label": "去开工", "role": "member", "kind": "navigate", "params": {"task_id": int},
        "consequence": "跳转到这个任务，不写入任何数据。", "check": None, "run": _navigate(_task_link)},
}


def _clean_params(spec, raw, suggested):
    """参数按动作定义校验；建议里给出的 task_id 等定位参数不能改成别的对象。"""
    raw = raw if isinstance(raw, dict) else {}
    out = dict(suggested)
    for key, typ in spec["params"].items():
        if key not in raw or key in suggested and key.endswith("_id"):
            continue
        value = raw[key]
        if value in (None, ""):
            out.pop(key, None)
            continue
        try:
            out[key] = int(value) if typ is int else str(value)
        except (TypeError, ValueError):
            raise ValueError(f"参数 {key} 格式不正确") from None
    return out


def _signal(project_sid):
    with store.project_scope("default"):
        r = store.row("SELECT * FROM signals WHERE id=?", (project_sid,))
    if r:
        for k in ("audience", "evidence", "actions"):
            r[k] = json.loads(r[k] or ("{}" if k == "evidence" else "[]"))
    return r


def _still_valid(sig):
    """信号仍然有效：状态仍是 open，且按当前数据重跑同一条规则仍能得到它。"""
    import proactive
    return proactive.recheck(sig)


def _notification(nid):
    with store.project_scope("default"):
        r = store.row("SELECT * FROM notifications WHERE id=? AND member_id=?", (nid, g.me["id"]))
    if r:
        r["items"] = json.loads(r["items"] or "[]")
    return r


def _allowed(spec):
    return spec["role"] == "member" or g.me["role"] == "admin"


def _view(name, suggested, sig, project):
    spec = ACTIONS[name]
    view = {"name": name, "label": spec["label"], "kind": spec["kind"], "consequence": spec["consequence"],
            "params": suggested, "fields": list(spec["params"]), "allowed": _allowed(spec), "preview": "preview" in spec,
            "signal_id": sig["id"]}
    if name == "remind_owner":
        t = _task(project, suggested.get("task_id")) or {}
        text = sig["evidence"].get("remind") or f"任务「{t.get('title', '')}」已超过预计时长，请更新进展或说明卡点。"
        view["params"] = {**suggested, "text": text}
    if spec.get("candidates"):   # 改派：给出候选人，不默认选中
        current = (_task(project, suggested.get("task_id")) or {}).get("assignee")
        view["candidates"] = [{"id": m["id"], "name": m["name"]} for m in _members() if m["id"] != current]
        view["params"] = {k: v for k, v in suggested.items() if k != "assignee"}
    return view


@bp.get("/api/notifications/<int:nid>/actions")
@member_required()
def list_actions(nid):
    n = _notification(nid)
    if not n:
        return fail("没有找到这条提醒，可能已被删除", 404)
    out = []
    for item in n["items"]:
        sig = _signal(item.get("signal"))
        if not sig:
            continue
        for a in sig["actions"]:
            if a.get("name") in ACTIONS:
                out.append(_view(a["name"], a.get("args") or {}, sig, sig["project"]))
    return ok(actions=out, acted_at=n.get("acted_at"))


def _resolve(nid, name, d):
    """取通知、动作定义与信号，并完成角色与有效性校验。返回 (notification, spec, signal, params) 或错误响应。"""
    n = _notification(nid)
    if not n:
        return fail("没有找到这条提醒，可能已被删除", 404)
    spec = ACTIONS.get(name)
    if not spec:
        return fail("不支持这个动作", 404)
    sid = d.get("signal_id")
    if not any(item.get("signal") == sid for item in n["items"]):
        return fail("这条提醒里没有这个建议", 400)
    sig = _signal(sid)
    suggested = next((a.get("args") or {} for a in (sig or {}).get("actions", []) if a.get("name") == name), None)
    if suggested is None:
        return fail("这条提醒里没有这个建议", 400)
    if not _allowed(spec):
        return fail("需要团队管理员权限才能执行这个动作", 403)
    try:
        params = _clean_params(spec, d.get("params"), suggested)
    except ValueError as e:
        return fail(str(e))
    if not _still_valid(sig) or (spec["check"] and spec["check"](sig, params, sig["project"])):
        return fail(EXPIRED, 409, reason_code="suggestion_expired")
    return n, spec, sig, params


@bp.post("/api/notifications/<int:nid>/actions/<name>/preview")
@member_required()
def preview(nid, name):
    got = _resolve(nid, name, request.get_json(silent=True) or {})
    if not isinstance(got, tuple) or len(got) != 4:
        return got
    n, spec, sig, params = got
    if "preview" not in spec:
        return fail("这个动作不需要预览", 400)
    status, data = spec["preview"](sig, params, sig["project"])
    if status >= 400:
        return fail(data.get("error") or "暂时无法预览，请稍后重试", status)
    return ok(preview=data)


@bp.post("/api/notifications/<int:nid>/actions/<name>")
@member_required()
def execute(nid, name):
    d = request.get_json(silent=True) or {}
    with store.project_scope("default"):
        done = store.row("SELECT * FROM notify_actions WHERE notification_id=?", (nid,))
    if done and done["member_id"] == g.me["id"] and done["result"]:
        return ok(already=True, action=done["action"], result=json.loads(done["result"]))
    if done:
        return fail("这条提醒正在处理，请稍后刷新", 409, reason_code="action_in_progress")
    got = _resolve(nid, name, d)
    if not isinstance(got, tuple) or len(got) != 4:
        return got
    n, spec, sig, params = got
    token, now = uuid.uuid4().hex, time.time()
    with store.project_scope("default"):
        store.run("INSERT OR IGNORE INTO notify_actions(notification_id,member_id,action,params,owner,created_at) VALUES(?,?,?,?,?,?)",
                  (nid, g.me["id"], name, json.dumps(params, ensure_ascii=False), token, now))
        claim = store.row("SELECT owner,result FROM notify_actions WHERE notification_id=?", (nid,))
    if not claim or claim["owner"] != token:   # 并发请求：另一个请求已抢到，只执行一次
        if claim and claim["result"]:
            return ok(already=True, action=name, result=json.loads(claim["result"]))
        return fail("这条提醒正在处理，请稍后刷新", 409, reason_code="action_in_progress")
    try:
        status, data = spec["run"](sig, params, sig["project"])
    except ValueError as e:
        status, data = 400, {"error": str(e)}
    if status >= 400:
        with store.project_scope("default"):
            store.run("DELETE FROM notify_actions WHERE notification_id=? AND owner=?", (nid, token))
        return fail(data.get("error") or "执行失败，请稍后重试", status, reason_code=data.get("reason_code", ""))
    result = {k: v for k, v in data.items() if k != "ok"}
    with store.project_scope("default"):
        store.run("UPDATE notify_actions SET result=? WHERE notification_id=? AND owner=?",
                  (json.dumps(result, ensure_ascii=False, default=str), nid, token))
        store.run("UPDATE notifications SET acted_at=?,is_read=1 WHERE id=?", (now, nid))
        store.run("UPDATE signals SET state='handled',resolved_at=?,updated_at=? WHERE id=?", (now, now, sig["id"]))
    import humans
    with store.project_scope(sig["project"]):
        humans.audit("proactive.action", f"signal:{sig['id']}",
                     {"notification": nid, "signal": sig["id"], "type": sig["type"], "action": name, "params": params})
    return ok(action=name, result=result)
