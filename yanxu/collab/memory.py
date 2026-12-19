"""组织记忆（第 23 步）：经验自动沉淀为候选，负责人审核后入库，规划、开工准备包和新成员速览自动复用。

三个层级：
- 团队记忆（默认）：存放在团队库，只在本团队内可见；团队退出组织时随团队带走；
- 组织记忆：团队负责人提议、组织管理员批准后进入组织库（registry 的 org_memories），只对同一组织的团队可见；
  团队退出组织后立即看不到（可见性按当前所属组织实时判断）；
- 个人笔记：成员自己记录，只有本人可见。
候选来源：任务退回 2 次以上后通过、约定修改多轮后确认、项目完成、里程碑完成、第 22 步发现的高效做法。
候选由模型根据结构化数据起草（用量标记“记忆”，每个团队每天有上限），模型不可用时使用规则模板；来源引用由系统附上，不依赖模型。
候选未经审核不会出现在检索、规划和准备包中。入库（通过、修改、个人笔记、提议到组织）前做敏感信息检测，命中则拒绝并说明原因。
检索：关键词（英文单词 + 中文二元组）与标签匹配，不引入向量数据库或其他外部服务。
保鲜：记录引用次数、最近引用和最近一次被确认有用的时间；90 天没被引用或被标记“已过时”的条目降低权重并提示负责人复核。
"""
from __future__ import annotations

import json
import logging
import re
import time

from flask import Blueprint, g, request

import notify
import store
from auth import fail, member_required, ok

log = logging.getLogger(__name__)
bp = Blueprint("memory", __name__)
STALE_DAYS = 90
DRAFTS_PER_DAY = 20
KIND_LABEL = {"rework": "常见坑", "contract": "约定习惯", "project": "关键决定", "milestone": "关键决定", "practice": "高效做法", "note": "个人笔记"}
for key, label, group in (("memory_candidate", "记忆候选", "{n} 条记忆候选待审核"), ("memory_review", "记忆复核", "{n} 条记忆需要复核"),
                          ("team_digest", "团队速览", "团队速览")):
    notify.register_type(key, label, group)

