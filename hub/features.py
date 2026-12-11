"""功能开关：低频模块的统一登记表。

每个模块登记 key、中文名称、默认值、可见角色、依赖和所属路由前缀。生效顺序：
网站管理员的全站覆盖（legacy 配置 feature_overrides）> 团队设置（团队配置 features）> 默认值。
依赖的模块关闭时，依赖它的模块也视为关闭。

- 新团队：低频模块默认关闭，核心模块始终开启；
- 老团队：第一次迁移时，已有数据的模块保持开启，其余关闭（features_migrated 标记，可重复执行）；
- 模块关闭时：路由返回 404「该功能未在本团队启用」，网页与 Studio 隐藏入口、不加载代码、不发请求；数据保留。
- 站点流量地图只由网站管理员在平台策略中开关，不受团队设置影响。
"""
import json
import logging
import os
import sqlite3

import store
from auth import fail, member_required, ok
from flask import Blueprint, g, request

bp = Blueprint("features", __name__)
DISABLED = "该功能未在本团队启用"
SITE_DISABLED = "该功能未在本站启用"
REASON = "feature_disabled"

# roles: 能看到入口的角色；site: 只由网站管理员控制（不进入团队设置）。
FEATURES = [
    # 第 05 段：基础经验检索（/api/engine 的 search、strategies、bundles、feedback、policy）由电脑端调用，保留在核心；
    # 这个开关只管「评测与上架」。
    {"key": "forge", "name": "经验库评测与上架", "default": False, "roles": ["admin", "member"], "depends": [],
     "desc": "成对评测经验策略，评测通过后导出技能并作为试用版本发布。基础经验检索不受此开关影响。",
     "prefixes": ["/api/engine/eval", "/api/engine/skills", "/api/engine/releases"]},
    {"key": "network", "name": "跨团队经验网络", "default": False, "roles": ["admin", "member"], "depends": ["forge"],
     "desc": "把审核通过的经验发布到跨团队网络，或从网络导入其他团队的经验。",
     "prefixes": ["/api/engine/network"]},
    {"key": "a2a", "name": "A2A 高级交接", "default": False, "roles": ["admin"], "depends": [],
     "desc": "允许外部 Agent 按 A2A 协议领取和交回本团队的任务。",
     "prefixes": ["/a2a"]},
    {"key": "pilot", "name": "试点测量报表", "default": False, "roles": ["admin", "member"], "depends": [],
     "desc": "记录试点任务的对照数据，生成试点统计报表。",
     "prefixes": ["/api/pilot"]},
    {"key": "runners", "name": "托管执行器与算力", "default": False, "roles": ["admin", "member"], "depends": [],
     "desc": "登记算力节点，把实验和评测作业派发到节点上执行。",
     "prefixes": ["/api/runners", "/api/runner-node"]},
    {"key": "traffic_map", "name": "站点流量地图", "default": False, "roles": ["site_admin"], "depends": [], "site": True,
     "desc": "网站管理后台的访问统计与热力地图。",
     "prefixes": ["/api/platform/traffic"]},
    {"key": "org_view", "name": "智能组织", "default": False, "roles": ["admin", "member"], "depends": [],
     "desc": "把驾驶舱、AI 参谋、AI 工作分身、效能报告和组织记忆收在一个视图里，内部分组切换。",
     "prefixes": ["/api/reports", "/api/me/twin", "/api/twin", "/api/orgs",
                  "/api/org-metrics", "/api/team/goal-requests", "/api/tasks/*/prep", "/api/tasks/*/precheck",
                  "/api/memory", "/api/policy"]},
    {"key": "proactive", "name": "主动提醒", "default": False, "roles": ["admin", "member"], "depends": [],
     "desc": "项目风险提醒、每日 / 每周简报、今日计划与日报草稿。",
     "prefixes": ["/api/radar", "/api/briefs", "/api/daily", "/api/me/daily"]},
    {"key": "research", "name": "科研与论文", "default": False, "roles": ["admin", "member"], "depends": [],
     "project_kind": "research",
     "desc": "论文写作、科研复现、复现包与论文质量检查，仅在科研项目中开放。",
     "prefixes": ["/api/papers"]},
]
BY_KEY = {f["key"]: f for f in FEATURES}
RESEARCH_ONLY = "该功能仅用于科研项目"
# 核心模块始终开启，只在设置里列出，不能关闭。
# 第 05 段：去掉与 research、forge 开关矛盾的「科研与论文」「经验库」，改为与开关一致的描述。
CORE = ["任务与审核验收", "团队对话", "成员与邀请", "任务编排", "资料库", "共享代码", "基础经验检索（电脑端使用）",
        "成员日程", "用量与费用", "连接电脑端"]


