"""第 32 步：智能体身份卡与履历。

智能体是有负责人的组织成员：本地 Agent（agent_nodes）、员工分身（twin_prefs）、外部工具接入（mcp_tokens / account_mcp_tokens）。
- 身份只存一份（agents 表，共享库），履历从 agent_actions、tasks、events、usage 实时汇总，不手工填写；
- 智能体的每个写动作都记录“智能体 + 负责人”；负责人离开或被停用时名下智能体自动暂停；
- 智能体不能审核、验收或修改权限，全部在服务端判断。
"""
import json
import re
import time

import store
from auth import fail, member_required, ok
from flask import Blueprint, g, request

bp = Blueprint("agents", __name__)

SCHEMA = '''
CREATE TABLE IF NOT EXISTS agents(id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
  owner INTEGER NOT NULL, kind TEXT NOT NULL, tags TEXT NOT NULL DEFAULT '[]', task_types TEXT NOT NULL DEFAULT '[]',
  scope TEXT NOT NULL DEFAULT '[]', quota_cny REAL NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'active',
  paused_reason TEXT NOT NULL DEFAULT '', created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS agent_actions(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, agent_id INTEGER NOT NULL,
  owner INTEGER NOT NULL, project TEXT NOT NULL DEFAULT 'default', task_id INTEGER, method TEXT NOT NULL, path TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_agent_actions_agent ON agent_actions(agent_id, ts);
'''
KINDS = {"local": "本地 Agent", "twin": "员工分身", "mcp": "外部工具接入"}
SCOPES = ("read", "execute", "submit", "chat", "files")   # 权限范围只能是负责人权限的子集
# 只能由人做：审核、验收、改权限与团队设置
HUMAN_ONLY = re.compile(r"^/api/("
                        r"human/submissions/\d+/review|papers/sections/\d+/review|papers/\d+/repro/accept|"
                        r"papers/suggestions/\d+/accept|memory/\d+/review|agents/experiences/\d+/review|"
                        r"engine/strategies/[^/]+/review|tasks/\d+/accept-items|tasks/\d+/confirm|"
                        r"team/members/\d+|admin/members|enterprise/roles|features|policy|agents/\d+"
                        r")$")
TASK_PATH = re.compile(r"^/api/tasks/(\d+)(/|$)")


def _db():
    with store.project_scope("default"):
        c = store.conn()
    c.executescript(SCHEMA)
    try:
        import agent_exchange
        c.executescript(agent_exchange.SCHEMA)
    except Exception:
        pass
    return c


def _j(v, d):
    try:
        x = json.loads(v or "")
        return x if isinstance(x, type(d)) else d
    except (TypeError, ValueError):
        return d


# ---------- 迁移：现有本地 Agent、分身与外部工具接入自动生成智能体（可重复执行） ----------

def migrate():
    now, made = time.time(), 0
    c = _db()
    try:
        members = {r["id"]: dict(r) for r in c.execute("SELECT id,name,role FROM members")}
        rows = []
        try:
            nodes = list(c.execute("SELECT id,member_id,name,capabilities FROM agent_nodes"))
        except Exception:
            nodes = []
        for n in nodes:
            m = members.get(n["member_id"])
            if m:
                caps = _j(n["capabilities"], [])
                rows.append(("node:" + n["id"], (n["name"] or "").strip() or f"{m['name']}的本地 Agent", m["id"], "local",
                             json.dumps([str(x)[:30] for x in caps if isinstance(x, str)][:20], ensure_ascii=False)))
        for t in c.execute("SELECT member_id FROM mcp_tokens"):
            if m := members.get(t["member_id"]):
                rows.append((f"mcp:member:{m['id']}", f"{m['name']}的外部工具接入", m["id"], "mcp", "[]"))
        try:
            for t in c.execute("SELECT member_id FROM twin_prefs"):
                if m := members.get(t["member_id"]):
                    rows.append((f"twin:{m['id']}", f"{m['name']}的工作分身", m["id"], "twin", "[]"))
        except Exception:   # 老库没有分身表
            pass
        rows += _account_mcp_rows(members)
        for source, name, owner, kind, tags in rows:
            cur = c.execute("INSERT OR IGNORE INTO agents(source,name,owner,kind,tags,scope,created) VALUES(?,?,?,?,?,?,?)",
                            (source, name[:60], owner, kind, tags, json.dumps(list(SCOPES)), now))
            made += cur.rowcount or 0
        gone = [mid for mid, m in members.items() if m["role"] not in ("admin", "member")]
        for mid in gone:
            c.execute("UPDATE agents SET status='paused',paused_reason='负责人已离开团队' WHERE owner=? AND status!='paused'", (mid,))
        c.commit()
    finally:
        c.close()
    return made