# 敏感信息：密钥、令牌、私钥、口令赋值，以及手机号、身份证号、邮箱等个人隐私
SENSITIVE = [
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}"), "疑似模型或平台密钥（sk-…）"),
    (re.compile(r"\b(?:tm|og|rk|mt)_[A-Za-z0-9_]{16,}"), "疑似 TeamAgent 令牌"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "疑似云服务访问密钥"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), "疑似 GitHub 令牌"),
    (re.compile(r"\bxox[abpr]-[A-Za-z0-9\-]{10,}"), "疑似聊天机器人令牌"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "私钥内容"),
    (re.compile(r"(?i)(?:password|passwd|secret|api[_-]?key|access[_-]?token|token)\s*[:=]\s*['\"]?[^\s'\"]{6,}"), "口令或密钥赋值"),
    (re.compile(r"(?:密码|口令|密钥|秘钥)\s*[:：=是为]\s*\S{4,}"), "口令或密钥"),
    (re.compile(r"https://(?:open\.feishu\.cn|oapi\.dingtalk\.com|qyapi\.weixin\.qq\.com)/\S*(?:hook|send)\S*"), "群机器人 Webhook 地址"),
    (re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), "手机号"),
    (re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"), "身份证号"),
    (re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"), "邮箱地址"),
]


def sensitive(*texts):
    """命中时返回原因（不回显命中的内容），否则 None。"""
    for text in texts:
        for rx, why in SENSITIVE:
            if rx.search(str(text or "")):
                return f"内容里有{why}，记忆中不能保存密钥和个人隐私。请删掉这部分后再保存。"
    return None


def _json(raw, default):
    try:
        v = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return default
    return v if isinstance(v, type(default)) else default


def _tags(raw):
    items = raw if isinstance(raw, list) else re.split(r"[,，、\s]+", str(raw or ""))
    out = []
    for t in items:
        t = str(t).strip()[:20]
        if t and t not in out:
            out.append(t)
    return out[:8]


def terms(text):
    """检索词：英文/数字单词（≥2 个字符）+ 中文二元组。"""
    s = str(text or "").lower()
    out = set(w for w in re.findall(r"[a-z0-9_]{2,}", s))
    for run in re.findall(r"[一-鿿]+", s):
        out.update(run[i:i + 2] for i in range(max(1, len(run) - 1)))
    return out


# ---------------- 读取（含可见性） ----------------
def _org():
    import orgs as org
    return org.team_org(store.team_id())


def _org_rows(sql, args=()):
    import accounts
    import orgs as org
    with accounts.registry() as c:
        return org._rows(c, sql, args)


def _view(r, level):
    return {"id": r["id"], "level": level, "title": r["title"], "body": r["body"], "tags": _json(r["tags"], []),
            "sources": _json(r["sources"], []), "state": r["state"], "refs": int(r["refs"] or 0), "last_ref": r["last_ref"],
            "last_useful": r["last_useful"], "kind": r.get("kind") or "", "team": r.get("team"), "created": r.get("created")}


def visible(member_id, now=None):
    """当前成员能看到的已入库记忆：本团队记忆 + 本人笔记 + 当前所属组织的组织记忆。"""
    with store.project_scope("default"):
        rows = store.rows("SELECT * FROM memories WHERE state IN ('active','stale') AND (level='team' OR (level='personal' AND owner=?))",
                          (member_id,))
    out = [_view(r, r["level"]) for r in rows]
    oid = _org()
    if oid:
        out += [_view(r, "org") for r in _org_rows("SELECT * FROM org_memories WHERE org=? AND state IN ('active','stale')", (oid,))]
    return out


def weight(m, now):
    w = 1.0
    if m["state"] == "stale":
        w *= 0.3
    if now - float(m["last_ref"] or m.get("created") or now) > STALE_DAYS * 86400 and now - float(m["last_useful"] or 0) > STALE_DAYS * 86400:
        w *= 0.5
    return w


def search(member_id, q="", tag="", now=None, limit=20):
    now = float(now if now is not None else time.time())
    items = visible(member_id, now)
    qt = terms(q)
    out = []
    for m in items:
        if tag and tag not in m["tags"]:
            continue
        hay = terms(m["title"] + " " + m["body"]) | {t.lower() for t in m["tags"]}
        hits = len(qt & hay) + 2 * sum(1 for t in m["tags"] if t.lower() in str(q).lower()) if qt else 1
        if qt and not hits:
            continue
        m["score"] = round(hits * weight(m, now), 2)
        out.append(m)
    return sorted(out, key=lambda m: (-m["score"], -m["refs"]))[:limit]


def relevant(text, member_id=None, limit=3, now=None, min_hits=2):
    """规划和准备包用：按关键词重合挑出最相关的记忆，并记一次引用。"""
    now = float(now if now is not None else time.time())
    qt = terms(text)
    if not qt:
        return []
    scored = []
    for m in visible(member_id or 0, now):
        hits = len(qt & (terms(m["title"] + " " + m["body"]) | {t.lower() for t in m["tags"]}))
        if hits >= min_hits:
            scored.append((hits * weight(m, now), m))
    top = [m for _, m in sorted(scored, key=lambda x: -x[0])[:limit]]
    for m in top:
        bump(m, now)
    return top


def bump(m, now, useful=False):
    col = "refs=refs+1,last_ref=?" if not useful else "last_useful=?"
    if m["level"] == "org":
        import accounts
        with accounts.registry(True) as c:
            c.execute(f"UPDATE org_memories SET {col} WHERE id=?", (now, m["id"]))
    else:
        with store.project_scope("default"):
            store.run(f"UPDATE memories SET {col} WHERE id=?", (now, m["id"]))


def brief_list(items):
    return [{"id": m["id"], "level": m["level"], "title": m["title"], "summary": m["body"][:200]} for m in items]


# ---------------- 候选生成 ----------------
DRAFT_PROMPT = ("你在为团队整理经验记忆。根据给出的结构化事实（JSON），只输出 JSON："
                '{"title":"不超过 30 字的标题","body":"不超过 300 字：做法 / 遇到的问题 / 解决办法，用 [S1] 这样的编号引用来源","tags":["2-4 个标签"]}。'
                "只依据给出的事实，不要编造，不要写入任何密钥、账号或个人联系方式。")


def _drafts_today(now):
    day0 = now - now % 86400
    with store.project_scope("default"):
        return store.row("SELECT COUNT(*) n FROM memories WHERE source='model' AND created>=?", (day0,))["n"]


def _model(facts, now):
    if _drafts_today(now) >= DRAFTS_PER_DAY:
        return None
    import llm
    token = llm.USAGE_TAG.set("memory")
    try:
        raw = str(llm.chat([{"role": "system", "content": DRAFT_PROMPT}, {"role": "user", "content": json.dumps(facts, ensure_ascii=False, default=str)}],
                           max_tokens=600, temperature=0.2, timeout=60, total=90) or "")
        d = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
        title, body = str(d.get("title") or "").strip()[:60], str(d.get("body") or "").strip()[:1200]
        return (title, body, _tags(d.get("tags"))) if title and body else None
    except Exception as e:  # noqa: BLE001 模型不可用或输出不合格时用模板
        log.info("Memory draft fell back to template: %s", type(e).__name__)
        return None
    finally:
        llm.USAGE_TAG.reset(token)


def candidate(kind, dedupe, title, body, tags, sources, facts, now, use_model=True):
    """生成一条候选（已存在则跳过）。返回新 id 或 None。来源引用必须非空。"""
    if not sources:
        return None
    with store.project_scope("default"):
        if store.row("SELECT id FROM memories WHERE dedupe=?", (dedupe,)):
            return None
    source = "template"
    got = _model({"facts": facts, "sources": [f"S{i + 1}：{s['label']}" for i, s in enumerate(sources)]}, now) if use_model else None
    if got and not sensitive(got[0], got[1]):
        title, body, mtags = got
        tags, source = _tags(tags + mtags), "model"
    flag = sensitive(title, body) or ""
    with store.project_scope("default"):
        try:
            mid = store.run("INSERT INTO memories(level,owner,state,kind,title,body,tags,sources,source,flag,refs,created,updated,dedupe) "
                            "VALUES('team',NULL,'candidate',?,?,?,?,?,?,?,0,?,?,?)",
                            (kind, title[:60], body[:2000], json.dumps(_tags(tags), ensure_ascii=False),
                             json.dumps(sources, ensure_ascii=False), source, flag, now, now, dedupe))
        except Exception:   # 并发进程已生成同一候选（dedupe 唯一）
            return None
    _notify_admins("memory_candidate", f"新的记忆候选：{title[:30]}", "团队负责人审核通过后才会进入团队记忆。", f"/app#memory-{mid}", now)
    return mid


def _notify_admins(type_, title, body, link, now):
    with store.project_scope("default"):
        admins = [r["id"] for r in store.rows("SELECT id FROM members WHERE role='admin'")]
    for a in admins:
        _notify(a, type_, title, body, link, now)


def _notify(mid, type_, title, body, link, now):
    prefs = notify.effective(mid)
    if not prefs["types"].get(type_, True):
        return
    at = notify.deliver_time(now, prefs)
    with store.project_scope("default"):
        store.run("INSERT INTO notifications(member_id,project,signal_id,type,severity,title,body,link,items,n_items,"
                  "created_at,deliver_at,channel_status,digest,day) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,0,'')",
                  (mid, "default", None, type_, "info", title, body[:300], link,
                   json.dumps([{"title": title, "body": body[:300], "link": link}], ensure_ascii=False), 1, now, at,
                   json.dumps({"site": "delayed" if at > now else "delivered", "desktop": "pending" if prefs["channels"]["desktop"] else "off"})))


def _src(kind, project, ident, label):
    anchor = {"task": "task", "contract": "contract", "review": "task", "project": "", "milestone": "", "report": ""}[kind]
    link = f"/app?project={project}" + (f"#{anchor}-{ident}" if anchor else "") if project else ""
    return {"kind": kind, "project": project, "id": ident, "label": label, "link": link}


def scan_project(pid, pname, state, now):
    """一个项目里的候选：退回 2 次以上后通过的任务、修改多轮后确认的约定、已完成的项目。"""
    made = []
    with store.project_scope(pid):
        ev = store.rows("SELECT task_id,kind,msg FROM events WHERE task_id IS NOT NULL AND kind IN ('todo','doing','review','done','blocked') ORDER BY id")
        last, rounds, reasons = {}, {}, {}
        for e in ev:
            if last.get(e["task_id"]) == "review" and e["kind"] in ("doing", "todo"):
                rounds[e["task_id"]] = rounds.get(e["task_id"], 0) + 1
                if e["msg"]:
                    reasons.setdefault(e["task_id"], []).append(str(e["msg"])[:200])
            last[e["task_id"]] = e["kind"]
        ids = [t for t, n in rounds.items() if n >= 2]
        tasks = store.rows("SELECT id,title,detail,accept,skill,last_note,review_result FROM tasks WHERE status='done' AND id IN (%s)"
                           % ",".join("?" * len(ids)), ids) if ids else []
        contracts = store.rows("SELECT id,task_id,title,body,version,note FROM contracts WHERE state='agreed' AND version>=3")
        versions = {c["id"]: store.rows("SELECT version,title,ts FROM contract_versions WHERE contract_id=? ORDER BY version", (c["id"],))
                    for c in contracts}
        stats = store.row("SELECT COUNT(*) n, SUM(CASE WHEN status='done' THEN 1 ELSE 0 END) d FROM tasks WHERE status!='cancelled'")
        multi = store.rows("SELECT id,title,version FROM contracts WHERE version>1 ORDER BY version DESC LIMIT 5")
    for t in tasks:
        review = _json(t["review_result"], {})
        failed = [str(x.get("criterion") or x.get("item") or x.get("reason") or "")[:120] for x in (review.get("items") or review.get("failed_items") or [])
                  if isinstance(x, dict) and not x.get("ok", False)]
        why = "；".join(([*reasons.get(t["id"], [])] + failed)[:4]) or "退回说明未记录"
        body = f"任务「{t['title']}」被退回 {rounds[t['id']]} 次后通过。返工原因：{why}。最后的解法：{str(t['last_note'] or '见任务交付说明')[:300]}。"
        src = [_src("task", pid, t["id"], f"任务 #{t['id']}「{t['title']}」"), _src("review", pid, t["id"], f"任务 #{t['id']} 的审核与退回记录")]
        made.append(candidate("rework", f"rework:{pid}:{t['id']}", f"返工经验：{t['title']}"[:60], body, ["返工", t["skill"] or "任务"], src,
                              {"任务": t["title"], "验收条件": t["accept"], "退回次数": rounds[t["id"]], "退回原因": why, "最后说明": t["last_note"]}, now))
    for c in contracts:
        hist = "；".join(f"v{v['version']}「{v['title']}」" for v in versions[c["id"]]) or f"共 {c['version']} 版"
        body = f"约定「{c['title']}」经过 {int(c['version']) - 1} 轮修改后确认。最终约定：{str(c['body'] or '')[:500]}。修改过程：{hist}。" + \
               (f"修改原因：{str(c['note'])[:200]}。" if c["note"] else "")
        src = [_src("contract", pid, c["id"], f"约定 #{c['id']}「{c['title']}」v{c['version']}")] + \
              ([_src("task", pid, c["task_id"], f"任务 #{c['task_id']}")] if c["task_id"] else [])
        made.append(candidate("contract", f"contract:{pid}:{c['id']}:{c['version']}", f"接口约定：{c['title']}"[:60], body, ["约定", "接口"], src,
                              {"约定": c["title"], "最终内容": str(c["body"] or "")[:800], "版本": hist, "说明": c["note"]}, now))
    if state == "completed":
        rw = [f"#{t}" for t, n in rounds.items() if n]
        body = f"项目「{pname}」已完成：共 {stats['n']} 个任务，完成 {stats['d'] or 0} 个；" + \
               (f"发生过退回的任务 {len(rw)} 个（{'、'.join(rw[:8])}）；" if rw else "没有任务被退回；") + \
               ("改过多版的约定：" + "、".join("「%s」v%s" % (m["title"], m["version"]) for m in multi) + "。" if multi else "约定没有反复修改。")
        made.append(candidate("project", f"project:{pid}", f"项目经验：{pname}"[:60], body, ["项目复盘"], [_src("project", pid, pid, f"项目「{pname}」")],
                              {"项目": pname, "任务数": stats["n"], "完成": stats["d"], "退回任务": rw, "多版约定": [m["title"] for m in multi]}, now))
    return [m for m in made if m]


def scan_milestones(now):
    """本团队负责的目标里，已完成的里程碑。"""
    oid = _org()
    if not oid:
        return []
    rows = _org_rows("SELECT m.id,m.title,m.due_ts,m.done_ts,g.name FROM goal_milestones m JOIN goals g ON g.id=m.goal "
                     "WHERE g.org=? AND g.owner_team=? AND m.done_ts IS NOT NULL", (oid, store.team_id()))
    made = []
    for m in rows:
        late = m["due_ts"] and float(m["done_ts"]) > float(m["due_ts"])
        body = f"目标「{m['name']}」的里程碑「{m['title']}」已完成，{'比计划晚 ' + str(round((float(m['done_ts']) - float(m['due_ts'])) / 86400, 1)) + ' 天' if late else '按期完成'}。"
        made.append(candidate("milestone", f"milestone:{m['id']}", f"里程碑经验：{m['title']}"[:60], body, ["里程碑"],
                              [_src("milestone", "", m["id"], f"目标「{m['name']}」里程碑「{m['title']}」")], {"目标": m["name"], "里程碑": m["title"], "延期": bool(late)}, now))
    return [x for x in made if x]


_last_practice: dict = {}


def scan_practices(now):
    """高效做法每天最多扫描一次（需要汇总整个团队的数据）。"""
    if now - _last_practice.get(store.team_id(), 0) < 86400:
        return []
    _last_practice[store.team_id()] = now
    import reports
    d = reports.team_rows()
    made = []
    for p in reports.skill_practices(d["tasks"], d["team_name"]):
        if p["first_pass_rate"] < 80:
            continue
        made.append(candidate("practice", f"practice:{p['skill']}", f"高效做法：「{p['skill']}」类任务"[:60], p["statement"] + "。可以推广这类任务的拆分和验收写法。",
                              ["高效做法", p["skill"]], [_src("report", "", p["skill"], "AI 效能与贡献报告：" + p["statement"])], p, now, use_model=False))
    return [x for x in made if x]


def review_due(now):
    """长期未引用或被标记过时的条目：提示负责人复核（每条只提示一次，复核后重新计时）。"""
    cut = now - STALE_DAYS * 86400
    with store.project_scope("default"):
        rows = store.rows("SELECT id,title FROM memories WHERE level='team' AND review_notified IS NULL AND "
                          "(state='stale' OR (state='active' AND COALESCE(last_ref,created)<? AND COALESCE(last_useful,0)<?))", (cut, cut))
        for r in rows:
            store.run("UPDATE memories SET review_notified=? WHERE id=?", (now, r["id"]))
    for r in rows:
        _notify_admins("memory_review", f"记忆需要复核：{r['title'][:30]}", "这条记忆长期没被引用或被标记为已过时，请确认是否仍然有效。", f"/app#memory-{r['id']}", now)
    return [r["id"] for r in rows]


_last_tick: dict = {}


def tick(now=None):
    """巡检（团队作用域，每个团队 10 分钟一次）。"""
    now = float(now if now is not None else time.time())
    tid = store.team_id()
    if tid == "legacy" or now - _last_tick.get(tid, 0) < 600:
        return []
    _last_tick[tid] = now
    import projects
    made = []
    for p in projects.listing():
        made += scan_project(p["id"], p["name"], p.get("state", "active"), now)
    made += scan_milestones(now) + scan_practices(now)
    review_due(now)
    return made


# ---------------- 新成员的团队速览 ----------------
def digest(member_id, now=None):
    """团队速览：约定习惯、常见坑、关键决定（只用已入库的团队记忆和组织记忆，规则生成）。"""
    now = float(now if now is not None else time.time())
    items = [m for m in visible(member_id, now) if m["level"] != "personal"]
    with store.project_scope("default"):
        kinds = {r["id"]: r["kind"] for r in store.rows("SELECT id,kind FROM memories WHERE level='team'")}
        cfg = store.conf()
    groups = {"约定习惯": [], "常见坑": [], "关键决定": []}
    for m in sorted(items, key=lambda m: (-weight(m, now), -m["refs"])):
        k = kinds.get(m["id"], "") if m["level"] == "team" else ""
        label = {"contract": "约定习惯", "rework": "常见坑"}.get(k, "关键决定")
        groups[label].append(m)
    lines = [f"欢迎加入「{cfg.get('team_name') or cfg.get('project_name') or '团队'}」。下面是团队记忆里最值得先看的内容："]
    for label, ms in groups.items():
        lines.append(f"{label}：" + ("；".join(f"「{m['title']}」{m['body'][:80]}" for m in ms[:3]) if ms else "暂时还没有。"))
    lines.append("更多内容可以在 团队设置 → 通知与提醒 → 团队记忆 里按关键词和标签检索。")
    text = "\n".join(lines)
    with store.project_scope("default"):
        store.run("DELETE FROM memory_digests WHERE member_id=?", (member_id,))
        store.run("INSERT INTO memory_digests(member_id,text,items,created) VALUES(?,?,?,?)",
                  (member_id, text, json.dumps([{"id": m["id"], "level": m["level"]} for ms in groups.values() for m in ms[:3]]), now))
    return text


def on_join(member_id, now=None):
    now = float(now if now is not None else time.time())
    digest(member_id, now)
    with store.project_scope("default"):
        has = store.row("SELECT 1 AS x FROM memory_digests WHERE member_id=? AND items!='[]'", (member_id,))
    if not has:   # 团队还没有记忆时不打扰新成员
        return
    _notify(member_id, "team_digest", "团队速览已生成", "团队的约定习惯、常见坑和关键决定，花两分钟先看看。", "/app#memory-digest", now)


# ---------------- 接口 ----------------
def _lead():
    import projects
    return g.me["role"] == "admin" or g.me["id"] == projects.owner_id()


def _local(mid):
    with store.project_scope("default"):
        return store.row("SELECT * FROM memories WHERE id=?", (mid,))


@bp.get("/api/memory")
@member_required()
def memory_search():
    q, tag = str(request.args.get("q") or "")[:100], str(request.args.get("tag") or "")[:20]
    return ok(items=search(g.me["id"], q, tag), org=bool(_org()))


@bp.get("/api/memory/candidates")
@member_required(admin=True)
def memory_candidates():
    with store.project_scope("default"):
        rows = store.rows("SELECT * FROM memories WHERE level='team' AND (state='candidate' OR (state IN ('active','stale') AND review_notified IS NOT NULL)) "
                          "ORDER BY created DESC LIMIT 50")
    return ok(items=[dict(_view(r, "team"), flag=r["flag"] or "", source=r["source"]) for r in rows], org=bool(_org()))


@bp.post("/api/memory/<int:mid>/review")
@member_required()
def memory_review(mid):
    """负责人审核候选或复核条目：approve（可同时修改，可提议到组织）/ discard。个人笔记由本人处理。"""
    d = request.get_json(silent=True) or {}
    action = d.get("action")
    r = _local(mid)
    if not r or r["state"] == "discarded" or (r["level"] == "personal" and r["owner"] != g.me["id"]):
        return fail("没有找到这条记忆", 404)
    if r["level"] == "team" and not _lead():
        return fail("只有团队负责人可以审核团队记忆", 403)
    if action not in ("approve", "discard"):
        return fail("操作应为 approve 或 discard")
    now = time.time()
    if action == "discard":
        with store.project_scope("default"):
            store.run("UPDATE memories SET state='discarded',reviewed_by=?,updated=? WHERE id=?", (g.me["id"], now, mid))
        return ok(state="discarded")
    title = str(d.get("title") or r["title"]).strip()[:60]
    body = str(d.get("body") or r["body"]).strip()[:2000]
    tags = _tags(d["tags"]) if "tags" in d else _json(r["tags"], [])
    why = sensitive(title, body, " ".join(tags))
    if why:
        return fail(why, 422)
    level = d.get("level") or "team"
    oid = _org() if level == "org" else None
    if level == "org" and (r["level"] != "team" or not oid):
        return fail("本团队没有加入组织，只能存为团队记忆" if not oid else "个人笔记不能提议为组织记忆")
    with store.project_scope("default"):
        store.run("UPDATE memories SET state='active',title=?,body=?,tags=?,flag='',reviewed_by=?,review_notified=NULL,last_useful=?,updated=? WHERE id=?",
                  (title, body, json.dumps(tags, ensure_ascii=False), g.me["id"], now, now, mid))
    if oid:
        import accounts
        with accounts.registry(True) as c:
            c.execute("DELETE FROM org_memories WHERE dedupe=? AND state='pending'", (f"{store.team_id()}:{mid}",))
            if not c.execute("SELECT id FROM org_memories WHERE dedupe=?", (f"{store.team_id()}:{mid}",)).fetchone():
                c.execute("INSERT INTO org_memories(org,team,title,body,tags,sources,state,refs,proposed_by,created,updated,dedupe) "
                          "VALUES(?,?,?,?,?,?,'pending',0,?,?,?,?)",
                          (oid, store.team_id(), title, body, json.dumps(tags, ensure_ascii=False), r["sources"], str(g.me["id"]), now, now,
                           f"{store.team_id()}:{mid}"))
    return ok(state="active", proposed_to_org=bool(oid))


@bp.post("/api/memory/notes")
@member_required()
def memory_note():
    d = request.get_json(silent=True) or {}
    title, body = str(d.get("title") or "").strip()[:60], str(d.get("body") or "").strip()[:2000]
    if not title or not body:
        return fail("请填写标题和内容")
    tags = _tags(d.get("tags"))
    why = sensitive(title, body, " ".join(tags))
    if why:
        return fail(why, 422)
    now = time.time()
    with store.project_scope("default"):
        nid = store.run("INSERT INTO memories(level,owner,state,kind,title,body,tags,sources,source,flag,refs,created,updated,dedupe) "
                        "VALUES('personal',?,'active','note',?,?,?,'[]','manual','',0,?,?,?)",
                        (g.me["id"], title, body, json.dumps(tags, ensure_ascii=False), now, now, f"note:{g.me['id']}:{now}"))
    return ok(id=nid)


@bp.post("/api/memory/<level>/<int:mid>/feedback")
@member_required()
def memory_feedback(level, mid):
    """成员反馈：useful（确认有用，刷新保鲜时间）/ outdated（标记已过时，降低权重并提示负责人复核）。"""
    d = request.get_json(silent=True) or {}
    m = next((x for x in visible(g.me["id"]) if x["level"] == level and x["id"] == mid), None)
    if not m:
        return fail("没有找到这条记忆", 404)
    now = time.time()
    if d.get("outdated"):
        if level == "org":
            import accounts
            with accounts.registry(True) as c:
                c.execute("UPDATE org_memories SET state='stale',updated=? WHERE id=?", (now, mid))
        else:
            with store.project_scope("default"):
                store.run("UPDATE memories SET state='stale',review_notified=NULL,updated=? WHERE id=?", (now, mid))
        return ok(state="stale")
    bump(m, now, useful=True)
    return ok(state=m["state"])


@bp.get("/api/memory/digest")
@member_required()
def memory_digest():
    with store.project_scope("default"):
        r = store.row("SELECT text,created FROM memory_digests WHERE member_id=?", (g.me["id"],))
    return ok(text=r["text"] if r else digest(g.me["id"]), created=r["created"] if r else time.time())


# ---------- 组织管理员：审批组织记忆 ----------
@bp.get("/api/orgs/<oid>/memories")
def org_memories(oid):
    import orgs as org
    got, err = org._org_access(oid)
    if err:
        return err
    rows = _org_rows("SELECT id,team,title,body,tags,state,refs,last_ref,last_useful,created FROM org_memories WHERE org=? AND state IN ('pending','active','stale') "
                     "ORDER BY created DESC LIMIT 100", (oid,))
    return ok(items=[dict(r, tags=_json(r["tags"], [])) for r in rows])


@bp.post("/api/orgs/<oid>/memories/<int:mid>/<action>")
def org_memory_decide(oid, mid, action):
    import accounts
    import orgs as org
    got, err = org._org_access(oid)
    if err:
        return err
    if action not in ("approve", "reject", "retire"):
        return fail("操作应为 approve / reject / retire")
    with accounts.registry(True) as c:
        r = org._row(c, "SELECT id,state FROM org_memories WHERE id=? AND org=?", (mid, oid))
        if not r:
            return fail("没有找到这条组织记忆", 404)
        state = {"approve": "active", "reject": "rejected", "retire": "rejected"}[action]
        c.execute("UPDATE org_memories SET state=?,approved_by=?,updated=?,last_useful=? WHERE id=?",
                  (state, got[2], time.time(), time.time() if state == "active" else None, mid))
    return ok(state=state)