def _dict(value):
    return value if isinstance(value, dict) else {}


def site_overrides():
    with store.team_scope("legacy"), store.project_scope("default"):
        return {k: bool(v) for k, v in _dict(store.conf().get("feature_overrides")).items() if k in BY_KEY}


def team_settings():
    with store.project_scope("default"):
        return {k: bool(v) for k, v in _dict(store.conf().get("features")).items() if k in BY_KEY}


def resolve(team=None):
    """返回 {key: bool}。team 为空时用当前团队。"""
    def compute():
        ensure_migrated()
        site, mine = site_overrides(), team_settings()
        raw = {}
        for f in FEATURES:
            k = f["key"]
            if f.get("project_kind"):
                raw[k] = _project_kind_on(f) and site.get(k, True)
            elif k in site:
                raw[k] = site[k]
            elif f.get("site"):
                raw[k] = f["default"]
            else:
                raw[k] = mine.get(k, f["default"])
        out = {}
        for f in FEATURES:  # 依赖按登记顺序解析（被依赖者排在前面）
            out[f["key"]] = raw[f["key"]] and all(out.get(d, raw.get(d)) for d in f["depends"])
        return out
    if team and team != store.team_id():
        with store.team_scope(team):
            return compute()
    return compute()


def _project_kind_on(f):
    import projects
    if f["project_kind"] == "research":
        return projects.is_research()
    return False


def feature_enabled(team, key):
    if key not in BY_KEY:
        return True
    return resolve(team)[key]


def _prefix_match(path, prefix):
    """前缀匹配；前缀里的 * 匹配一个路径段，例如 /api/tasks/*/prep。"""
    if "*" not in prefix:
        return path == prefix or path.startswith(prefix + "/")
    want, got = prefix.strip("/").split("/"), path.strip("/").split("/")
    return len(got) >= len(want) and all(w == "*" and g or w == g for w, g in zip(want, got))


def key_for_path(path):
    for f in FEATURES:
        for p in f["prefixes"]:
            if _prefix_match(path, p):
                return f["key"]
    return None


def refuse(key):
    if BY_KEY[key].get("project_kind"):
        return fail(RESEARCH_ONLY, 403, reason_code=REASON, feature=key)
    site = BY_KEY[key].get("site")
    return fail(SITE_DISABLED if site else DISABLED, 404, reason_code=REASON, feature=key)


def install(app):
    """在 accounts.install / projects.install 之后注册：此时团队已按令牌确定。"""
    @app.before_request
    def feature_guard():
        key = key_for_path(request.path)
        if not key:
            return None
        team = "legacy" if BY_KEY[key].get("site") else store.team_id()
        try:
            on = feature_enabled(team, key)
            if not on and key == "org_view" and team == "legacy" and (request.path == "/api/orgs" or request.path.startswith("/api/orgs/")):
                import accounts
                import orgs as _orgs
                aid, limited_oid = _orgs._caller()
                if aid:
                    tids = set()
                    with accounts.registry() as c:
                        for r in c.execute("SELECT team FROM memberships WHERE account=?", (aid,)).fetchall():
                            tids.add(r["team"])
                        org_ids = [limited_oid] if limited_oid else [
                            r["id"] for r in c.execute("SELECT id FROM orgs WHERE owner_account=?", (aid,)).fetchall()
                        ] + [
                            r["org"] for r in c.execute("SELECT org FROM org_admins WHERE account=?", (aid,)).fetchall()
                        ]
                        for oid in set(org_ids):
                            for r in c.execute("SELECT team FROM org_teams WHERE org=?", (oid,)).fetchall():
                                tids.add(r["team"])
                    on = any(accounts.team_alive(t) and feature_enabled(t, "org_view") for t in tids)
        except Exception:
            logging.exception("Feature check failed for %s", key)
            on = BY_KEY[key]["default"]
        if not on:
            return refuse(key)
        return None


# ---------- 迁移：老团队已有数据的模块保持开启 ----------

def _count(sql, args=()):
    try:
        r = store.row(sql, args)
        return int(list(dict(r).values())[0] or 0) if r else 0
    except Exception:
        return 0