def _account_mcp_rows(members):
    try:
        import accounts
        team = store.team_id()
        with accounts.registry() as r:
            q = r.execute("SELECT t.account,m.member FROM account_mcp_tokens t JOIN memberships m ON m.account=t.account AND m.team=?",
                          (team,)).fetchall()
        return [(f"mcp:account:{x['account']}", f"{members[x['member']]['name']}的外部工具接入（账号）", x["member"], "mcp", "[]")
                for x in q if x["member"] in members]
    except Exception:
        return []


def pause_for_owner(member_id, reason="负责人已离开团队"):
    """负责人被移除或离开团队时调用：名下智能体全部暂停（在当前团队作用域内）。"""
    c = _db()
    try:
        c.execute("UPDATE agents SET status='paused',paused_reason=? WHERE owner=?", (reason, member_id))
        c.commit()
    finally:
        c.close()


# ---------- 请求识别、拦截与动作记录（由 auth.member_required 调用） ----------

def request_source(member):
    node = request.headers.get("X-Agent-Node", "")[:64]
    if node:
        return "node:" + node
    src = getattr(g, "mcp_source", "")
    if src:
        return src
    if getattr(g, "mcp_auth", False):
        return f"mcp:member:{member['id']}"
    return ""


def find(source, member):
    c = _db()
    try:
        a = c.execute("SELECT * FROM agents WHERE source=?", (source,)).fetchone()
        if not a:
            kind = "local" if source.startswith("node:") else "mcp"
            name = f"{member['name']}的{'本地 Agent' if kind == 'local' else '外部工具接入'}"
            c.execute("INSERT OR IGNORE INTO agents(source,name,owner,kind,scope,created) VALUES(?,?,?,?,?,?)",
                      (source, name[:60], member["id"], kind, json.dumps(list(SCOPES)), time.time()))
            c.commit()
            a = c.execute("SELECT * FROM agents WHERE source=?", (source,)).fetchone()
        return dict(a) if a else None
    finally:
        c.close()


def guard(member):
    """返回 None 表示放行；返回响应表示拒绝。只对智能体请求生效，人发起的请求不受影响。"""
    source = request_source(member)
    if not source:
        g.agent = None
        return None
    a = find(source, member)
    g.agent = a
    if not a:
        return None
    if a["owner"] != member["id"]:
        return fail("智能体与负责人不匹配，已拒绝", 403, reason_code="agent_owner_mismatch")
    write = request.method not in ("GET", "HEAD", "OPTIONS")
    if write and HUMAN_ONLY.match(request.path):
        return fail("审核、验收和权限修改只能由人完成，智能体不能操作", 403, reason_code="agent_human_only")
    if a["status"] == "paused":
        return fail(f"智能体「{a['name']}」已暂停（{a['paused_reason'] or '负责人暂停'}），请联系负责人", 409,
                    reason_code="agent_paused")
    if write:
        m = TASK_PATH.match(request.path)
        c = _db()
        try:
            c.execute("INSERT INTO agent_actions(ts,agent_id,owner,project,task_id,method,path) VALUES(?,?,?,?,?,?,?)",
                      (time.time(), a["id"], member["id"], store.project_id(), int(m.group(1)) if m else None,
                       request.method, request.path[:200]))
            c.commit()
        finally:
            c.close()
    return None


# ---------- 履历：全部从原始记录汇总 ----------

def resume(agent):
    c = _db()
    try:
        acts = [dict(r) for r in c.execute("SELECT project,task_id,ts FROM agent_actions WHERE agent_id=?", (agent["id"],))]
    finally:
        c.close()
    by_project = {}
    for x in acts:
        if x["task_id"]:
            by_project.setdefault(x["project"], set()).add(x["task_id"])
    claimed = done = rework = first_pass = 0
    cost = 0.0
    for pid, tids in by_project.items():
        with store.project_scope(pid):
            for tid in sorted(tids):
                t = store.row("SELECT status FROM tasks WHERE id=?", (tid,))
                if not t:
                    continue
                claimed += 1
                kinds = [e["kind"] for e in store.rows("SELECT kind FROM events WHERE task_id=? ORDER BY id", (tid,))]
                back = sum(1 for a, b in zip(kinds, kinds[1:]) if a == "review" and b == "doing")
                rework += back
                if t["status"] == "done":
                    done += 1
                    first_pass += 0 if back else 1
        with store.project_scope("default"):
            for tid in tids:
                r = store.row("SELECT COALESCE(SUM(cost),0) AS s FROM usage WHERE member_id=? AND path=?",
                              (agent["owner"], f"/projects/{pid}/tasks/{tid}/model"))
                cost += float(r["s"] or 0) if r else 0.0
    return {"claimed": claimed, "done": done, "rework": rework,
            "first_pass_rate": round(first_pass * 100 / done) if done else None,
            "cost_cny": round(cost, 4), "last_active": max((x["ts"] for x in acts), default=None)}


