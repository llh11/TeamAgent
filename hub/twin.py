"""员工的 AI 工作分身（第 21 步）。

分身站在员工本人这一边：只读取本人有权限看到的数据（本人所在项目的任务、约定、上游交付说明），产出默认只有本人可见；
任何对外动作（认领、提交、发消息、改约定）都由本人确认后，才调用现有接口。
1. 开工准备包：第 17 步“可以开工”信号（upstream_delivered）出现时生成——目标与验收、相关约定、上游交付物、
   可参考的历史任务、可能踩坑的地方、建议的第一步。团队经验依赖第 23 步，未完成前跳过。
   规则先整理事实；模型只补充“可能踩坑”和“第一步”，模型不可用或超出额度时退化为纯规则版本。
   显示在任务详情和「我的待办」；本地助手执行时作为上下文（/api/tasks/next、/api/tasks/ready 返回 twin_prep）。
2. 认领建议：未分配且可以开工的任务，按技能（历史完成过同类任务）、当前负荷和截止判断是否适合本人；
   每人每天最多 3 条；建议本身不改变任务状态，本人确认后才调用现有的认领流程（task_lifecycle.claim_task_in_tx）。
3. 交付前自审：按验收条件逐项预检，标出“可能不通过”的项和理由；结果存在 twin_prechecks，只有本人能读，
   不进入审核记录（task_review / events 都不写），不影响正式审核。
4. 交接：生成交接说明草稿（进度、未完成事项、相关约定、注意事项）；本人确认后才发给团队负责人或接手的人。
5. 设置：各项能力单独开关、每日模型调用上限；团队管理员可设团队级分身总额度。用量标记“分身”（path=/twin）。
6. 隐私：分身内容对老板与组织层不可见，不进入驾驶舱；只有本人主动发出的交接说明会被接收人看到。
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re
import time

from flask import Blueprint, g, request

import notify
import store
from auth import fail, member_required, ok

log = logging.getLogger(__name__)
bp = Blueprint("twin", __name__)
DEFAULTS = {"prep": True, "claim": True, "precheck": True, "handover": True, "daily_calls": 20}
TEAM_QUOTA = 200          # 团队每天分身模型调用总次数（管理员可改，0 表示不使用模型）
CLAIMS_PER_DAY = 3
for key, label, group in (("twin_prep", "开工准备包", "{n} 份开工准备包"), ("twin_claim", "认领建议", "{n} 条认领建议"),
                          ("twin_handover", "交接说明", "{n} 份交接说明")):
    notify.register_type(key, label, group)


def _json(raw, default):
    try:
        v = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return default
    return v if isinstance(v, type(default)) else default


def _today(mid, now):
    return f"{dt.datetime.fromtimestamp(now, notify._zone(notify.effective(mid)['tz'])):%Y-%m-%d}"


# ---------------- 设置与额度 ----------------
def settings(mid):
    with store.project_scope("default"):
        r = store.row("SELECT prefs FROM twin_prefs WHERE member_id=?", (mid,))
    out = dict(DEFAULTS)
    raw = _json(r["prefs"], {}) if r else {}
    out.update({k: raw[k] for k in DEFAULTS if k in raw})
    return out


def team_quota():
    with store.project_scope("default"):
        v = store.conf().get("twin_quota")
    return TEAM_QUOTA if v is None else int(v)


def _calls_today(mid, day):
    with store.project_scope("default"):
        mine = store.row("SELECT COUNT(*) AS n FROM twin_calls WHERE member_id=? AND day=?", (mid, day))["n"]
        team = store.row("SELECT COUNT(*) AS n FROM twin_calls WHERE day=?", (day,))["n"]
    return int(mine), int(team)


def model(mid, kind, system, payload, max_tokens=700, now=None):
    """调用模型（用量标记“分身”）。超出本人每日上限或团队总额度、或模型失败时返回 None。"""
    now = float(now if now is not None else time.time())
    day = _today(mid, now)
    mine, team = _calls_today(mid, day)
    if mine >= int(settings(mid)["daily_calls"]) or team >= team_quota():
        return None
    with store.project_scope("default"):
        store.run("INSERT INTO twin_calls(member_id,day,kind,ts) VALUES(?,?,?,?)", (mid, day, kind, now))
    import llm
    token = llm.USAGE_TAG.set("twin")
    try:
        import wallet
        with wallet.acting(mid):   # 分身的费用归本人
            return str(llm.chat([{"role": "system", "content": system}, {"role": "user", "content": json.dumps(payload, ensure_ascii=False, default=str)}],
                                max_tokens=max_tokens, temperature=0.2, timeout=60, total=90) or "").strip() or None
    except Exception as e:  # noqa: BLE001 模型不可用时用规则版本
        log.info("Twin model unavailable: %s", type(e).__name__)
        return None
    finally:
        llm.USAGE_TAG.reset(token)


# ---------------- 1. 开工准备包 ----------------
def _experience(t, mid):
    import memory
    try:
        got = memory.relevant(f"{t['title']} {t['detail'] or ''} {t['skill'] or ''}", member_id=mid, limit=3)
    except Exception:   # 记忆不可用时准备包照常生成
        log.exception("Memory lookup failed")
        return None
    return memory.brief_list(got) or None


def prep_facts(task_id, mid):
    """规则版准备包：只读本人所在项目里的任务、约定和上游交付说明。"""
    t = store.row("SELECT id,title,detail,accept,deps,skill,assignee,status FROM tasks WHERE id=?", (task_id,))
    if not t or t["assignee"] != mid:
        return None
    deps = [int(d) for d in _json(t["deps"], []) if str(d).isdigit()]
    ups = [store.row("SELECT id,title,status,last_note FROM tasks WHERE id=?", (d,)) for d in deps]
    ups = [u for u in ups if u]
    contracts = store.rows("SELECT id,title,body,version,state FROM contracts WHERE state IN ('proposed','agreed') AND task_id IN (%s)"
                           % ",".join("?" * len(deps)), deps) if deps else []
    history = store.rows("SELECT id,title FROM tasks WHERE status='done' AND id!=? AND skill=? AND skill!='' ORDER BY finished_at DESC LIMIT 3",
                         (task_id, t["skill"] or ""))
    accept = [x.strip() for x in str(t["accept"] or "").splitlines() if x.strip()][:10]
    pitfalls = []
    for c in contracts:
        if int(c["version"] or 1) > 1:
            pitfalls.append(f"约定「{c['title']}」改过 {c['version']} 版，按最新版本对接。")
        if c["state"] == "proposed":
            pitfalls.append(f"约定「{c['title']}」还没确认，先按约定写桩，确认后再核对。")
    for u in ups:
        if u["status"] != "done":
            pitfalls.append(f"上游「{u['title']}」还没交付，按约定先行时要用桩代替。")
    return {"task": {"id": t["id"], "title": t["title"], "goal": str(t["detail"] or "")[:800]}, "accept": accept,
            "contracts": [{"id": c["id"], "title": c["title"], "summary": str(c["body"] or "")[:300], "version": c["version"], "state": c["state"]} for c in contracts],
            "upstream": [{"id": u["id"], "title": u["title"], "status": u["status"], "note": str(u["last_note"] or "")[:300]} for u in ups],
            "history": [{"id": h["id"], "title": h["title"]} for h in history],
            "experience": _experience(t, mid),   # 第 23 步：相关的团队 / 组织记忆和本人笔记
            "pitfalls": pitfalls, "first_step": f"先逐条核对验收条件，从第 1 条开始：{accept[0]}" if accept else "先阅读任务说明和上游交付说明，确认输入输出。"}


PREP_PROMPT = ("你是员工的 AI 工作分身。根据任务、验收条件、相关约定和上游交付说明（JSON），只输出 JSON："
               '{"pitfalls":["可能踩坑的地方，最多 4 条"],"first_step":"建议的第一步，一句话"}。只依据给出的内容，不要编造。')


def render_prep(f):
    lines = [f"目标：{f['task']['title']}" + (f"——{f['task']['goal']}" if f["task"]["goal"] else "")]
    if f["accept"]:
        lines.append("验收条件：" + "；".join(f["accept"]))
    if f["contracts"]:
        lines.append("相关约定：" + "；".join(f"「{c['title']}」v{c['version']}（{'已确认' if c['state'] == 'agreed' else '待确认'}）" for c in f["contracts"]))
    if f["upstream"]:
        lines.append("上游交付：" + "；".join(f"「{u['title']}」{'已交付' if u['status'] == 'done' else '未交付'}" + (f"：{u['note']}" if u["note"] else "") for u in f["upstream"]))
    if f["history"]:
        lines.append("可参考的历史任务：" + "、".join(f"「{h['title']}」" for h in f["history"]))
    if f["pitfalls"]:
        lines.append("可能踩坑：" + "；".join(f["pitfalls"]))
    if f.get("experience"):
        lines.append("相关经验（团队记忆）：" + "；".join(f"「{m['title']}」{m['summary'][:80]}" for m in f["experience"]))
    lines.append("建议的第一步：" + f["first_step"])
    return "\n".join(lines)


def make_prep(project, task_id, mid, now=None):
    """生成（或刷新）准备包。返回 dict 或 None（不是本人任务 / 关闭了该能力）。"""
    now = float(now if now is not None else time.time())
    if not settings(mid)["prep"]:
        return None
    with store.project_scope(project):
        f = prep_facts(task_id, mid)
    if not f:
        return None
    source = "rules"
    text = model(mid, "prep", PREP_PROMPT, {k: f[k] for k in ("task", "accept", "contracts", "upstream")}, now=now)
    if text:
        try:
            extra = json.loads(text[text.find("{"): text.rfind("}") + 1])
            f["pitfalls"] = (f["pitfalls"] + [str(x)[:200] for x in extra.get("pitfalls") or []])[:6]
            if str(extra.get("first_step") or "").strip():
                f["first_step"] = str(extra["first_step"])[:300]
            source = "model"
        except (ValueError, TypeError, AttributeError):
            pass
    try:   # 第 35 步：附上相关团队记忆并记录引用
        import evolution
        _mem_text, _mem = evolution.attach_to_task(project, dict(f.get('task') or {}, id=task_id), mid, kind='prep', now=now)
        if _mem:
            f['memories'] = [{'id': m['id'], 'title': m['title']} for m in _mem]
            f['pitfalls'] = (f.get('pitfalls') or []) + [_mem_text[:600]]
    except Exception:
        log.exception('evolution prep failed')
    with store.project_scope("default"):
        store.run("INSERT OR REPLACE INTO twin_preps(project,task_id,member_id,data,text,source,created) VALUES(?,?,?,?,?,?,?)",
                  (project, task_id, mid, json.dumps(f, ensure_ascii=False), render_prep(f), source, now))
    return dict(f, text=render_prep(f), source=source)


def prep_for(project, task_id, mid):
    with store.project_scope("default"):
        r = store.row("SELECT data,text,source,created FROM twin_preps WHERE project=? AND task_id=? AND member_id=?", (project, task_id, mid))
    return {"text": r["text"], "source": r["source"], "created": r["created"], **_json(r["data"], {})} if r else None


def on_signals(project, created, now=None):
    """proactive.save 新建信号后调用：任务变成可以开工时，为负责人生成准备包并提醒本人。"""
    n = 0
    for sid, s in created:
        if s.type != "upstream_delivered":
            continue
        tid, mid = s.evidence.get("task_id"), s.evidence.get("assignee")
        if not tid or not mid:
            continue
        try:
            p = make_prep(project, int(tid), int(mid), now)
        except Exception:
            log.exception("Twin prep failed")
            continue
        if p:
            n += 1
    return n


# ---------------- 2. 认领建议 ----------------
def claim_candidates(mid, now):
    """本人可以认领、适合本人的未分配任务（只读）。"""
    tasks = store.rows("SELECT id,title,status,assignee,deps,skill,est_min FROM tasks WHERE status!='cancelled'")
    status = {t["id"]: t["status"] for t in tasks}
    done_skills = {}
    for t in tasks:
        if t["assignee"] == mid and t["status"] == "done" and t["skill"]:
            done_skills[t["skill"]] = done_skills.get(t["skill"], 0) + 1
    load = sum(1 for t in tasks if t["assignee"] == mid and t["status"] in ("todo", "doing", "review"))
    deadline = store.conf().get("deadline_ts")
    out = []
    for t in tasks:
        if t["assignee"] is not None or t["status"] != "todo":
            continue
        if not all(status.get(int(d)) == "done" for d in _json(t["deps"], []) if str(d).isdigit()):
            continue
        skill = done_skills.get(t["skill"] or "", 0)
        if not skill and load > 1:
            continue
        reasons = []
        if skill:
            reasons.append(f"你完成过 {skill} 个同类任务（{t['skill']}）")
        reasons.append("你目前手上没有其他任务" if load == 0 else f"你手上只有 {load} 个任务")
        if deadline and float(deadline) - now < 3 * 86400:
            reasons.append("项目临近截止，需要有人尽快接手")
        out.append({"task_id": t["id"], "title": t["title"], "score": skill * 10 - load, "reason": "这个任务适合你，因为" + "，".join(reasons) + "。"})
    return sorted(out, key=lambda x: -x["score"])


def suggest_claims(mid, now=None):
    """为本人生成认领建议：每天最多 3 条，同一任务只建议一次。只写建议表与通知，不改任务。"""
    now = float(now if now is not None else time.time())
    if not settings(mid)["claim"]:
        return []
    day, project = _today(mid, now), store.project_id()
    with store.project_scope("default"):
        used = int(store.row("SELECT COUNT(*) AS n FROM twin_suggestions WHERE member_id=? AND day=?", (mid, day))["n"])
    made = []
    for c in claim_candidates(mid, now):
        if used + len(made) >= CLAIMS_PER_DAY:
            break
        with store.project_scope("default"):
            cur = store.row("SELECT id FROM twin_suggestions WHERE dedupe=?", (f"{project}:{c['task_id']}:{mid}",))
            if cur:
                continue
            sid = store.run("INSERT INTO twin_suggestions(project,task_id,member_id,day,reason,state,created,dedupe) VALUES(?,?,?,?,?,?,?,?)",
                            (project, c["task_id"], mid, day, c["reason"], "open", now, f"{project}:{c['task_id']}:{mid}"))
        _notify(mid, "twin_claim", f"认领建议：{c['title']}", c["reason"], f"/app?project={project}#twin-claim-{sid}", now)
        made.append(sid)
    return made


def _notify(mid, type_, title, body, link, now):
    prefs = notify.effective(mid)
    if not prefs["types"].get(type_, True):
        return
    at = notify.deliver_time(now, prefs)
    with store.project_scope("default"):
        store.run("INSERT INTO notifications(member_id,project,signal_id,type,severity,title,body,link,items,n_items,"
                  "created_at,deliver_at,channel_status,digest,day) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,0,'')",
                  (mid, store.project_id(), None, type_, "info", title, body[:300], link,
                   json.dumps([{"title": title, "body": body[:300], "link": link}], ensure_ascii=False), 1, now, at,
                   json.dumps({"site": "delayed" if at > now else "delivered", "desktop": "pending" if prefs["channels"]["desktop"] else "off"})))


_last_tick: dict = {}


def tick(now=None):
    """巡检（每个项目作用域内调用，每个项目 10 分钟一次）：为开启了认领建议的成员生成建议。"""
    now = float(now if now is not None else time.time())
    if store.team_id() == "legacy":
        return []
    key = (store.team_id(), store.project_id())
    if now - _last_tick.get(key, 0) < 600:
        return []
    _last_tick[key] = now
    with store.project_scope("default"):
        members = [m["id"] for m in store.rows("SELECT id FROM members WHERE role IN ('admin','member')")]
    made = []
    for mid in members:
        try:
            made += suggest_claims(mid, now)
        except Exception:
            log.exception("Twin claim suggestions failed")
    return made


# ---------------- 接口：只有本人 ----------------
@bp.get("/api/me/twin")
@member_required()
def twin_home():
    project = store.project_id()
    with store.project_scope("default"):
        preps = store.rows("SELECT task_id,source,created FROM twin_preps WHERE member_id=? AND project=? ORDER BY created DESC LIMIT 10",
                           (g.me["id"], project))
        sugg = store.rows("SELECT id,task_id,reason,state,created FROM twin_suggestions WHERE member_id=? AND project=? AND state='open' "
                          "ORDER BY id DESC LIMIT 10", (g.me["id"], project))
        drafts = store.rows("SELECT id,state,created,sent_at FROM twin_handovers WHERE member_id=? ORDER BY id DESC LIMIT 5", (g.me["id"],))
    titles = {t["id"]: t["title"] for t in store.rows("SELECT id,title FROM tasks")}
    for x in preps + sugg:
        x["title"] = titles.get(x["task_id"], "")
    day = _today(g.me["id"], time.time())
    mine, team = _calls_today(g.me["id"], day)
    return ok(settings=settings(g.me["id"]), preps=preps, suggestions=sugg, handovers=drafts,
              calls_today=mine, team_calls_today=team, team_quota=team_quota())


@bp.post("/api/me/twin/settings")
@member_required()
def twin_settings():
    d = request.get_json(silent=True) or {}
    cur = settings(g.me["id"])
    for k in ("prep", "claim", "precheck", "handover"):
        if k in d:
            cur[k] = bool(d[k])
    if "daily_calls" in d:
        try:
            cur["daily_calls"] = int(d["daily_calls"])
        except (TypeError, ValueError):
            return fail("每日模型调用上限应为 0 到 200 的整数")
        if not 0 <= cur["daily_calls"] <= 200:
            return fail("每日模型调用上限应为 0 到 200 的整数")
    with store.project_scope("default"):
        store.run("INSERT OR REPLACE INTO twin_prefs(member_id,prefs,updated_at) VALUES(?,?,?)", (g.me["id"], json.dumps(cur), time.time()))
    return ok(settings=cur)


@bp.post("/api/twin/team-quota")
@member_required(admin=True)
def twin_team_quota():
    try:
        q = int((request.get_json(silent=True) or {}).get("quota"))
    except (TypeError, ValueError):
        return fail("团队分身额度应为 0 到 5000 的整数（每天模型调用次数）")
    if not 0 <= q <= 5000:
        return fail("团队分身额度应为 0 到 5000 的整数（每天模型调用次数）")
    with store.project_scope("default"):
        store.set_cfg("twin_quota", q)
    return ok(quota=q)


@bp.get("/api/tasks/<int:tid>/prep")
@member_required()
def task_prep(tid):
    """准备包只给任务负责人本人。没有时按需生成（本人打开时）。"""
    t = store.row("SELECT assignee FROM tasks WHERE id=?", (tid,))
    if not t or t["assignee"] != g.me["id"]:
        return fail("准备包只有任务负责人本人可以查看", 404)
    p = prep_for(store.project_id(), tid, g.me["id"])
    if not p or request.args.get("refresh"):
        p = make_prep(store.project_id(), tid, g.me["id"])
    if not p:
        return fail("你关闭了开工准备包，可以在个人设置 → AI 工作分身里打开", 409)
    return ok(prep=p)


@bp.post("/api/me/twin/suggestions/<int:sid>/<action>")
@member_required()
def suggestion_decide(sid, action):
    """确认认领：此时才调用现有的认领流程；忽略：只关掉建议。"""
    if action not in ("accept", "dismiss"):
        return fail("操作无效", 404)
    with store.project_scope("default"):
        s = store.row("SELECT * FROM twin_suggestions WHERE id=? AND member_id=? AND state='open'", (sid, g.me["id"]))
    if not s or s["project"] != store.project_id():
        return fail("这条建议已处理或不属于你", 404)
    if action == "accept":
        import tasks as T
        import task_lifecycle
        node, run = T.requested_executor()
        try:
            with store.tx() as db:
                task_lifecycle.claim_task_in_tx(db, s["task_id"], g.me, node=node, run=run, source="hub", review=False,
                                                allow_takeover=False, require_live_heartbeat=bool(node or run), now=time.time())
        except task_lifecycle.LifecycleError as e:
            return fail(e.message, e.status)
    with store.project_scope("default"):
        store.run("UPDATE twin_suggestions SET state=? WHERE id=?", ("accepted" if action == "accept" else "dismissed", sid))
    return ok(task_id=s["task_id"])


PRECHECK_PROMPT = ("你是员工的 AI 工作分身，在提交前帮他按验收条件逐项预检。根据验收条件、执行说明和改动的文件名（JSON），只输出 JSON："
                   '{"items":[{"criterion":"","verdict":"ok|risk","reason":""}]}。证据不足时判 risk 并说明缺什么。不要编造。')


def _rule_precheck(accept, note, files):
    hay = (note + " " + " ".join(files)).lower()
    items = []
    for c in accept:
        words = [w for w in re.findall(r"[a-z0-9_]{3,}|[一-鿿]{2,}", c.lower())]
        hit = [w for w in words if w in hay]
        items.append({"criterion": c, "verdict": "ok" if hit else "risk",
                      "reason": f"执行说明或改动文件里提到了「{hit[0]}」" if hit else "执行说明和改动文件里找不到这一条的证据，提交前再核对一下"})
    return items


@bp.post("/api/tasks/<int:tid>/precheck")
@member_required()
def precheck(tid):
    """交付前自审：结果只给本人看，存在分身自己的表里，不写审核记录，也不影响正式审核。"""
    t = store.row("SELECT id,title,accept,last_note,assignee FROM tasks WHERE id=?", (tid,))
    if not t or t["assignee"] != g.me["id"]:
        return fail("只有任务负责人本人可以预检", 404)
    if not settings(g.me["id"])["precheck"]:
        return fail("你关闭了交付前自审，可以在个人设置 → AI 工作分身里打开", 409)
    note = str((request.get_json(silent=True) or {}).get("note") or t["last_note"] or "")[:3000]
    files = [r["path"] for r in store.rows("SELECT path FROM files WHERE task_id=? AND deleted=0 ORDER BY updated_at DESC LIMIT 50", (tid,))]
    accept = [x.strip() for x in str(t["accept"] or "").splitlines() if x.strip()][:15]
    items, source = _rule_precheck(accept, note, files), "rules"
    text = model(g.me["id"], "precheck", PRECHECK_PROMPT, {"验收条件": accept, "执行说明": note, "改动的文件": files})
    if text:
        try:
            got = json.loads(text[text.find("{"): text.rfind("}") + 1]).get("items") or []
            got = [{"criterion": str(x.get("criterion") or "")[:300], "verdict": "risk" if x.get("verdict") == "risk" else "ok",
                    "reason": str(x.get("reason") or "")[:300]} for x in got if isinstance(x, dict)]
            if len(got) == len(accept):
                items, source = got, "model"
        except (ValueError, TypeError, AttributeError):
            pass
    with store.project_scope("default"):
        store.run("INSERT INTO twin_prechecks(project,task_id,member_id,items,source,created) VALUES(?,?,?,?,?,?)",
                  (store.project_id(), tid, g.me["id"], json.dumps(items, ensure_ascii=False), source, time.time()))
    return ok(items=items, source=source, risky=sum(1 for x in items if x["verdict"] == "risk"),
              note="预检结果只有你能看到，不进入审核记录。可以修改后再交，也可以直接提交。")


HANDOVER_PROMPT = ("你是员工的 AI 工作分身。根据手上任务的进度、未完成的验收项和相关约定（JSON），写一份简洁的中文交接说明，"
                   "分“手上任务与进度”“未完成事项”“相关约定”“注意事项”四段。只依据给出的内容，不要编造，不超过 500 字。")


def handover_facts(mid):
    tasks = store.rows("SELECT id,title,status,progress,accept,last_note,deps FROM tasks WHERE assignee=? AND status IN ('todo','doing','review','blocked')", (mid,))
    ids = [t["id"] for t in tasks]
    contracts = store.rows("SELECT title,state,version FROM contracts WHERE state IN ('proposed','agreed') AND task_id IN (%s)"
                           % ",".join("?" * len(ids)), ids) if ids else []
    return {"tasks": [{"id": t["id"], "title": t["title"], "status": t["status"], "progress": t["progress"], "note": str(t["last_note"] or "")[:200],
                       "open_items": [x.strip() for x in str(t["accept"] or "").splitlines() if x.strip()][:6]} for t in tasks],
            "contracts": [{"title": c["title"], "state": c["state"], "version": c["version"]} for c in contracts]}


def render_handover(f):
    st = {"todo": "未开始", "doing": "进行中", "review": "待审核", "blocked": "受阻"}
    lines = ["手上任务与进度："] + [f"· 「{t['title']}」{st.get(t['status'], t['status'])} {t['progress']}%" + (f"，最近说明：{t['note']}" if t["note"] else "") for t in f["tasks"]]
    lines += ["未完成事项："] + [f"· 「{t['title']}」：" + "；".join(t["open_items"]) for t in f["tasks"] if t["open_items"]]
    if f["contracts"]:
        lines += ["相关约定："] + [f"· 「{c['title']}」v{c['version']}（{'已确认' if c['state'] == 'agreed' else '待确认'}）" for c in f["contracts"]]
    lines.append("注意事项：接手前请先看各任务的最近说明和验收条件。")
    return "\n".join(lines)


@bp.post("/api/me/twin/handover")
@member_required()
def handover_draft():
    if not settings(g.me["id"])["handover"]:
        return fail("你关闭了交接说明，可以在个人设置 → AI 工作分身里打开", 409)
    f = handover_facts(g.me["id"])
    if not f["tasks"]:
        return fail("你手上没有未完成的任务，不需要交接", 409)
    text = model(g.me["id"], "handover", HANDOVER_PROMPT, f, max_tokens=900)
    source = "model" if text else "rules"
    text = text or render_handover(f)
    with store.project_scope("default"):
        hid = store.run("INSERT INTO twin_handovers(member_id,project,data,text,state,created) VALUES(?,?,?,?,?,?)",
                        (g.me["id"], store.project_id(), json.dumps(f, ensure_ascii=False), text, "draft", time.time()))
    return ok(id=hid, text=text, source=source)


def _handover(hid):
    with store.project_scope("default"):
        return store.row("SELECT * FROM twin_handovers WHERE id=?", (hid,))


@bp.get("/api/twin/handovers/<int:hid>")
@member_required()
def handover_get(hid):
    """本人随时可看；接收人只有在本人发出之后才能看。"""
    h = _handover(hid)
    if not h or not (h["member_id"] == g.me["id"] or (h["state"] == "sent" and h["to_member"] == g.me["id"])):
        return fail("没有找到这份交接说明", 404)
    return ok(handover={k: h[k] for k in ("id", "member_id", "project", "text", "state", "created", "sent_at", "to_member")})


@bp.post("/api/me/twin/handover/<int:hid>/send")
@member_required()
def handover_send(hid):
    """本人确认后才发出：发给团队负责人或指定的接手人（同团队成员）。"""
    import projects
    h = _handover(hid)
    if not h or h["member_id"] != g.me["id"]:
        return fail("没有找到这份交接说明", 404)
    d = request.get_json(silent=True) or {}
    to = d.get("to_member") or projects.owner_id()
    to_row = store.row("SELECT id FROM members WHERE id=? AND role IN ('admin','member')", (to,))
    if not to_row or to_row["id"] == g.me["id"]:
        return fail("请选择团队负责人或接手的成员")
    text = str(d.get("text") or h["text"]).strip()[:4000]
    with store.project_scope("default"):
        store.run("UPDATE twin_handovers SET text=?,state='sent',to_member=?,sent_at=? WHERE id=?", (text, to_row["id"], time.time(), hid))
    _notify(to_row["id"], "twin_handover", f"{g.me['name']} 的交接说明", text[:200], f"/app?project={h['project']}#handover-{hid}", time.time())
    return ok()