def _network_rows(team):
    path = os.path.join(store.STORAGE, "experience-network.sqlite3")
    if not os.path.exists(path):
        return 0
    try:
        with sqlite3.connect(path) as c:
            return c.execute("SELECT COUNT(*) FROM network_sources WHERE team=?", (team,)).fetchone()[0] + \
                c.execute("SELECT COUNT(*) FROM network_imports WHERE team=?", (team,)).fetchone()[0]
    except sqlite3.Error:
        return 0


def usage_counts():
    """当前团队各模块已有的数据量（各项目合计）。"""
    import projects
    counts = {"forge": 0, "network": _network_rows(store.team_id()), "a2a": 0, "pilot": 0, "runners": 0, "proactive": 0}
    counts["proactive"] += _count("SELECT COUNT(*) n FROM briefs")   # 第 05 段：已有简报的老团队保持主动提醒开启
    counts["runners"] += _count("SELECT COUNT(*) n FROM runner_nodes")
    ids = ["default"] + [p["id"] for p in projects.listing() if p["id"] != "default"]
    for pid in dict.fromkeys(ids):
        with store.project_scope(pid):
            counts["forge"] += _count("SELECT COUNT(*) n FROM forge_eval_batches")
            counts["pilot"] += _count("SELECT COUNT(*) n FROM pilot_records")
            counts["runners"] += _count("SELECT COUNT(*) n FROM runner_jobs")
            counts["a2a"] += _count("SELECT COUNT(*) n FROM events WHERE kind LIKE 'a2a%'")
            counts["a2a"] += _count("SELECT COUNT(*) n FROM protocol_idempotency WHERE scope LIKE 'a2a%'")
    return counts


def ensure_migrated():
    """老团队第一次用到功能开关时先迁移，不必等后台扫描。"""
    with store.project_scope("default"):
        if store.conf().get("features_migrated"):
            return
    try:
        migrate_team()
    except Exception:
        logging.exception("Feature migration failed for team %s", store.team_id())


def mark_new_team():
    """新建团队：直接标记已迁移，低频模块按默认值关闭。"""
    with store.project_scope("default"):
        store.set_cfg("features_migrated", True)


def migrate_team():
    """在当前团队作用域内迁移，可重复执行。返回 {migrated, features, counts}。"""
    with store.project_scope("default"):
        if store.conf().get("features_migrated"):
            return {"team": store.team_id(), "migrated": False, "features": resolve()}
        counts = usage_counts()
        current = team_settings()
        for f in FEATURES:  # 已有数据的模块记为开启；其余不写入，按默认值（关闭）
            if not f.get("site") and f["key"] not in current and counts.get(f["key"], 0) > 0:
                current[f["key"]] = True
        if current.get("network"):
            current["forge"] = True  # 依赖：已在用经验网络的团队保留 Forge
        store.set_cfg("features", current)
        store.set_cfg("features_migrated", True)
    return {"team": store.team_id(), "migrated": True, "counts": counts, "features": resolve()}


def migrate_site():
    """站点流量地图：已有访问统计数据的站点保持开启。只在第一次执行时写入。"""
    with store.team_scope("legacy"), store.project_scope("default"):
        cfg = store.conf()
        over = _dict(cfg.get("feature_overrides"))
        if "traffic_map" in over or cfg.get("feature_site_migrated"):
            return {"migrated": False, "traffic_map": bool(over.get("traffic_map"))}
        try:
            import sitestats
            has = bool(sitestats.has_data())
        except Exception:
            has = False
        over["traffic_map"] = has
        store.set_cfg("feature_overrides", over)
        store.set_cfg("feature_site_migrated", True)
    return {"migrated": True, "traffic_map": has}


def migrate_all(log=print):
    """遍历所有团队执行迁移，逐团队输出结果。"""
    results = [dict(migrate_site(), team="site")]
    log("site traffic_map=%s migrated=%s" % (results[0]["traffic_map"], results[0]["migrated"]))
    teams = ["legacy"]
    root = os.path.join(store.STORAGE, "teams")
    if os.path.isdir(root):
        import re
        teams += sorted(t for t in os.listdir(root) if re.fullmatch("[a-f0-9]{32}", t))
    for tid in teams:
        path = store.DB_PATH if tid == "legacy" else store.database_path(tid)
        if os.path.exists(os.path.join(os.path.dirname(path), ".dissolved")) or not store.database_exists(path):
            continue
        with store.team_scope(tid):
            r = migrate_team()
        results.append(r)
        on = ",".join(k for k, v in r["features"].items() if v) or "-"
        log("team %s migrated=%s enabled=%s" % (tid, r["migrated"], on))
    return results


