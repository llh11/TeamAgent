"""组织级模型与预算策略（第 24 步）。

两层策略：
- 组织策略（组织所有者和组织管理员修改）：「仅使用指定模型」、按用途指定模型、给各团队分配月度预算；
- 团队策略（团队所有者和管理员修改）：只能在组织允许的范围内进一步收紧，不能放宽（服务端拒绝）。
生效的允许范围 = 组织允许 ∩ 团队允许；按用途的模型（规划 / 执行 / 简报与日报 / 分身与记忆）必须在允许范围内。
拦截放在 Relay：Hub 保存后把允许的模型下发给 Relay（/admin/team-policy），Relay 对不在范围内的请求直接拒绝并说明，
不悄悄替换；Hub 的额度校验（/internal/authorize）再做一次同样的判断，防止下发失败时漏拦。
预算：组织给团队分配月度预算（团队也可自设更低的月度预算），团队内部继续用成员额度分配。
本月费用达到 80% 预警一次、100% 再提醒一次，推送给团队负责人和组织所有者；100% 时按团队设置：
只预警 / 降级到指定的更便宜模型（界面与提醒中写明）/ 暂停非关键调用（简报、日报、分身、记忆整理）。
TokenDance 团队另有授权限额和余额，界面同时显示，两者取先到者。每次修改策略或预算都记审计。
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import time

from flask import Blueprint, g, request

import notify
import store
from auth import fail, member_required, ok

log = logging.getLogger(__name__)
bp = Blueprint("policy", __name__)
PURPOSES = {"plan": "规划", "exec": "执行", "brief": "简报与日报", "twin": "分身与记忆"}
TAG_PURPOSE = {"brief": "brief", "daily": "brief", "twin": "twin", "memory": "twin", "advisor": "plan", "rework": "plan"}
NONCRITICAL = {"brief", "daily", "twin", "memory"}
ON_FULL = {"warn": "只预警", "downgrade": "降级到更便宜的模型", "pause": "暂停非关键调用（简报、日报、分身、记忆整理）"}
TEAM_DEFAULT = {"mode": "all", "models": [], "purpose": {}, "monthly_budget": 0.0, "on_full": "warn", "downgrade_to": ""}
for key, label, group in (("budget_alert", "预算预警", "{n} 条预算预警"),):
    notify.register_type(key, label, group)


def _json(raw, default):
    try:
        v = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return default
    return v if isinstance(v, type(default)) else default


def _models(raw):
    out = []
    for m in raw if isinstance(raw, list) else str(raw or "").replace("，", ",").split(","):
        m = str(m).strip()[:120]
        if m and m not in out:
            out.append(m)
    return out[:100]


def _clean(d, base):
    out = dict(base)
    if "mode" in d:
        out["mode"] = "only" if d["mode"] == "only" else "all"
    if "models" in d:
        out["models"] = _models(d["models"])
    if "purpose" in d and isinstance(d["purpose"], dict):
        out["purpose"] = {k: str(v).strip()[:120] for k, v in d["purpose"].items() if k in PURPOSES and str(v or "").strip()}
    if out["mode"] == "only" and not out["models"]:
        raise ValueError("选择「仅使用指定模型」时，至少勾选一个模型")
    return out


# ---------------- 读取 ----------------
def team_policy():
    with store.project_scope("default"):
        p = store.conf().get("model_policy") or {}
    return {**TEAM_DEFAULT, **(p if isinstance(p, dict) else {})}


def _registry_row(sql, args=()):
    import accounts
    import orgs as org
    with accounts.registry() as c:
        return org._row(c, sql, args)


def org_policy(oid):
    r = _registry_row("SELECT policy,team_budgets FROM org_policies WHERE org=?", (oid,)) if oid else None
    p = {"mode": "all", "models": [], "purpose": {}}
    if r:
        p.update(_json(r["policy"], {}))
    p["team_budgets"] = _json(r["team_budgets"], {}) if r else {}
    return p


def _team_org(tid):
    import orgs as org
    return org.team_org(tid) if tid and tid != "legacy" else None


def combine(op, tp, tid):
    allowed = list(op["models"]) if op and op["mode"] == "only" else None
    if tp["mode"] == "only":
        allowed = [m for m in tp["models"] if allowed is None or m in allowed]
    purpose = {**((op or {}).get("purpose") or {}), **(tp.get("purpose") or {})}
    purpose = {k: v for k, v in purpose.items() if allowed is None or v in allowed}
    org_budget = float(((op or {}).get("team_budgets") or {}).get(tid) or 0)
    own = float(tp.get("monthly_budget") or 0)
    budget = min(x for x in (org_budget, own) if x > 0) if org_budget > 0 or own > 0 else 0.0
    return {"allowed": allowed, "purpose": purpose, "monthly_budget": round(budget, 2),
            "budget_source": "org" if org_budget > 0 and (own <= 0 or org_budget <= own) else ("team" if own > 0 else ""),
            "on_full": tp.get("on_full") or "warn", "downgrade_to": tp.get("downgrade_to") or ""}


def effective(tid=None):
    tid = tid or store.team_id()
    oid = _team_org(tid)
    return dict(combine(org_policy(oid) if oid else None, team_policy(), tid), org=oid)


def denied(allowed):
    return "本团队仅允许使用：" + "、".join(allowed) + "。请改用其中的模型，或请团队负责人调整模型策略。"


def purpose_model(tag, eff=None):
    """按用途选模型：简报/日报、分身/记忆、规划（其余后台调用）。没有指定时返回空，沿用原来的模型。"""
    eff = eff or effective()
    return eff["purpose"].get(TAG_PURPOSE.get(tag or "", "plan"), "")


def push(tid):
    """把生效的允许范围下发给 Relay。失败时记录日志；Hub 侧的额度校验仍然会拦截。"""
    import admin
    with store.team_scope(tid):
        eff = effective(tid)
    try:
        admin.relay_call("/admin/team-policy", {"team": tid, "allowed": eff["allowed"] or []})
        return True
    except Exception as e:  # noqa: BLE001
        log.warning("Policy push to relay failed for team %s: %s", tid, type(e).__name__)
        return False


def audit(scope, oid, tid, actor, detail, c=None):
    if c is None:
        import accounts
        with accounts.registry(True) as c2:
            return audit(scope, oid, tid, actor, detail, c2)
    c.execute("INSERT INTO policy_audit(scope,org,team,actor,detail,ts) VALUES(?,?,?,?,?,?)",
              (scope, oid or "", tid or "", str(actor), json.dumps(detail, ensure_ascii=False)[:4000], time.time()))


def _save_org(c, oid, policy, budgets):
    c.execute("DELETE FROM org_policies WHERE org=?", (oid,))
    c.execute("INSERT INTO org_policies(org,policy,team_budgets,updated) VALUES(?,?,?,?)",
              (oid, json.dumps(policy, ensure_ascii=False), json.dumps(budgets), time.time()))


# ---------------- 预算 ----------------
def month_start(now):
    t = dt.datetime.fromtimestamp(now)
    return t.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp(), f"{t:%Y-%m}"


def budget_state(now=None, eff=None):
    now = float(now if now is not None else time.time())
    eff = eff or effective()
    start, month = month_start(now)
    with store.project_scope("default"):
        spent = float(store.row("SELECT COALESCE(SUM(cost),0) s FROM usage WHERE ts>=? AND payer IS NULL", (start,))["s"] or 0)
    budget = eff["monthly_budget"]
    ratio = spent / budget if budget > 0 else 0.0
    return {"month": month, "budget": budget, "spent": round(spent, 2), "ratio": round(ratio, 3),
            "level": "full" if budget > 0 and ratio >= 1 else "warn" if budget > 0 and ratio >= 0.8 else "ok"}


def alert(st, eff, now):
    """80% 与 100% 各提醒一次（按月）；推送给团队负责人和组织所有者。"""
    if st["level"] == "ok":
        return None
    key = "80" if st["level"] == "warn" else "100"
    with store.project_scope("default"):
        sent = store.conf().get("budget_alerts") or {}
        if not isinstance(sent, dict) or sent.get(key) == st["month"]:
            return None
        sent = {**(sent if isinstance(sent, dict) else {}), key: st["month"]}
        if key == "100":
            sent["80"] = st["month"]
        store.set_cfg("budget_alerts", sent)
        admins = [r["id"] for r in store.rows("SELECT id FROM members WHERE role='admin'")]
        cfg = store.conf()
    action = ""
    if key == "100":
        action = {"warn": "按团队设置只预警，调用不受影响。",
                  "downgrade": f"按团队设置，之后的调用降级到「{eff['downgrade_to']}」。",
                  "pause": "按团队设置，暂停简报、日报、分身和记忆整理等非关键调用；规划和执行不受影响。"}.get(eff["on_full"], "")
    title = f"本月模型费用已达预算的 {'80%' if key == '80' else '100%'}"
    body = f"本月已用 {st['spent']} 元，月度预算 {st['budget']} 元。" + action + "如需调整，请团队负责人在「模型与预算策略」里修改。"
    import twin
    for a in admins:
        twin._notify(a, "budget_alert", title, body, "/app#manage-settings", now)
    if eff.get("org"):
        import accounts
        import orgs as org
        with accounts.registry(True) as c:
            o = org._row(c, "SELECT owner_account FROM orgs WHERE id=?", (eff["org"],))
            if o:
                c.execute("INSERT OR IGNORE INTO org_notifications(org,account,team,signal_id,kind,severity,title,summary,link,created_at,dedupe) "
                          "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                          (eff["org"], o["owner_account"], store.team_id(), None, "budget", "warn" if key == "80" else "high",
                           f"{cfg.get('team_name') or '团队'}：{title}", body[:300], "/org", now, f"budget:{store.team_id()}:{st['month']}:{key}"))
    return key


def gate(model, tag="", member_role="", task=False, now=None, money=True):
    """Hub 额度校验时调用：返回 (模型, 错误信息, 状态码, 提示)。
    请求用的是团队默认模型或规划模型（没有特意指定）时，按用途换成策略里为该用途指定的模型。money=False：发起人自己付款，只检查模型范围，不受团队月度预算限制。"""
    now = float(now if now is not None else time.time())
    eff = effective()
    with store.project_scope("default"):
        cfg = store.conf()
    use = "exec" if task or member_role != "system" else TAG_PURPOSE.get(tag or "", "plan")
    if eff["purpose"].get(use) and (not model or model in (cfg.get("default_model"), cfg.get("planner_model"))):
        model = eff["purpose"][use]
    if eff["allowed"] is not None and model and model not in eff["allowed"]:
        return model, denied(eff["allowed"]), 403, ""
    if not money:
        return model, None, 200, ""
    st = budget_state(now, eff)
    try:
        alert(st, eff, now)
    except Exception:   # 提醒失败不影响调用
        log.exception("Budget alert failed")
    if st["level"] == "full":
        if eff["on_full"] == "pause" and tag in NONCRITICAL:
            return model, "本月模型预算已用完，按团队设置暂停简报、日报、分身和记忆整理等非关键调用；规划和执行不受影响。", 402, ""
        if eff["on_full"] == "downgrade" and eff["downgrade_to"] and model != eff["downgrade_to"]:
            return eff["downgrade_to"], None, 200, f"本月预算已用完，已按团队设置降级到「{eff['downgrade_to']}」"
    return model, None, 200, ""


# ---------------- 默认模型冲突 ----------------
def conflicts(allowed, tid=None):
    """团队当前的默认模型 / 规划模型不在允许范围内时返回提示。"""
    if allowed is None:
        return None
    with store.project_scope("default"):
        cfg = store.conf()
    bad = [f"{label}「{cfg.get(k)}」" for k, label in (("default_model", "默认模型"), ("planner_model", "规划模型")) if cfg.get(k) and cfg.get(k) not in allowed]
    if not bad:
        return None
    return "、".join(bad) + " 不在允许范围内。请先在「设置 → 团队模型」改为：" + "、".join(allowed) + "，再保存策略。"


def check_settings(d):
    """团队保存默认模型 / 规划模型时调用：不允许改成策略之外的模型。"""
    eff = effective()
    if eff["allowed"] is None:
        return None
    bad = [str(d[k]) for k in ("default_model", "planner_model") if d.get(k) and str(d[k]) not in eff["allowed"]]
    return denied(eff["allowed"]) if bad else None


# ---------------- 报告（第 22 步） ----------------
def report_info(now=None):
    """策略生效的时间段，以及期间实际使用的模型分布。"""
    now = float(now if now is not None else time.time())
    tid = store.team_id()
    oid = _team_org(tid)
    import accounts
    import orgs as org
    with accounts.registry() as c:
        rows = org._rows(c, "SELECT scope,detail,ts FROM policy_audit WHERE team=? OR (scope='org' AND org=?) ORDER BY ts", (tid, oid or "-"))
    periods = []
    for i, r in enumerate(rows):
        end = rows[i + 1]["ts"] if i + 1 < len(rows) else now
        d = _json(r["detail"], {})
        with store.project_scope("default"):
            dist = store.rows("SELECT model,COUNT(*) n,ROUND(SUM(cost),2) cost FROM usage WHERE ts>=? AND ts<? GROUP BY model ORDER BY n DESC",
                              (r["ts"], end))
        periods.append({"from": r["ts"], "to": end, "scope": "组织" if r["scope"] == "org" else "团队",
                        "allowed": (d.get("allowed") or "不限"), "models": dist})
    eff = effective(tid)
    return {"allowed": eff["allowed"] or "不限", "monthly_budget": eff["monthly_budget"], "on_full": ON_FULL[eff["on_full"]], "periods": periods[-10:]}


# ---------------- 接口：团队 ----------------
def _upstream_models():
    """当前上游的模型列表（团队自带上游或 TokenDance 已同步的列表；平台模型用平台列表）。"""
    import admin
    try:
        t = admin.relay_call("/admin/team-config?team=" + store.team_id()) if store.team_id() != "legacy" else {}
    except Exception:   # noqa: BLE001
        t = {}
    models = list((t or {}).get("models") or [])
    if not models:
        with store.project_scope("default"):
            pc = store.platform_conf() if hasattr(store, "platform_conf") else {}
        models = list((pc or {}).get("models") or [])
    return models


def _tokendance():
    if store.conf().get("team_provider") == "tokendance":   # 旧版团队授权已停用
        return None
    try:
        import tokendance
        info = tokendance._relay("/admin/team-tokendance?team=" + store.team_id())
    except Exception:  # noqa: BLE001
        return None
    if not info or not info.get("connected"):
        return None
    return {k: info.get(k) for k in ("limit", "quota_period", "balance", "used")}


@bp.get("/api/policy")
@member_required()
def policy_get():
    eff = effective()
    st = budget_state(eff=eff)
    td = _tokendance() if g.me["role"] == "admin" else None
    first = None
    if td:
        left = [("TeamAgent 月度预算", st["budget"] - st["spent"])] if st["budget"] > 0 else []
        for k, label in (("balance", "TokenDance 余额"),):
            if td.get(k) is not None:
                try:
                    left.append((label, float(td[k])))
                except (TypeError, ValueError):
                    pass
        if td.get("limit") not in (None, "") and td.get("used") is not None:
            try:
                left.append(("TokenDance 授权限额", float(td["limit"]) - float(td["used"])))
            except (TypeError, ValueError):
                pass
        first = min(left, key=lambda x: x[1])[0] if left else None
    oid = eff["org"]
    return ok(team=team_policy(), org=({k: v for k, v in org_policy(oid).items() if k != "team_budgets"} if oid else None),
              effective={k: v for k, v in eff.items() if k != "org"}, budget=st, upstream_models=_upstream_models() if g.me["role"] == "admin" else [],
              tokendance=td, first_limit=first, purposes=PURPOSES, on_full_options=ON_FULL, can_edit=g.me["role"] == "admin")


@bp.post("/api/policy")
@member_required(admin=True)
def policy_set():
    d = request.get_json(silent=True) or {}
    tid = store.team_id()
    try:
        new = _clean(d, team_policy())
    except ValueError as e:
        return fail(str(e))
    if "monthly_budget" in d:
        try:
            new["monthly_budget"] = max(0.0, min(1e7, float(d["monthly_budget"] or 0)))
        except (TypeError, ValueError):
            return fail("月度预算应为数字")
    if "on_full" in d:
        if d["on_full"] not in ON_FULL:
            return fail("达到 100% 时的处理方式无效")
        new["on_full"] = d["on_full"]
    if "downgrade_to" in d:
        new["downgrade_to"] = str(d["downgrade_to"] or "").strip()[:120]
    oid = _team_org(tid)
    op = org_policy(oid) if oid else None
    if op and op["mode"] == "only" and new["mode"] == "only":
        loose = [m for m in new["models"] if m not in op["models"]]
        if loose:
            return fail("不能放宽组织的策略：组织只允许 " + "、".join(op["models"]) + "；" + "、".join(loose) + " 不在其中。", 403)
    eff = combine(op, new, tid)
    if eff["allowed"] == []:
        return fail("团队允许的模型与组织允许的模型没有交集，请重新勾选")
    bad = [f"{PURPOSES[k]}「{v}」" for k, v in new["purpose"].items() if eff["allowed"] is not None and v not in eff["allowed"]]
    if bad:
        return fail("、".join(bad) + " 不在允许范围内")
    if new["on_full"] == "downgrade":
        if not new["downgrade_to"]:
            return fail("选择「降级」时，请指定降级到哪个模型")
        if eff["allowed"] is not None and new["downgrade_to"] not in eff["allowed"]:
            return fail(f"降级模型「{new['downgrade_to']}」不在允许范围内")
    clash = conflicts(eff["allowed"])
    if clash:
        return fail(clash, 409, conflict=True)
    with store.project_scope("default"):
        store.set_cfg("model_policy", new)
    audit("team", oid, tid, g.me["id"], {"allowed": eff["allowed"], "team": new})
    store.event(g.me["id"], "settings", "更新了模型与预算策略")
    pushed = push(tid)
    return ok(policy=new, effective=eff, relay_synced=pushed)


# ---------------- 接口：组织 ----------------
@bp.get("/api/orgs/<oid>/policy")
def org_policy_get(oid):
    import orgs as org
    got, err = org._org_access(oid)
    if err:
        return err
    p = org_policy(oid)
    teams = []
    for tid in org.org_teams(oid):
        with store.team_scope(tid):
            eff = effective(tid)
            st = budget_state(eff=eff)
            with store.project_scope("default"):
                name = store.conf().get("team_name") or store.conf().get("project_name")
        teams.append({"team": tid, "name": name, "budget": p["team_budgets"].get(tid, 0), "spent": st["spent"], "level": st["level"],
                      "allowed": eff["allowed"]})
    return ok(policy={k: v for k, v in p.items() if k != "team_budgets"}, teams=teams, purposes=PURPOSES)


@bp.post("/api/orgs/<oid>/policy")
def org_policy_set(oid):
    """组织所有者和组织管理员：下发组织策略和各团队月度预算。与某个团队的默认模型冲突时不允许保存。"""
    import accounts
    import orgs as org
    got, err = org._org_access(oid)
    if err:
        return err
    d = request.get_json(silent=True) or {}
    cur = org_policy(oid)
    try:
        new = _clean(d, {k: cur[k] for k in ("mode", "models", "purpose")})
    except ValueError as e:
        return fail(str(e))
    budgets = dict(cur["team_budgets"])
    teams = org.org_teams(oid)
    if isinstance(d.get("team_budgets"), dict):
        for tid, v in d["team_budgets"].items():
            if tid not in teams:
                return fail("只能给组织内的团队分配预算", 403)
            try:
                budgets[tid] = max(0.0, min(1e7, float(v or 0)))
            except (TypeError, ValueError):
                return fail("预算应为数字")
    clashes = []
    for tid in teams:
        with store.team_scope(tid):
            eff = combine(dict(new, team_budgets=budgets), team_policy(), tid)
            msg = conflicts(eff["allowed"]) if eff["allowed"] else None
            name = store.conf().get("team_name") or tid[:8]
        if eff["allowed"] == []:
            clashes.append(f"团队「{name}」自己的策略与新的组织策略没有交集")
        elif msg:
            clashes.append(f"团队「{name}」：{msg}")
    if clashes:
        return fail("；".join(clashes), 409, conflict=True)
    with accounts.registry(True) as c:
        _save_org(c, oid, new, budgets)
        audit("org", oid, "", got[2], {"allowed": new["models"] if new["mode"] == "only" else None, "org": new, "team_budgets": budgets}, c)
    synced = {tid: push(tid) for tid in teams}
    return ok(policy=new, team_budgets=budgets, relay_synced=all(synced.values()))


def raise_team_budget(c, oid, tid, amount, actor):
    """第 20 步 AI 参谋的 raise_budget：老板确认后给团队追加本月预算（c 为调用方的组织库写事务）。"""
    import orgs as org
    if tid not in org.org_teams(oid):
        raise PermissionError("这个团队不在本组织内")
    amount = float(amount)
    if not 0 < amount <= 1e6:
        raise ValueError("追加金额应在 0 到 100 万元之间")
    cur = org_policy(oid)
    budgets = dict(cur["team_budgets"])
    if not budgets.get(tid):   # 还没分配过预算的团队，从本月已用金额起算
        with store.team_scope(tid):
            budgets[tid] = budget_state()["spent"]
    budgets[tid] = round(float(budgets[tid]) + amount, 2)
    _save_org(c, oid, {k: cur[k] for k in ("mode", "models", "purpose")}, budgets)
    audit("org", oid, tid, actor, {"raise_budget": amount, "team_budgets": budgets}, c)
    return budgets[tid]
