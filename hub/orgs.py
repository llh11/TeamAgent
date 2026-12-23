"""组织层与老板驾驶舱（第 19 步）。

- 组织在团队之上：名称、所有者（老板）、组织管理员。一个团队最多属于一个组织；没有加入组织的团队行为完全不变。
- 加入需要双方确认：组织按团队编号发出邀请，团队所有者在团队设置里同意。团队可以随时退出，退出后组织立即读不到该团队。
- 组织数据都存放在账号注册库（accounts.sqlite3），团队数据仍按团队隔离存储；组织层每次请求都重新检查团队是否仍属于该组织。
- 组织层只读：进度汇总、风险信号（第 10、13 步）、简报（第 14 步）、用量与费用汇总、成员活跃度汇总、TokenDance 余额。
  读不到：对话原文、代码、文件内容、个人草稿、任何密钥、TokenDance 账户细节。返回前统一经过 _safe 字段清单。
- 组织角色本身不是团队成员：组织令牌 og_<组织>_<随机> 调用任何团队接口一律 403（accounts.route_team 统一拦截）。
- 第 10 步信号的 audience 启用 org_owner：只有组织级高风险信号（项目整体延期、费用超支、关键成员长期缺席）推给老板。
- 组织简报：每日 / 每周汇总各团队（规则模板，不调用模型），送达站内、群机器人和已验证的邮箱。
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re
import secrets
import time
from zoneinfo import ZoneInfo

from flask import Blueprint, g, request, send_from_directory

import accounts
import store
from auth import fail, member_required, ok

log = logging.getLogger(__name__)
bp = Blueprint("org", __name__)
TZ = ZoneInfo("Asia/Shanghai")
H, DAY = 3600, 86400
RISK_TYPES = ("deadline_risk", "blocked_chain", "contract_unconfirmed", "no_device", "review_backlog", "member_silent",
              "deadline_near", "cost_anomaly")
RANK = {"high": 3, "warn": 2, "info": 1}
# 组织接口可以返回的字段（白名单之外的键一律丢弃；测试逐项检查）
FORBIDDEN_KEYS = {"token", "relay_key", "password", "webhook", "secret", "bot_secret", "smtp_password", "api_key", "key",
                  "text", "body_raw", "content", "messages", "code", "files", "draft", "detail", "last_note", "raw_usage"}
DEFAULT_SETTINGS = {"daily": {"on": True, "at": "21:30"}, "weekly": {"on": True, "weekday": 6, "at": "20:30"}}


def registry(write=False):
    """组织表放在账号注册库里（建表语句在 accounts.SCHEMA）。"""
    return accounts.registry(write)


def _row(c, sql, args=()):
    r = c.execute(sql, args).fetchone()
    return dict(r) if r else None


def _rows(c, sql, args=()):
    return [dict(r) for r in c.execute(sql, args).fetchall()]


# ---------------- 身份 ----------------
ORG_TOKEN = re.compile(r"og_([a-f0-9]{32})_[a-f0-9]{32}")


def _bearer():
    h = request.headers.get("Authorization", "")
    return h[7:].strip() if h.lower().startswith("bearer ") else ""


def _caller():
    """组织令牌或账号登录会话。返回 (account_id, 限定组织 或 None)。"""
    tok = _bearer()
    m = ORG_TOKEN.fullmatch(tok)
    if m:
        with registry() as c:
            r = _row(
                c,
                "SELECT t.org, t.account FROM org_tokens t "
                "JOIN accounts a ON a.id = t.account "
                "LEFT JOIN account_signin_blocks b ON b.account = t.account "
                "WHERE t.digest=? AND t.expires>? AND b.account IS NULL",
                (accounts.digest(tok), time.time()),
            )
        return (r["account"], r["org"]) if r else (None, None)
    a = accounts.current_account()
    return (a["id"], None) if a else (None, None)


def org_role(c, oid, account):
    o = _row(c, "SELECT * FROM orgs WHERE id=?", (oid,))
    if not o:
        return None, None
    if o["owner_account"] == account:
        return o, "owner"
    if _row(c, "SELECT 1 FROM org_admins WHERE org=? AND account=?", (oid, account)):
        return o, "admin"
    return o, None


def _org_access(oid, owner_only=False):
    """统一的组织访问检查。返回 (org, role, account) 或 flask 响应。"""
    account, limited = _caller()
    if not account:
        return None, fail("请先登录账号", 401)
    if limited and limited != oid:
        return None, fail("没有这个组织的访问权限", 403)
    with registry() as c:
        o, role = org_role(c, oid, account)
    if not role or (owner_only and role != "owner"):
        return None, fail("没有这个组织的访问权限" if not role else "只有组织所有者可以这样做", 403)
    return (o, role, account), None


def org_teams(oid):
    with registry() as c:
        return [r["team"] for r in _rows(c, "SELECT team FROM org_teams WHERE org=? ORDER BY joined", (oid,)) if accounts.team_alive(r["team"])]


def team_org(tid):
    with registry() as c:
        r = _row(c, "SELECT org FROM org_teams WHERE team=?", (tid,))
    return r["org"] if r else None


def _safe(value):
    """组织接口返回前的字段清单：去掉任何可能含原文或密钥的键（递归）。"""
    if isinstance(value, dict):
        return {k: _safe(v) for k, v in value.items() if k not in FORBIDDEN_KEYS}
    if isinstance(value, list):
        return [_safe(v) for v in value]
    return value


# ---------------- 团队聚合（只读） ----------------
def _week_bounds(now):
    t = dt.datetime.fromtimestamp(now, TZ)
    day = t.replace(hour=0, minute=0, second=0, microsecond=0)
    week = day - dt.timedelta(days=t.weekday())
    month = day.replace(day=1)
    return week.timestamp(), (week - dt.timedelta(days=7)).timestamp(), month.timestamp()


def _count(value):
    """依据里的影响范围可能是数量，也可能是任务编号列表（阻塞链）。"""
    if isinstance(value, (list, tuple, dict)):
        return len(value)
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return 0


def _signal_text(s):
    import notify
    import radar  # noqa: F401  规则的提醒类型已登记
    from types import SimpleNamespace
    ev = json.loads(s.get("evidence") or "{}")
    title, body = notify._text(SimpleNamespace(type=s["type"], evidence=ev))
    acts = json.loads(s.get("actions") or "[]")
    import actions
    nxt = next((actions.ACTIONS[a["name"]]["label"] for a in acts if a.get("name") in actions.ACTIONS), "")
    return {"id": s["id"], "type": s["type"], "severity": s["severity"], "title": title, "basis": body, "next": nxt,
            "impact": _count(ev.get("downstream")) or _count(ev.get("tasks")) or _count(ev.get("need_min")),
            "org_level": "org_owner" in json.loads(s.get("audience") or "[]"), "created_at": s["created_at"]}


def team_summary(tid, now=None):
    """一个团队的汇总：每个进行中项目的进度、截止、最严重风险与依据、本周花费与趋势；团队的月度费用、预算、成员活跃度、简报。"""
    import projects
    now = float(now if now is not None else time.time())
    week, last_week, month = _week_bounds(now)
    out = {"team": tid, "projects": []}
    with store.team_scope(tid):
        with store.project_scope("default"):
            cfg = store.conf()
            out["name"] = cfg.get("team_name") or cfg.get("project_name") or "团队"
            budget = float(cfg.get("total_budget") or 0)
            month_cost = float(store.row("SELECT COALESCE(SUM(cost),0) AS c FROM usage WHERE ts>=?", (month,))["c"] or 0)
            week_cost = float(store.row("SELECT COALESCE(SUM(cost),0) AS c FROM usage WHERE ts>=?", (week,))["c"] or 0)
            members = store.rows("SELECT id FROM members WHERE role IN ('admin','member')")
            sigs = store.rows("SELECT id,type,project,severity,audience,evidence,actions,created_at FROM signals WHERE state='open' AND type IN (%s)"
                              % ",".join("?" * len(RISK_TYPES)), RISK_TYPES)
            briefs = store.rows("SELECT id,kind,created_at FROM briefs WHERE state='ready' ORDER BY id DESC LIMIT 3")
            td = cfg.get("tokendance_health") or {}
        active = set()
        for p in projects.listing():
            with store.project_scope(p["id"]):
                for sql in ("SELECT DISTINCT member_id AS m FROM events WHERE ts>=? AND member_id IS NOT NULL",
                            "SELECT DISTINCT member_id AS m FROM messages WHERE ts>=? AND member_id IS NOT NULL"):
                    active.update(r["m"] for r in store.rows(sql, (now - 7 * DAY,)))
            if p.get("state", "active") != "active":
                continue
            with store.project_scope(p["id"]):
                pcfg = store.conf()
                tasks = store.rows("SELECT status,finished_at FROM tasks WHERE status!='cancelled'")
            total, done = len(tasks), sum(1 for t in tasks if t["status"] == "done")
            this_w = sum(1 for t in tasks if t["status"] == "done" and float(t["finished_at"] or 0) >= week)
            last_w = sum(1 for t in tasks if t["status"] == "done" and last_week <= float(t["finished_at"] or 0) < week)
            with store.project_scope("default"):
                pcost = float(store.row("SELECT COALESCE(SUM(cost),0) AS c FROM usage WHERE ts>=? AND path LIKE ?",
                                        (week, f"/projects/{p['id']}/%"))["c"] or 0)
            mine = sorted((_signal_text(s) for s in sigs if s["project"] == p["id"]), key=lambda x: (-RANK[x["severity"]], -x["impact"]))
            top = mine[0] if mine else None
            out["projects"].append({
                "id": p["id"], "name": p["name"], "progress": round(done * 100 / total) if total else 0, "tasks": total, "done": done,
                "deadline_ts": pcfg.get("deadline_ts"), "risk": top["severity"] if top else "none",
                "risk_title": top["title"] if top else "", "risk_basis": top["basis"] if top else "", "risks": len(mine),
                "week_cost": round(pcost, 2), "done_this_week": this_w, "done_last_week": last_w,
                "trend": "better" if this_w > last_w else "worse" if this_w < last_w else "flat"})
    out.update(month_cost=round(month_cost, 2), week_cost=round(week_cost, 2), budget=round(budget, 2),
               members=len(members), active_members=len(active & {m["id"] for m in members}),
               tokendance_balance=td.get("balance"),
               signals=sorted((dict(_signal_text(s), project=s["project"]) for s in sigs), key=lambda x: (-RANK[x["severity"]], -x["impact"])),
               briefs=[{"id": b["id"], "kind": b["kind"], "created_at": b["created_at"]} for b in briefs])
    return out


def cockpit(oid, now=None):
    now = float(now if now is not None else time.time())
    teams, failed = [], 0
    for t in org_teams(oid):   # 一个团队的数据有问题时只跳过它，不让整个总览打不开
        try:
            teams.append(team_summary(t, now))
        except Exception:
            failed += 1
            log.exception("Org summary failed for team %s", t)
    rows, top = [], []
    for t in teams:
        for p in t["projects"]:
            rows.append(dict(p, team=t["team"], team_name=t["name"]))
        for s in t["signals"]:
            if s["severity"] in ("high", "warn"):
                pname = next((p["name"] for p in t["projects"] if p["id"] == s["project"]), "")
                top.append(dict(s, team=t["team"], team_name=t["name"], project_name=pname))
    total = sum(p["tasks"] for p in rows)
    done = sum(p["done"] for p in rows)
    month_cost = round(sum(t["month_cost"] for t in teams), 2)
    budget = round(sum(t["budget"] for t in teams), 2)
    top.sort(key=lambda x: (-RANK[x["severity"]], -int(x["org_level"]), -x["impact"], -float(x["created_at"] or 0)))
    status = {"projects": len(rows), "progress": round(done * 100 / total) if total else 0, "tasks": total, "done": done,
              "high_risk_projects": sum(1 for p in rows if p["risk"] == "high"), "month_cost": month_cost, "budget": budget,
              "budget_pct": round(month_cost * 100 / budget) if budget > 0 else None, "teams": len(teams),
              "members": sum(t["members"] for t in teams), "active_members": sum(t["active_members"] for t in teams)}
    return {"status": status, "projects": rows, "attention": top[:3], "failed_teams": failed,
            "teams": [{k: t[k] for k in ("team", "name", "month_cost", "week_cost", "budget", "members", "active_members",
                                         "tokendance_balance", "briefs")} for t in teams]}


# ---------------- 组织与成员关系 ----------------
@bp.get("/org")
def org_page():
    import os
    return send_from_directory(os.path.join(os.path.dirname(os.path.abspath(__file__)), "web"), "org.html")


@bp.get("/api/orgs")
def my_orgs():
    account, limited = _caller()
    if not account:
        return fail("请先登录账号", 401)
    with registry() as c:
        rows = _rows(c, "SELECT o.id,o.name,o.owner_account FROM orgs o WHERE o.owner_account=? "
                        "UNION SELECT o.id,o.name,o.owner_account FROM orgs o JOIN org_admins a ON a.org=o.id WHERE a.account=?", (account, account))
    items = [{"id": r["id"], "name": r["name"], "role": "owner" if r["owner_account"] == account else "admin"}
             for r in rows if not limited or r["id"] == limited]
    return ok(orgs=items, my_teams=[] if limited else _owned_teams(account))


def _owned_teams(account):
    """本人是所有者的团队，以及各自属于哪个组织。"""
    with registry() as c:
        joined = {r["team"]: r["org"] for r in _rows(c, "SELECT team,org FROM org_teams")}
    return [{"id": t["id"], "name": t["name"], "org": joined.get(t["id"])} for t in accounts.account_teams(account) if t["owner"]]


def _add_owned(oid, account, ids):
    """把本人拥有的团队直接放进组织：所有者就是本人，不需要再走一遍邀请和同意。"""
    mine = {t["id"]: t for t in _owned_teams(account)}
    added = []
    for tid in dict.fromkeys(str(x) for x in (ids if isinstance(ids, list) else [])[:50]):
        if tid not in mine or mine[tid]["org"]:
            continue
        with registry() as c:
            m = _row(c, "SELECT member FROM memberships WHERE team=? AND account=?", (tid, account))
        with registry(True) as c:
            c.execute("INSERT OR IGNORE INTO org_teams(team,org,joined,approved_by) VALUES(?,?,?,?)", (tid, oid, time.time(), m["member"]))
            c.execute("UPDATE org_invites SET state='cancelled',decided=? WHERE team=? AND state='pending'", (time.time(), tid))
        with store.team_scope(tid):
            store.event(m["member"], "settings", "团队所有者把团队加入了组织")
        added.append(tid)
    return added


@bp.post("/api/orgs/<oid>/my-teams")
@accounts.account_required
def add_my_teams(oid):
    got, err = _org_access(oid)
    if err:
        return err
    added = _add_owned(oid, g.account["id"], (request.get_json(silent=True) or {}).get("team_ids"))
    return ok(added=added) if added else fail("请选择你拥有、且还没有加入其他组织的团队")


@bp.post("/api/orgs")
@accounts.account_required
def create_org():
    name = str((request.get_json(silent=True) or {}).get("name") or "").strip()
    if not 1 <= len(name) <= 60:
        return fail("组织名称需要 1 到 60 个字")
    oid = secrets.token_hex(16)
    with registry(True) as c:
        if len(_rows(c, "SELECT id FROM orgs WHERE owner_account=?", (g.account["id"],))) >= 5:
            return fail("一个账号最多创建 5 个组织", 409)
        c.execute("INSERT INTO orgs(id,name,owner_account,created) VALUES(?,?,?,?)", (oid, name, g.account["id"], time.time()))
    _add_owned(oid, g.account["id"], (request.get_json(silent=True) or {}).get("team_ids"))
    return ok(org={"id": oid, "name": name, "role": "owner"})


@bp.post("/api/orgs/<oid>/enter")
def enter_org(oid):
    """账号登录后换取组织令牌（og_…，7 天有效）。组织令牌只能访问 /api/orgs/…，调用团队接口一律 403。"""
    a = accounts.current_account()
    if not a:
        return fail("请先登录账号", 401)
    with registry(True) as c:
        _, role = org_role(c, oid, a["id"])
        if not role:
            return fail("没有这个组织的访问权限", 403)
        tok = f"og_{oid}_{secrets.token_hex(16)}"
        c.execute("INSERT INTO org_tokens(digest,org,account,created,expires) VALUES(?,?,?,?,?)",
                  (accounts.digest(tok), oid, a["id"], time.time(), time.time() + 7 * DAY))
    return ok(token=tok, role=role)


@bp.post("/api/orgs/<oid>/admins")
def set_admin(oid):
    got, err = _org_access(oid, owner_only=True)
    if err:
        return err
    d = request.get_json(silent=True) or {}
    username = str(d.get("username") or "").strip()
    with registry(True) as c:
        a = _row(c, "SELECT id FROM accounts WHERE username=?", (username,))
        if not a:
            return fail("没有找到这个账号，请核对用户名", 404)
        if d.get("remove"):
            c.execute("DELETE FROM org_admins WHERE org=? AND account=?", (oid, a["id"]))
        elif a["id"] != got[2]:
            c.execute("INSERT OR IGNORE INTO org_admins(org,account,created) VALUES(?,?,?)", (oid, a["id"], time.time()))
        admins = _rows(c, "SELECT a.username,a.name FROM org_admins x JOIN accounts a ON a.id=x.account WHERE x.org=?", (oid,))
    return ok(admins=admins)


@bp.post("/api/orgs/<oid>/invites")
def invite_team(oid):
    """组织邀请团队（按团队编号）。团队所有者在团队设置 → 组织里同意后才加入。"""
    got, err = _org_access(oid)
    if err:
        return err
    tid = str((request.get_json(silent=True) or {}).get("team_id") or "").strip().lower()
    if not re.fullmatch(r"[a-f0-9]{32}", tid) or not accounts.team_alive(tid):
        return fail("没有找到这个团队，请让团队所有者在团队设置 → 组织里复制团队编号", 404)
    with registry(True) as c:
        if _row(c, "SELECT org FROM org_teams WHERE team=?", (tid,)):
            return fail("这个团队已经属于一个组织；需要团队先退出原组织", 409)
        if _row(c, "SELECT id FROM org_invites WHERE org=? AND team=? AND state='pending'", (oid, tid)):
            return fail("已经邀请过这个团队，等待团队所有者确认", 409)
        c.execute("INSERT INTO org_invites(org,team,state,invited_by,created) VALUES(?,?,?,?,?)", (oid, tid, "pending", got[2], time.time()))
    return ok()


@bp.get("/api/orgs/<oid>")
def org_detail(oid):
    got, err = _org_access(oid)
    if err:
        return err
    o, role, _ = got
    with registry() as c:
        invites = _rows(c, "SELECT id,team,state,created FROM org_invites WHERE org=? AND state='pending' ORDER BY id DESC", (oid,))
        admins = _rows(c, "SELECT a.username,a.name FROM org_admins x JOIN accounts a ON a.id=x.account WHERE x.org=?", (oid,))
    return ok(org={"id": oid, "name": o["name"], "role": role}, invites=invites, admins=admins, settings=org_settings(oid))


@bp.get("/api/orgs/<oid>/cockpit")
def cockpit_api(oid):
    _, err = _org_access(oid)
    if err:
        return err
    a = accounts.current_account()   # 本人也在的团队，可以从总览直接进入工作台
    with registry() as c:
        mine = {r["team"] for r in _rows(c, "SELECT team FROM memberships WHERE account=?", (a["id"],))} if a else set()
    return ok(enterable=sorted(mine), **_safe(cockpit(oid)))


@bp.get("/api/orgs/<oid>/teams/<tid>/projects/<pid>")
def project_overview(oid, tid, pid):
    """只读的项目概览（不是团队工作台）：进度、状态分布、截止、风险与依据、近期完成的任务标题、本周花费。"""
    _, err = _org_access(oid)
    if err:
        return err
    if tid not in org_teams(oid) or not re.fullmatch(r"default|[a-f0-9]{32}", pid):
        return fail("这个团队不在组织里，或已经退出组织", 404)
    summary = team_summary(tid)
    p = next((x for x in summary["projects"] if x["id"] == pid), None)
    if not p:
        return fail("没有找到这个项目", 404)
    with store.team_scope(tid), store.project_scope(pid):
        counts = {r["status"]: r["n"] for r in store.rows("SELECT status, COUNT(*) AS n FROM tasks GROUP BY status")}
        recent = [r["title"] for r in store.rows("SELECT title FROM tasks WHERE status='done' ORDER BY finished_at DESC LIMIT 5")]
    return ok(**_safe({"team": {"id": tid, "name": summary["name"]}, "project": p, "status_counts": counts, "recent_done": recent,
                       "signals": [s for s in summary["signals"] if s["project"] == pid]}))


@bp.get("/api/orgs/<oid>/notifications")
def org_notifications(oid):
    got, err = _org_access(oid)
    if err:
        return err
    with registry() as c:
        rows = _rows(c, "SELECT id,team,kind,severity,title,summary,link,created_at,is_read FROM org_notifications "
                        "WHERE org=? AND account=? ORDER BY id DESC LIMIT 50", (oid, got[2]))
        briefs = _rows(c, "SELECT id,kind,period,summary,created_at FROM org_briefs WHERE org=? ORDER BY id DESC LIMIT 14", (oid,))
    return ok(items=rows, briefs=briefs)


@bp.get("/api/orgs/<oid>/briefs/<int:bid>")
def org_brief(oid, bid):
    _, err = _org_access(oid)
    if err:
        return err
    with registry() as c:
        b = _row(c, "SELECT id,kind,period,data,summary,created_at FROM org_briefs WHERE id=? AND org=?", (bid, oid))
    if not b:
        return fail("没有找到这份组织简报", 404)
    b["data"] = json.loads(b["data"] or "{}")
    return ok(brief=_safe(b))


def org_settings(oid):
    with registry() as c:
        r = _row(c, "SELECT conf FROM org_settings WHERE org=?", (oid,))
    raw = json.loads(r["conf"]) if r else {}
    out = json.loads(json.dumps(DEFAULT_SETTINGS))
    for k in out:
        if isinstance(raw.get(k), dict):
            out[k].update({x: raw[k][x] for x in out[k] if x in raw[k]})
    return out


@bp.post("/api/orgs/<oid>/settings")
def org_settings_set(oid):
    _, err = _org_access(oid, owner_only=True)
    if err:
        return err
    d, cur = request.get_json(silent=True) or {}, org_settings(oid)
    for k in ("daily", "weekly"):
        x = d.get(k)
        if not isinstance(x, dict):
            continue
        if "on" in x:
            cur[k]["on"] = bool(x["on"])
        if "at" in x:
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(x["at"])):
                return fail("时间格式应为 HH:MM，例如 21:30")
            cur[k]["at"] = str(x["at"])
        if k == "weekly" and "weekday" in x:
            if str(x["weekday"]) not in "0123456" or len(str(x["weekday"])) != 1:
                return fail("每周哪天应为 0（周一）到 6（周日）")
            cur[k]["weekday"] = int(x["weekday"])
    with registry(True) as c:
        c.execute("INSERT OR REPLACE INTO org_settings(org,conf) VALUES(?,?)", (oid, json.dumps(cur)))
    return ok(settings=cur)


# ---------------- 团队一侧：同意加入、退出 ----------------
def _team_owner():
    import projects
    return g.me["id"] == projects.owner_id()


@bp.get("/api/team/org")
@member_required()
def team_org_get():
    tid = store.team_id()
    with registry() as c:
        cur = _row(c, "SELECT o.id,o.name,t.joined FROM org_teams t JOIN orgs o ON o.id=t.org WHERE t.team=?", (tid,))
        invites = _rows(c, "SELECT i.id,o.name,i.created FROM org_invites i JOIN orgs o ON o.id=i.org WHERE i.team=? AND i.state='pending' "
                           "ORDER BY i.id DESC", (tid,))
    return ok(team_id=tid if _team_owner() else "", org=cur, invites=invites if _team_owner() else [], owner=_team_owner(),
              shares=["每个项目的进度汇总", "风险信号与依据", "团队简报", "用量和费用汇总", "成员活跃度汇总", "TokenDance 余额"],
              never=["对话原文", "代码与文件内容", "个人草稿", "任何密钥", "TokenDance 账户细节"])


@bp.post("/api/team/org/invites/<int:iid>/<action>")
@member_required(admin=True)
def team_org_decide(iid, action):
    if action not in ("accept", "decline"):
        return fail("操作无效", 404)
    if not _team_owner():
        return fail("只有团队所有者可以决定是否加入组织", 403)
    tid = store.team_id()
    with registry(True) as c:
        inv = _row(c, "SELECT * FROM org_invites WHERE id=? AND team=? AND state='pending'", (iid, tid))
        if not inv:
            return fail("这条邀请已处理或已失效", 404)
        if action == "accept":
            if _row(c, "SELECT org FROM org_teams WHERE team=?", (tid,)):
                return fail("团队已经属于一个组织，请先退出原组织", 409)
            c.execute("INSERT INTO org_teams(team,org,joined,approved_by) VALUES(?,?,?,?)", (tid, inv["org"], time.time(), g.me["id"]))
            c.execute("UPDATE org_invites SET state='cancelled',decided=? WHERE team=? AND state='pending' AND id!=?", (time.time(), tid, iid))
        c.execute("UPDATE org_invites SET state=?,decided=?,decided_by=? WHERE id=?",
                  ("accepted" if action == "accept" else "declined", time.time(), g.me["id"], iid))
    store.event(g.me["id"], "settings", "团队所有者同意加入组织" if action == "accept" else "团队所有者拒绝了组织邀请")
    return ok()


@bp.post("/api/team/org/leave")
@member_required(admin=True)
def team_org_leave():
    """退出组织：立即生效，组织之后的每次请求都读不到这个团队。"""
    if not _team_owner():
        return fail("只有团队所有者可以让团队退出组织", 403)
    with registry(True) as c:
        c.execute("DELETE FROM org_teams WHERE team=?", (store.team_id(),))
    store.event(g.me["id"], "settings", "团队退出了组织")
    return ok()


# ---------------- 组织级信号推给老板 ----------------
def forward_signals(project, created, now=None):
    """proactive.save 新建信号后调用：audience 含 org_owner 的才推给组织所有者（站内 + 邮件 + 组织群机器人）。"""
    picked = [(sid, s) for sid, s in created if "org_owner" in (s.audience or [])]
    if not picked or store.team_id() == "legacy":
        return 0
    oid = team_org(store.team_id())
    if not oid:
        return 0
    now = float(now if now is not None else time.time())
    import notify
    from types import SimpleNamespace
    with registry(True) as c:
        o = _row(c, "SELECT owner_account,name FROM orgs WHERE id=?", (oid,))
        n = 0
        for sid, s in picked:
            title, body = notify._text(SimpleNamespace(type=s.type, evidence=s.evidence))
            cur = c.execute("INSERT OR IGNORE INTO org_notifications(org,account,team,signal_id,kind,severity,title,summary,link,created_at,dedupe) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (oid, o["owner_account"], store.team_id(), sid, "signal", s.severity,
                                                              title, body[:300], f"/org#project-{store.team_id()}-{project}", now,
                                                              f"signal:{oid}:{store.team_id()}:{sid}"))
            n += cur.rowcount or 0
    return n


# ---------------- 组织简报 ----------------
def _period(kind, now):
    t = dt.datetime.fromtimestamp(now, TZ)
    day = t.replace(hour=0, minute=0, second=0, microsecond=0)
    if kind == "weekly":
        start = day - dt.timedelta(days=t.weekday())
        return f"weekly:{start:%Y-%m-%d}", f"{start.month} 月 {start.day} 日至 {t.month} 月 {t.day} 日"
    return f"daily:{day:%Y-%m-%d}", f"{t.month} 月 {t.day} 日"


def brief_data(oid, kind, now):
    """汇总各团队，不重复列出细节：每个团队一行（项目数、进度、风险数、费用），以及全组织最需要关注的 3 件事。"""
    c = cockpit(oid, now)
    teams = []
    for t in c["teams"]:
        ps = [p for p in c["projects"] if p["team"] == t["team"]]
        teams.append({"name": t["name"], "projects": len(ps), "high_risk": sum(1 for p in ps if p["risk"] == "high"),
                      "progress": round(sum(p["progress"] for p in ps) / len(ps)) if ps else 0,
                      "cost": t["week_cost"] if kind == "weekly" else t["month_cost"]})
    return {"kind": kind, "label": _period(kind, now)[1], "status": c["status"], "teams": teams,
            "attention": [{"team": a["team_name"], "project": a["project_name"], "title": a["title"], "basis": a["basis"], "next": a["next"]}
                          for a in c["attention"]]}


def render_brief(data):
    s = data["status"]
    lines = [f"{'组织周报' if data['kind'] == 'weekly' else '组织日报'}（{data['label']}）",
             f"进行中项目 {s['projects']} 个，整体进度 {s['progress']}%，高风险项目 {s['high_risk_projects']} 个；"
             f"本月 AI 费用 {s['month_cost']} 元" + (f"，预算使用 {s['budget_pct']}%" if s["budget_pct"] is not None else "") + "。"]
    for t in data["teams"]:
        lines.append(f"· {t['name']}：{t['projects']} 个项目，平均进度 {t['progress']}%，高风险 {t['high_risk']} 个。")
    if data["attention"]:
        lines.append("最需要你关注：")
        lines += [f"{i + 1}. {a['team']} / {a['project']}：{a['title']}（{a['basis']}）" + (f" 建议：{a['next']}" if a["next"] else "")
                  for i, a in enumerate(data["attention"])]
    return "\n".join(lines)


def generate_brief(oid, kind, now):
    """period 唯一键抢占，多进程只生成一次。返回简报 ID 或 None。"""
    key = f"{oid}:{_period(kind, now)[0]}"
    with registry(True) as c:
        if _row(c, "SELECT id FROM org_briefs WHERE period=?", (key,)):
            return None
        c.execute("INSERT INTO org_briefs(org,period,kind,created_at) VALUES(?,?,?,?)", (oid, key, kind, now))
        bid = _row(c, "SELECT id FROM org_briefs WHERE period=?", (key,))["id"]
    data = brief_data(oid, kind, now)
    text = render_brief(data)
    with registry(True) as c:
        c.execute("UPDATE org_briefs SET data=?,summary=? WHERE id=?", (json.dumps(data, ensure_ascii=False), text, bid))
        o = _row(c, "SELECT owner_account FROM orgs WHERE id=?", (oid,))
        title = f"{'组织周报' if kind == 'weekly' else '组织日报'}：{data['label']}"
        c.execute("INSERT OR IGNORE INTO org_notifications(org,account,team,signal_id,kind,severity,title,summary,link,created_at,dedupe) "
                  "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (oid, o["owner_account"], "", bid, "brief", "info", title, text[:300], f"/org#brief-{bid}", now,
                                                    f"brief:{oid}:{bid}"))
        email = _row(c, "SELECT email FROM account_emails WHERE account=? AND verified IS NOT NULL", (o["owner_account"],))
    if email:
        from channels import mail
        if mail.available():
            try:
                mail.send_mail(email["email"], title, text + "\n\n在 TeamAgent 中查看：" + mail._origin() + f"/org#brief-{bid}")
            except Exception as e:  # noqa: BLE001 邮件失败不影响站内送达
                log.info("Org brief mail failed: %s", type(e).__name__)
    return bid


def _due(conf, kind, now):
    c = conf[kind]
    if not c.get("on"):
        return False
    t = dt.datetime.fromtimestamp(now, TZ)
    if kind == "weekly" and t.weekday() != int(c.get("weekday", 6)):
        return False
    hh, mm = (int(x) for x in str(c["at"]).split(":"))
    return (t.hour, t.minute) >= (hh, mm)


def tick(now=None):
    """recovery 巡检线程每轮调用一次（legacy 轮次）：到点生成组织简报。"""
    now = float(now if now is not None else time.time())
    made = []
    with registry() as c:
        orgs = [r["id"] for r in _rows(c, "SELECT id FROM orgs")]
    for oid in orgs:
        conf = org_settings(oid)
        for kind in ("weekly", "daily"):
            if not _due(conf, kind, now):
                continue
            try:
                bid = generate_brief(oid, kind, now)
            except Exception:
                log.exception("Org brief failed for org %s", oid[:8])
                continue
            if bid:
                made.append(bid)
    return made


def token_blocked(path):
    """accounts.route_team 调用：组织令牌只允许访问 /api/orgs/…。"""
    return not path.startswith("/api/orgs")

