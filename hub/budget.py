"""预算: 成员额度 / 单价 / 计费 / relay 授权。relay 只调用 /internal/*。"""
import json
import math
import re
import threading
import time

from flask import Blueprint, g, request

import store
from shared.pricing import DEEPSEEK_DEFAULT_PRICES, calculate, normalize_prices, normalize_usage, resolve_rate
from auth import fail, member_required, ok, relay_required

bp = Blueprint("budget", __name__)
_inflight_lock = threading.Lock()
_inflight = {}  # (team, member_id) -> list of (expires_ts, reserve_cny, request_id)
_INFLIGHT_TTL = 180.0
_MAX_CONCURRENT_PER_MEMBER = 24
_MIN_RESERVE_CNY = 0.02


USAGE_TAGS = {"brief": "/brief", "rework": "/rework-advice", "daily": "/daily-report", "advisor": "/advisor", "twin": "/twin", "memory": "/memory"}   # 用量标记 → 记录到 usage.path（界面显示为“简报”）


def _prune_inflight(now):
    for k in list(_inflight):
        items = [x for x in _inflight[k] if x[0] > now]
        if items:
            _inflight[k] = items
        else:
            _inflight.pop(k, None)


def _reserved_sum(team, member_id=None):
    now = time.time()
    with _inflight_lock:
        _prune_inflight(now)
        if member_id is not None:
            items = _inflight.get((team, member_id), [])
            return sum(x[1] for x in items), len(items)
        return sum(x[1] for (t, _), items in _inflight.items() if t == team for x in items), 0


def _reserve(team, member_id, amount, req_id):
    now = time.time()
    with _inflight_lock:
        _prune_inflight(now)
        _inflight.setdefault((team, member_id), []).append((now + _INFLIGHT_TTL, amount, req_id))


def _release(team, member_id, req_id):
    if not req_id:
        return
    with _inflight_lock:
        items = _inflight.get((team, member_id))
        if not items:
            return
        kept = [x for x in items if x[2] != req_id]
        if kept:
            _inflight[(team, member_id)] = kept
        else:
            _inflight.pop((team, member_id), None)


def price(model, cfg=None, ts=None):
    return resolve_rate(model or "", (cfg or store.conf())["prices"], ts or time.time())


def split_default(n_members):
    """默认分配: 总额扣掉储备金后平分给成员; 系统(规划AI)取总额 5%。"""
    cfg = store.conf()
    total = cfg["total_budget"]
    pool = total * (1 - cfg["reserve_pct"] / 100.0)
    return round(pool / max(n_members, 1), 2), round(total * 0.05, 2)


