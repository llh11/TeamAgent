"""管理员设置: 上线后在网页里配置上游模型、项目说明、预算、成员。上游 Key 只转发给 relay, 不存 hub。"""
import json
import logging
import os
import sqlite3
import time
import urllib.error
import urllib.request

from flask import Blueprint, g, request

import jobs
import llm
import netguard
import store
from shared.pricing import normalize_prices
from auth import fail, member_required, ok

log = logging.getLogger(__name__)
# 第 09 步：模型服务（relay）的原始错误只写日志，界面显示“发生了什么 + 下一步怎么做”
RELAY_READ_ERROR = "暂时连不上模型服务，请稍后刷新；持续失败请联系网站管理员"
RELAY_SAVE_ERROR = "设置已保存在协作中台，但模型服务暂未确认，请稍后再保存一次；持续失败请联系网站管理员"


def relay_problem(action, exc):
    """记录模型服务调用失败的原因（只记异常类型与状态码，不记地址与密钥）。"""
    code = getattr(exc, "code", None)
    log.warning("model service %s failed: %s%s", action, type(exc).__name__, f" HTTP {code}" if code else "")

bp = Blueprint("admin", __name__)
HUB_KEYS = ("project_name", "brief", "track", "duration_min", "total_budget", "gift_cny", "reserve_pct", "deploy_site",
            "prices", "downgrade", "default_model", "planner_model", "require_owner_confirm", "timed")


def normalize_upstream(url):
    """补全常见写法: 少了 /v1、多贴了 /chat/completions、末尾斜杠。"""
    import re
    u = str(url).strip().rstrip("/")
    u = re.sub(r"/chat/completions$", "", u)
    if not re.search(r"/v\d+(beta)?$", u) and not re.search(r"/v\d+/", u):
        u += "/v1"
    return u


def _relay_target():
    internal = os.environ.get("RELAY_INTERNAL_URL", "").strip().rstrip("/")
    if internal:
        return internal, True
    cfg = store.conf()
    public = (cfg.get("relay_url") or "").strip().rstrip("/")
    return public, False


def relay_call(path, body=None):
    base, is_internal = _relay_target()
    if not base:
        raise RuntimeError("relay_url 未设置")
    req = urllib.request.Request(base + path, method="GET" if body is None else "POST",
                                 data=None if body is None else json.dumps(body).encode())
    req.add_header("X-Relay-Admin-Secret", store.relay_admin_secret())   # 管理接口用独立密钥
    req.add_header("Content-Type", "application/json")
    opener = netguard.urlopen_internal if is_internal else netguard.urlopen
    try:
        with opener(req, timeout=20) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"relay HTTP {e.code}: {e.read()[:200].decode(errors='replace')}")


def _model_selection(cfg):
    return {"source": "platform" if cfg.get("platform_mode") else "team",
            "model": cfg.get("planner_model") or cfg.get("default_model") or "deepseek-chat"}


@bp.get("/api/admin/settings")
@member_required(admin=True)
def settings_get():
    cfg = store.conf()
    relay, relay_error = {}, None
    try:
        relay = relay_call("/admin/config")
    except Exception as e:  # noqa: BLE001
        relay_problem("read config", e)
        relay_error = RELAY_READ_ERROR
    members = store.rows("SELECT id,name,role,skills,COALESCE(ai_experience,'') AS ai_experience,COALESCE(ai_endpoint,'') AS ai_endpoint,token,relay_key,budget_cny,spent_cny "
                         "FROM members WHERE role IN ('admin','member') ORDER BY id")
    # 令牌等同身份: 管理员只能看到普通成员和自己的令牌, 其他管理员(含所有者)的令牌只有所有者能看到,
    # 否则管理员可以借所有者令牌任免管理员。
    import projects
    from flask import g
    owner = projects.owner_id()
    for m in members:
        if m["role"] == "admin" and m["id"] != g.me["id"] and g.me["id"] != owner:
            m["token"] = m["relay_key"] = None
    cfg["prices"] = normalize_prices(cfg["prices"])
    team = store.team_id()
    if team != "legacy":  # 账号新建的团队: 只显示本团队自带模型的状态, 不显示平台上游
        try:
            relay = relay_call("/admin/team-config?team=" + team)
            relay_error = None
        except Exception as e:  # noqa: BLE001
            relay_problem("read team config", e)
            relay, relay_error = {}, RELAY_READ_ERROR
        import platform_admin
        relay["platform"] = {"mode": "platform" if cfg.get("platform_mode") else "own", "quota": platform_admin.team_quota(team),
                             "spent": platform_admin.team_spent(), "disabled": platform_admin.platform_disabled(team)}
    # 第 09 步：模型来源决定模型账户页显示哪一块（TokenDance / 平台模型 / 自带上游）
    if team == "legacy":
        source, platform_available = "own", False
    else:
        import model_account
        source = "tokendance" if relay.get("provider") == "tokendance" else "platform" if cfg.get("platform_mode") else "own"
        platform_available = source == "platform" or model_account.trial_switch()
    return ok(config={k: cfg[k] for k in HUB_KEYS + ("relay_url",)}, relay=relay,
              relay_error=relay_error, members=members, model_connection=_model_selection(cfg),
              model_source=source, platform_available=platform_available)