def card(a, members=None):
    members = members or {}
    return {"id": a["id"], "name": a["name"], "kind": a["kind"], "kind_name": KINDS.get(a["kind"], a["kind"]),
            "owner": a["owner"], "owner_name": members.get(a["owner"], ""), "tags": _j(a["tags"], []),
            "task_types": _j(a["task_types"], []), "scope": _j(a["scope"], []), "quota_cny": a["quota_cny"],
            "status": a["status"], "paused_reason": a["paused_reason"], "resume": resume(a)}


def executor_label(task_id):
    """任务详情的执行者：“智能体名 · 负责人”；没有智能体动作时返回空串。"""
    c = _db()
    try:
        r = c.execute("SELECT a.name,m.name AS owner FROM agent_actions x JOIN agents a ON a.id=x.agent_id "
                      "JOIN members m ON m.id=a.owner WHERE x.project=? AND x.task_id=? ORDER BY x.id DESC LIMIT 1",
                      (store.project_id(), task_id)).fetchone()
        return f"{r['name']} · {r['owner']}" if r else ""
    finally:
        c.close()


@bp.get("/api/agents")
@member_required()
def agents_list():
    migrate()
    c = _db()
    try:
        members = {r["id"]: r["name"] for r in c.execute("SELECT id,name FROM members")}
        rows = [dict(r) for r in c.execute("SELECT * FROM agents ORDER BY status, owner, id")]
    finally:
        c.close()
    return ok(agents=[card(a, members) for a in rows], kinds=KINDS, scopes=list(SCOPES))


@bp.get("/api/tasks/<int:tid>/executor")
@member_required()
def task_executor(tid):
    return ok(label=executor_label(tid))


@bp.post("/api/agents/<int:aid>")
@member_required()
def agent_update(aid):
    """负责人或管理员修改智能体。权限范围只能收窄；额度不超过负责人剩余额度。智能体本身不能调用（HUMAN_ONLY）。"""
    d = request.get_json(silent=True) or {}
    c = _db()
    try:
        a = c.execute("SELECT * FROM agents WHERE id=?", (aid,)).fetchone()
        if not a:
            return fail("智能体不存在", 404)
        if g.me["id"] != a["owner"] and g.me["role"] != "admin":
            return fail("只有负责人或管理员可以修改智能体", 403)
        owner = c.execute("SELECT role,budget_cny,spent_cny FROM members WHERE id=?", (a["owner"],)).fetchone()
        sets = {}
        if "name" in d:
            name = str(d["name"] or "").strip()[:60]
            if not name:
                return fail("请填写智能体名称")
            sets["name"] = name
        for k in ("tags", "task_types"):
            if k in d:
                if not isinstance(d[k], list):
                    return fail("标签需要是列表")
                sets[k] = json.dumps([str(x).strip()[:30] for x in d[k] if str(x).strip()][:20], ensure_ascii=False)
        if "scope" in d:
            if not isinstance(d["scope"], list) or not set(d["scope"]) <= set(_j(a["scope"], [])):
                return fail("权限范围只能比现在更窄，不能扩大")
            sets["scope"] = json.dumps([s for s in SCOPES if s in d["scope"]])
        if "quota_cny" in d:
            try:
                q = float(d["quota_cny"])
            except (TypeError, ValueError):
                return fail("额度需要是数字")
            left = max(0.0, float(owner["budget_cny"] or 0) - float(owner["spent_cny"] or 0)) if owner else 0.0
            if q < 0 or (float(owner["budget_cny"] or 0) > 0 and q > left):
                return fail(f"额度不能超过负责人剩余额度（¥{left:.2f}）")
            sets["quota_cny"] = q
        if "status" in d:
            if d["status"] not in ("active", "paused"):
                return fail("状态只能是启用或暂停")
            if d["status"] == "active" and (not owner or owner["role"] not in ("admin", "member")):
                return fail("负责人已离开团队，不能重新启用", 409)
            sets["status"], sets["paused_reason"] = d["status"], "" if d["status"] == "active" else "负责人暂停"
        if sets:
            c.execute("UPDATE agents SET " + ",".join(f"{k}=?" for k in sets) + " WHERE id=?", (*sets.values(), aid))
            c.commit()
        a = dict(c.execute("SELECT * FROM agents WHERE id=?", (aid,)).fetchone())
        members = {r["id"]: r["name"] for r in c.execute("SELECT id,name FROM members")}
    finally:
        c.close()
    return ok(agent=card(a, members))