@bp.post("/internal/authorize")
@relay_required
def authorize():
    d = request.get_json(silent=True) or {}
    m = store.row("SELECT * FROM members WHERE relay_key=?", (d.get("relay_key", ""),))
    if not m:
        return fail("relay_key 无效", 401)
    cfg = store.conf()
    tid = store.team_id()
    legacy = tid == "legacy"
    member_res, member_cnt = _reserved_sum(tid, m["id"])
    team_res, _ = _reserved_sum(tid)
    if member_cnt >= _MAX_CONCURRENT_PER_MEMBER:
        return fail("当前并发模型请求过多，请稍后再试", 429)
    remaining = m["budget_cny"] - m["spent_cny"] - member_res
    # 团队余额 = 赠送金额(gift_cny) + 实际预算(total_budget)。原团队沿用原规则; 账号新建的团队里, 总预算为 0 表示不额外设限
    spent_all = store.row("SELECT COALESCE(SUM(cost),0) s FROM usage")["s"] + team_res
    gift_cny = float(cfg.get("gift_cny") or 0.0)
    eff_budget = float(cfg["total_budget"] or 0.0) + gift_cny
    if (legacy or eff_budget > 0) and eff_budget > 0 and spent_all >= eff_budget * 0.995:
        return fail("团队总预算（含赠送金额）已用尽, 请团队管理员调整", 402, remaining=0)
    if (legacy or m["budget_cny"] > 0) and remaining <= 0:
        return fail(f"{m['name']} 的额度已用尽, 请团队管理员追加", 402, remaining=0)
    if not legacy and m["budget_cny"] <= 0:
        remaining = 1e9
    use_platform = (not legacy) and bool(cfg.get("platform_mode")) and not bool(d.get("own_upstream"))
    if use_platform:
        import model_account
        if model_account.blocked(cfg):
            return model_account.refuse()
        # 使用平台模型时, 另受网站管理员设定的平台额度约束
        import platform_admin
        if platform_admin.platform_disabled(tid):
            return fail("平台模型对本团队未开通。请联系网站管理员，或由团队管理员在“设置”中配置团队自己的模型", 403)
        quota, used = platform_admin.team_quota(tid), platform_admin.team_spent() + team_res
        if quota <= 0 or used >= quota * 0.995:
            return fail(f"平台模型额度 ¥{quota:.2f} 已用完（已用 ¥{used:.2f}）。请联系网站管理员追加，或由团队管理员在“设置”中配置团队自己的模型", 402, remaining=0)
        remaining = min(remaining, quota - used)
    model = d.get("model") or ""
    dg = cfg.get("downgrade") or {}
    if dg.get("model") and remaining < float(dg.get("below_cny") or 0) and model != dg["model"]:
        model = dg["model"]
    notice = ""
    if not legacy:   # 第 24 步：模型策略与月度预算（Relay 已拦截一次，这里再判断一次，防止下发失败时漏拦）
        import policy
        model, perr, pcode, notice = policy.gate(model, str(d.get("usage_tag") or ""), m.get("role") or "", bool(d.get("usage_task")))
        if perr:
            return fail(perr, pcode, remaining=0 if pcode == 402 else None, reason_code="model_not_allowed" if pcode == 403 else "budget_paused")
    started = time.time()
    req_id = str(d.get("request_id") or "")[:120] or None
    if req_id:
        reserve_amt = min(_MIN_RESERVE_CNY, max(0.0, remaining * 0.1)) if remaining < 1e8 else 0.0
        _reserve(tid, m["id"], reserve_amt, req_id)
    rates = store.platform_conf() if use_platform else cfg   # 平台模型按平台单价计费
    task_path = ""
    project_id = str(d.get("usage_project") or "")
    task_id = str(d.get("usage_task") or "")
    if re.fullmatch(r"default|[a-f0-9]{32}", project_id) and re.fullmatch(r"[1-9][0-9]{0,17}", task_id):
        import projects
        with store.project_scope(project_id):
            if projects.execution_allowed(m["id"]) and store.row(
                "SELECT id FROM tasks WHERE id=? AND assignee=? AND status IN ('doing','review')", (int(task_id), m["id"]),
            ):
                task_path = f"/projects/{project_id}/tasks/{task_id}/model"
    if not task_path and d.get("usage_tag") in USAGE_TAGS and m.get("role") == "system":
        task_path = USAGE_TAGS[d["usage_tag"]]   # 第 14 步：系统调用（如简报）在用量中单独标记
    return ok(member_id=m["id"], name=m["name"], remaining=round(remaining, 6), model=model,
              price_snapshot=price(model, rates, started), started_ts=started, task_usage_path=task_path, notice=notice)


@bp.post("/internal/release")
@relay_required
def release():
    d = request.get_json(silent=True) or {}
    try:
        mid = int(d.get("member_id") or 0)
    except (ValueError, TypeError):
        return fail("参数无效")
    request_id = str(d.get("request_id") or "")[:120] or None
    _release(store.team_id(), mid, request_id)
    return ok()