@bp.post("/api/admin/settings")
@member_required(admin=True)
def settings_set():
    d = request.get_json(silent=True) or {}
    if store.team_id() != "legacy" and (d.get("default_model") or d.get("planner_model")):
        import policy
        clash = policy.check_settings(d)   # 第 24 步：默认模型 / 规划模型必须在模型策略允许的范围内
        if clash:
            return fail(clash, 409)
    if "prices" in d:
        try:
            d["prices"] = normalize_prices(d["prices"])
        except (ValueError, TypeError, KeyError):
            __import__('logging').getLogger(__name__).exception("Price config rejected")
            return fail("模型单价格式不正确：每个模型都要填写输入和输出单价（元 / 百万 token），请检查后重新保存")
    if "deploy_site" in d:
        import re
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", str(d["deploy_site"])):
            return fail("部署站点名只能使用字母、数字、下划线和连字符，且以字母开头")
    import budget
    try:  # 金额与比例必须是有限数字: NaN 会让额度检查的比较全部为假
        for k, limit in (("total_budget", 1e9), ("gift_cny", 1e9), ("reserve_pct", 100), ("duration_min", 1e6)):
            if k in d:
                d[k] = budget._money(d[k], limit)
                if k == "duration_min":
                    d[k] = int(d[k])
        if "downgrade" in d:
            dg = d["downgrade"] if isinstance(d["downgrade"], dict) else {}
            d["downgrade"] = {"below_cny": budget._money(dg.get("below_cny") or 0), "model": str(dg.get("model") or "")[:120]}
    except ValueError as e:
        return fail(str(e))
    if d.get("upstream_url"):
        try:
            d["upstream_url"] = netguard.check(normalize_upstream(d["upstream_url"]))
        except ValueError as e:
            return fail(str(e))
    if "require_owner_confirm" in d:
        d["require_owner_confirm"] = bool(d["require_owner_confirm"])
    if "timed" in d:   # 限时项目：首屏显示时分秒倒计时
        d["timed"] = d["timed"] is True
    import projects
    owner_id = projects.owner_id()
    is_owner = g.me["id"] == owner_id
    # 先完整校验全部成员修改和权限，再写入任何配置或成员记录，避免报错时部分写入
    member_updates = []
    seen_names = set()
    try:
        with store.tx() as db:
            existing_rows = db.execute("SELECT id, name, role, COALESCE(ai_experience,'') AS ai_experience, COALESCE(ai_endpoint,'') AS ai_endpoint FROM members WHERE role IN ('admin','member')").fetchall()
            by_id = {r["id"]: r for r in existing_rows}
            planned_names = {r["id"]: r["name"] for r in existing_rows}
            for m in d.get("members") or []:
                if not isinstance(m, dict):
                    continue
                name = str(m.get("name", "")).strip()
                if not name:
                    continue
                if len(name) > 80:
                    return fail("成员姓名不能超过 80 个字符")
                mid = int(m["id"])
                target = by_id.get(mid)
                if not target:
                    continue
                if not is_owner and mid != g.me["id"] and (mid == owner_id or target["role"] == "admin"):
                    return fail("仅团队所有者可修改所有者或其他管理员的资料", 403)
                if name in seen_names:
                    return fail("成员姓名不能重复")
                seen_names.add(name)
                planned_names[mid] = name
                skills = str(m.get("skills", ""))[:500]
                ai_exp = str(m.get("ai_experience", ""))[:1000] if "ai_experience" in m else target["ai_experience"]
                ai_ep = str(m.get("ai_endpoint", ""))[:120] if "ai_endpoint" in m else target["ai_endpoint"]
                member_updates.append((name, skills, ai_exp, ai_ep, mid))
            if len(set(planned_names.values())) != len(planned_names):
                return fail("成员姓名不能重复")
            for params in member_updates:
                db.execute("UPDATE members SET name=?, skills=?, ai_experience=?, ai_endpoint=? WHERE id=? AND role IN ('admin','member')",
                           params)
    except (ValueError, TypeError, KeyError):
        return fail("成员参数无效")
    except sqlite3.IntegrityError:
        return fail("成员姓名不能重复")
    project_plan_keys = {"project_name", "brief", "track", "duration_min", "require_owner_confirm"}
    touched_plan = any(k in d for k in project_plan_keys)
    for k in HUB_KEYS:
        if k in d:
            store.set_cfg(k, d[k])
    if touched_plan:
        store.bump_plan_version()
    pid = store.project_id()
    if "project_name" in d and pid != "default":
        pname = str(d["project_name"]).strip()[:80]
        if pname:
            with store.project_scope("default"):
                store.run("UPDATE projects SET name=? WHERE id=?", (pname, pid))
    part = {k: d[k] for k in ("upstream_url", "upstream_key") if d.get(k)}
    if "models" in d and isinstance(d["models"], list):
        part["models"] = d["models"]
    if d.get("default_model"):
        part["default_model"] = d["default_model"]
    relay_error = None
    team = store.team_id()
    if team != "legacy" and d.get("clear_upstream"):
        # 清除团队自带模型, 回到平台模型(受网站管理员设定的平台额度约束)。只有网站开放了平台试用额度时才允许
        import model_account
        if not model_account.trial_switch():
            relay_error = "网站暂未开放平台模型，团队需要保留自己的模型账户（TokenDance 或自带上游）"
        else:
            try:
                relay_call("/admin/team-config", {"team": team, "clear": True})
                store.set_cfg("own_upstream", False)
                # 仅当本团队已合法持有未过期试用记录时才恢复 trial，否则退回 pending 走标准领取校验
                exp = float(store.conf().get("trial_expires") or 0)
                if exp > time.time():
                    model_account.set_state("trial")
                else:
                    model_account.set_state("pending")
            except Exception as e:  # noqa: BLE001
                relay_problem("clear team upstream", e)
                relay_error = "模型服务暂未确认改用平台模型，请稍后重试；持续失败请联系网站管理员"
    elif team != "legacy" and (part.get("upstream_url") or part.get("upstream_key") or (part and store.conf().get("own_upstream"))):
        # 团队自带模型只写入本团队的中转配置, 不影响平台上游与其他团队
        try:
            relay_call("/admin/team-config", dict(part, team=team))
            store.set_cfg("own_upstream", True)
            import model_account
            model_account.set_state("connected")
        except Exception as e:  # noqa: BLE001
            relay_problem("save team upstream", e)
            relay_error = RELAY_SAVE_ERROR
    elif part and team == "legacy":
        try:
            relay_call("/admin/config", part)
        except Exception as e:  # noqa: BLE001
            relay_problem("save upstream", e)
            relay_error = RELAY_SAVE_ERROR
    store.event(None, "settings", "管理员更新了设置")
    return ok(relay_error=relay_error)