# ---------- 接口 ----------

def view():
    import projects
    states = resolve()
    site, mine = site_overrides(), team_settings()
    role = g.me["role"] if getattr(g, "me", None) else ""
    is_owner = bool(getattr(g, "me", None)) and g.me["id"] == projects.owner_id()
    items = []
    for f in FEATURES:
        if f.get("site") or f.get("project_kind"):
            continue
        k = f["key"]
        items.append({"key": k, "name": f["name"], "desc": f["desc"], "enabled": states[k], "default": f["default"],
                      "team_setting": mine.get(k), "site_locked": k in site, "depends": f["depends"],
                      "depends_names": [BY_KEY[d]["name"] for d in f["depends"]],
                      "visible": states[k] and (role in f["roles"] or role == "admin")})
    suggest = []
    if not states.get("org_view") and org_view_ready():
        suggest.append("org_view")
    return {"features": items, "enabled": {k: v for k, v in states.items() if not BY_KEY[k].get("site")},
            "core": CORE, "can_edit": is_owner, "suggest": suggest}


def org_view_ready():
    """第 31 步：团队有 2 名以上成员或已配置智能体时，提示可以开启“智能组织”。只提示，不自动开启。"""
    members = _count("SELECT COUNT(*) n FROM members WHERE role IN ('admin','member')")
    agents = _count("SELECT COUNT(*) n FROM agent_nodes")
    return members >= 2 or agents > 0


@bp.get("/api/features")
@member_required()
def features_get():
    return ok(**view())


@bp.post("/api/features")
@member_required()
def features_set():
    import projects
    if g.me["id"] != projects.owner_id():
        return fail("只有团队所有者可以开关功能模块", 403)
    d = request.get_json(silent=True) or {}
    changes = d.get("features")
    if not isinstance(changes, dict) or not changes:
        return fail("请选择要开启或关闭的功能模块")
    site = site_overrides()
    with store.project_scope("default"):
        current = team_settings()
        for k, v in changes.items():
            f = BY_KEY.get(k)
            if not f or f.get("site") or f.get("project_kind"):
                return fail("未知的功能模块：" + str(k)[:40])
            if not isinstance(v, bool):
                return fail("功能模块开关只能是开启或关闭")
            if k in site:
                return fail("「%s」由网站管理员统一设置，团队不能修改" % f["name"], 409)
            current[k] = v
        for f in FEATURES:  # 本次开启的模块一并开启其依赖
            if changes.get(f["key"]) is True:
                for dep in f["depends"]:
                    current[dep] = True
        for f in FEATURES:  # 被依赖模块关闭时，依赖它的模块一并关闭
            if current.get(f["key"]) and any(current.get(dep) is False for dep in f["depends"]):
                current[f["key"]] = False
        store.set_cfg("features", current)
        store.set_cfg("features_migrated", True)
    store.log_event("system", "功能模块已更新：" + "、".join(
        "%s%s" % (BY_KEY[k]["name"], "开启" if v else "关闭") for k, v in changes.items()), g.me["id"]) \
        if hasattr(store, "log_event") else None
    return ok(**view())


def site_view():
    over = site_overrides()
    return [{"key": f["key"], "name": f["name"], "desc": f["desc"], "override": over.get(f["key"]),
             "site": bool(f.get("site")), "default": f["default"]} for f in FEATURES]


def set_site_overrides(values):
    """平台策略：values {key: True/False/None}，None 表示取消全站覆盖、交给团队设置。"""
    if not isinstance(values, dict):
        raise ValueError("功能开关格式无效")
    with store.team_scope("legacy"), store.project_scope("default"):
        over = _dict(store.conf().get("feature_overrides"))
        for k, v in values.items():
            if k not in BY_KEY:
                raise ValueError("未知的功能模块：" + str(k)[:40])
            if v is None and not BY_KEY[k].get("site"):
                over.pop(k, None)
            elif isinstance(v, bool):
                over[k] = v
            else:
                raise ValueError("功能开关只能是开启、关闭或交给团队设置")
        store.set_cfg("feature_overrides", over)
    return site_view()


if __name__ == "__main__":
    print(json.dumps(migrate_all(lambda s: None), ensure_ascii=False, indent=1))