@bp.post("/internal/usage")
@relay_required
def usage():
    d = request.get_json(silent=True) or {}
    try:
        mid = int(d.get("member_id") or 0)
        model = str(d.get("model") or "")
        # Old relay reports cannot prove actual usage; retain as pending reconciliation.
        raw = d.get("usage")
        tokens = normalize_usage(raw)
        if tokens is not None and d.get("usage_estimated"):
            tokens["estimated"] = True
        ts = float(d.get("started_ts") or time.time())
        if d.get("price_snapshot"):
            rate = d["price_snapshot"]
        else:
            cfg_u = store.conf()
            is_plat = store.team_id() != "legacy" and (d.get("upstream") == "platform" or (not d.get("upstream") and cfg_u.get("platform_mode")))
            rate = price(model, store.platform_conf() if is_plat else cfg_u, ts=ts)
        bill = calculate(tokens, rate)
        request_id = str(d.get("request_id") or "")[:120] or None
    except (ValueError, TypeError, KeyError, OverflowError) as e:
        return fail("计费用量无效: " + str(e))
    if not store.row("SELECT id FROM members WHERE id=?", (mid,)):
        return fail("成员不存在", 404)
    _release(store.team_id(), mid, request_id)
    c = bill["cost"]
    tokens = tokens or dict(total_input=0, output=0, input=0, cache_read=0, cache_write=0)
    with store.tx() as db:
        old = db.execute("SELECT cost,billing_status FROM usage WHERE request_id=?", (request_id,)).fetchone() if request_id else None
        if old:
            return ok(cost=old["cost"], billing_status=old["billing_status"], duplicate=True)
        db.execute("UPDATE members SET spent_cny=spent_cny+? WHERE id=?", (c, mid))
        db.execute("INSERT INTO usage(ts,member_id,model,in_tok,out_tok,cost,path,request_id,cache_read_tok,"
                   "cache_write_tok,ordinary_in_tok,billing_status,price_snapshot,breakdown,raw_usage,upstream) "
                   "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (ts, mid, model, tokens["total_input"], tokens["output"], c, str(d.get("path") or "")[:100],
                    request_id, tokens["cache_read"], tokens["cache_write"], tokens["input"], bill["status"],
                    json.dumps(rate, ensure_ascii=False), json.dumps(bill["breakdown"]), json.dumps(raw),
                    "own" if d.get("own") else "platform"))
    return ok(cost=c, billing_status=bill["status"])


def summary():
    cfg = store.conf()
    now = time.time()
    members = store.rows("SELECT id,name,role,budget_cny,spent_cny FROM members ORDER BY id")
    recent = {r["member_id"]: r["c"] for r in store.rows(
        "SELECT member_id, SUM(cost) c FROM usage WHERE ts>? GROUP BY member_id", (now - 1800,))}
    for m in members:
        m["remaining"] = round(m["budget_cny"] - m["spent_cny"], 2)
        burn = recent.get(m["id"], 0) / 30.0  # 元/分钟(近30分钟)
        m["burn_per_min"] = round(burn, 3)
        m["eta_min"] = round(m["remaining"] / burn) if burn > 0 else None
    by_model = store.rows("SELECT model, COUNT(*) calls, SUM(in_tok) in_tok, SUM(out_tok) out_tok, "
                          "SUM(cache_read_tok) cache_read_tok, SUM(cache_write_tok) cache_write_tok, "
                          "SUM(cost) cost FROM usage GROUP BY model ORDER BY cost DESC")
    statuses = store.rows("SELECT billing_status,COUNT(*) calls,COALESCE(SUM(cost),0) cost FROM usage GROUP BY billing_status")
    ledger = store.rows("SELECT u.*,m.name member_name FROM usage u LEFT JOIN members m ON m.id=u.member_id ORDER BY u.id DESC LIMIT 40")
    for u in ledger:
        for k in ("price_snapshot", "breakdown"):
            u[k] = json.loads(u[k]) if u[k] else None
        u.pop("raw_usage", None)
    spent = sum(m["spent_cny"] for m in members)
    platform = None
    actual_budget = float(cfg["total_budget"] or 0.0)
    gift_cny = float(cfg.get("gift_cny") or 0.0)
    if store.team_id() != "legacy":  # 账号新建的团队: 平台模式下赠送金额为平台体验金; 自带模型时使用团队赠送金额+实际预算
        import platform_admin
        tid = store.team_id()
        plat_quota = platform_admin.team_quota(tid)
        plat_spent = platform_admin.team_spent()
        platform = {"mode": "platform" if cfg.get("platform_mode") else "own", "quota": plat_quota,
                    "spent": plat_spent, "disabled": platform_admin.platform_disabled(tid)}
        if cfg.get("platform_mode"):
            gift_cny = round(plat_quota + gift_cny, 2)
    effective_total = round(gift_cny + actual_budget, 2)
    left = round(max(0.0, effective_total - spent), 6) if effective_total > 0 else round(actual_budget - spent, 6)
    rate_models = set(cfg["prices"]) | {r["model"] for r in by_model} | set(DEEPSEEK_DEFAULT_PRICES)
    return {"platform": platform, "total": effective_total, "actual_budget": round(actual_budget, 2),
            "gift_cny": round(gift_cny, 2), "gift_left": round(max(0.0, gift_cny - spent), 6),
            "spent": round(spent, 6), "left": left,
            "allocated": round(sum(m["budget_cny"] for m in members), 2), "members": members,
            "by_model": by_model, "prices": normalize_prices(cfg["prices"]), "default_prices": DEEPSEEK_DEFAULT_PRICES,
            "downgrade": cfg["downgrade"], "currency": "CNY", "token_unit": 1000000, "statuses": statuses, "ledger": ledger,
            "current_rates": {model: price(model, cfg) for model in sorted(rate_models)}}