def _test(selection=None):
    selection = selection or _model_selection(store.conf())
    base, _ = _relay_target()
    if not base:
        raise RuntimeError("尚未配置模型服务地址")
    t = time.time()
    connection = {}

    def resolved(metrics):
        if metrics.get("connection"):
            connection.update(metrics["connection"])

    try:
        llm.chat([{"role": "user", "content": "只回复ok"}], model=selection["model"],
                 max_tokens=16, timeout=60, total=60, on_metrics=resolved)
    except llm.ModelHTTPError as exc:
        raise RuntimeError(f"模型接口返回 HTTP {exc.status}，请检查已保存的地址、密钥和额度") from None
    except TimeoutError:
        raise RuntimeError("模型连接超时，请检查已保存的地址和模型服务状态") from None
    except Exception:
        raise RuntimeError("模型未返回有效响应，请检查已保存的地址、密钥和模型服务状态") from None
    return {
        "connected": True,
        **selection,
        **connection,
        "reply": "ok",
        "ms": int((time.time() - t) * 1000),
    }


@bp.post("/api/admin/test-llm")
@member_required(admin=True)
def test_llm():
    # 必须放后台线程: relay 处理请求时会回调 hub 的 /internal/authorize,
    # 若在请求线程里同步等待, 单 worker 会自己等自己, 直到超时。
    selection = _model_selection(store.conf())
    return ok(job_id=jobs.start("test", _test, selection), model_connection=selection)