@bp.get("/api/budget")
@member_required()
def budget_get():
    return ok(budget=summary())


@bp.post("/api/budget/reconcile")
@member_required(admin=True)
def reconcile():
    """Only settle unpriced records with real usage; never rewrite a settled bill."""
    cfg = store.conf()
    plat_cfg = store.platform_conf() if store.team_id() != "legacy" else cfg
    changed, total = 0, 0.0
    with store.tx() as db:
        pending = db.execute("SELECT * FROM usage WHERE billing_status='unpriced'").fetchall()
        for row in pending:
            tokens = normalize_usage(json.loads(row["raw_usage"] or "null"))
            use_cfg = plat_cfg if (row["upstream"] or "platform") == "platform" else cfg
            rate = price(row["model"], use_cfg, row["ts"])
            bill = calculate(tokens, rate)
            if bill["status"] != "actual":
                continue
            db.execute("UPDATE usage SET cost=?,billing_status='actual',price_snapshot=?,breakdown=? WHERE id=?",
                       (bill["cost"], json.dumps(rate, ensure_ascii=False), json.dumps(bill["breakdown"]), row["id"]))
            db.execute("UPDATE members SET spent_cny=spent_cny+? WHERE id=?", (bill["cost"], row["member_id"]))
            changed += 1
            total += bill["cost"]
    store.event(g.me["id"], "budget", f"按当前价格表及原请求时间结算 {changed} 次待定价调用，合计 CNY {total:.6f}")
    td_settled, td_cost, td_error = 0, 0.0, None
    try:
        import tokendance
        td_settled, td_cost = tokendance.reconcile()
    except Exception:  # noqa: BLE001 - TokenDance 对账失败不影响价格表结算
        td_error = "暂时无法读取 TokenDance 调用记录，稍后重试"
    if td_settled:
        store.event(g.me["id"], "budget", f"按 TokenDance 实际扣费结算 {td_settled} 次调用，合计 CNY {td_cost:.6f}")
    return ok(settled=changed + td_settled, cost=total + td_cost, tokendance_settled=td_settled,
              tokendance_cost=td_cost, tokendance_error=td_error)


def _money(v, limit=1e9):
    """金额: 有限、非负、不超过上限。NaN 会让所有大小比较都为假, 进而绕过额度检查, 必须拒绝。"""
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ValueError("请输入数字") from None
    if not math.isfinite(f) or f < 0 or f > limit:
        raise ValueError("金额必须是 0 到 10 亿之间的数字")
    return round(f, 2)


def member_cap(mid):
    """成员自助可设的额度上限 = 成员总池(总额扣储备金) - 其他人已分配的额度。保证总额不会被超分。"""
    cfg = store.conf()
    pool = cfg["total_budget"] * (1 - cfg["reserve_pct"] / 100.0)
    others = store.row("SELECT COALESCE(SUM(budget_cny),0) s FROM members WHERE role IN ('admin','member') AND id!=?", (mid,))["s"]
    return max(0.0, round(pool - others, 2))


@bp.get("/api/me/budget")
@member_required()
def me_budget():
    m, cfg = g.me, store.conf()
    return ok(me={"id": m["id"], "name": m["name"], "role": m["role"], "budget": round(m["budget_cny"], 2),
                  "spent": round(m["spent_cny"], 2), "remaining": round(m["budget_cny"] - m["spent_cny"], 2),
                  "min_budget": round(m["spent_cny"], 2), "max_budget": member_cap(m["id"])},
              relay_url=cfg["relay_url"], relay_key=m["relay_key"])


@bp.post("/api/me/budget")
@member_required(mcp=False)
def me_budget_set():
    m = g.me
    try:
        v = _money((request.get_json(silent=True) or {}).get("budget"))
    except ValueError:
        return fail("请输入数字")
    with store.tx() as db:  # 读上限和写入放进同一事务, 两人同时调整也不会超分总池
        cur = db.execute("SELECT budget_cny, spent_cny, role FROM members WHERE id=?", (m["id"],)).fetchone()
        cur_spent = float(cur["spent_cny"] or 0.0) if cur else float(m["spent_cny"] or 0.0)
        cur_budget = float(cur["budget_cny"] or 0.0) if cur else float(m["budget_cny"] or 0.0)
        if v < cur_spent:
            return fail(f"不能低于已用的 ¥{cur_spent:.2f}")
        if store.team_id() != "legacy" and v == 0 and cur_budget > 0 and (cur["role"] if cur else m["role"]) != "admin":
            return fail("个人额度已受限，不能自助清零取消限额，请联系管理员调整", 403)
        cfg = store.conf()
        pool = cfg["total_budget"] * (1 - cfg["reserve_pct"] / 100.0)
        others = db.execute("SELECT COALESCE(SUM(budget_cny),0) s FROM members WHERE role IN ('admin','member') AND id!=?", (m["id"],)).fetchone()[0]
        cap = max(0.0, round(pool - others, 2))
        if v > cap:
            return fail(f"最多只能设 ¥{cap:.2f}：总预算扣掉储备金后，其余已分给队友。需要更多请联系管理员。")
        db.execute("UPDATE members SET budget_cny=? WHERE id=?", (v, m["id"]))
    store.event(m["id"], "budget", f"把自己的额度调整为 ¥{v:.0f}")
    return ok(budget=v)


@bp.post("/api/budget/set")
@member_required(admin=True, mcp=False)
def budget_set():
    d = request.get_json(silent=True) or {}
    if "prices" in d:
        try:
            d["prices"] = normalize_prices(d["prices"])
        except (ValueError, TypeError, KeyError) as e:
            return fail("单价配置无效: " + str(e))
    try:
        members = {int(mid): _money(val) for mid, val in (d.get("members") or {}).items()}
        if "total_budget" in d:
            d["total_budget"] = _money(d["total_budget"])
        if "gift_cny" in d:
            d["gift_cny"] = _money(d["gift_cny"])
        if "reserve_pct" in d:
            d["reserve_pct"] = _money(d["reserve_pct"], 100)
        if "downgrade" in d:
            dg = d["downgrade"] if isinstance(d["downgrade"], dict) else {}
            d["downgrade"] = {"below_cny": _money(dg.get("below_cny") or 0), "model": str(dg.get("model") or "")[:120]}
    except (ValueError, TypeError, AttributeError) as e:
        return fail(str(e) or "预算配置无效")
    with store.project_scope("default"):
        with store.tx() as db:
            for mid, val in members.items():
                db.execute("UPDATE members SET budget_cny=? WHERE id=?", (val, mid))
            for key in ("prices", "downgrade", "total_budget", "gift_cny", "reserve_pct"):
                if key in d:
                    db.execute("INSERT INTO config(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                               (key, json.dumps(d[key], ensure_ascii=False)))
    store.event(None, "budget", "管理员调整了预算配置")
    return ok(budget=summary())
