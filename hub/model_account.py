"""团队模型账户：新团队建好后先连接 TokenDance，团队的模型费用从一开始就由团队自己的账户支付。

状态（团队配置 model_account，团队级）：
- pending   新团队，尚未连接。需要模型的操作由服务端拒绝；
- trial     网站管理员开启「允许新团队使用平台模型」后，团队选择了暂时使用平台试用额度；开关关闭后不再可用；
- legacy    本功能上线前就在使用平台模型的老团队。开关关闭时有 14 天宽限期（截止时间写进 model_account_grace_until），到期后按 pending 处理；
- connected 已连接 TokenDance 或填写了团队自己的上游。之后若清除自带上游，同样按 pending 处理。
团队有自带上游（own_upstream）时一律放行。判断在 Hub（本模块）和 Relay（relay/main.py platform_blocked）两侧各做一次。
"""
import functools
import logging
import os
import re
import time

import store
from auth import fail, member_required, ok
from flask import Blueprint, g, request

bp = Blueprint("model_account", __name__)

MESSAGE = "团队尚未连接模型账户，请所有者或管理员完成连接"
MEMBER_WAIT = "等待管理员连接模型账户"
REASON = "model_account_missing"
CONNECT_PATH = "/app#team-settings/model"
GRACE_DAYS = 14
STATES = ("pending", "trial", "legacy", "connected")
RECONCILE_DAY_KEY = "tokendance_reconcile_day"
AUTO_RECONCILE_KEY = "tokendance_auto_reconcile"
log = logging.getLogger(__name__)


class ModelAccountMissing(RuntimeError):
    """团队没有可用的模型账户。调用方不应重试。"""


def trial_switch():
    """网站管理员的兜底开关：允许新团队使用平台模型（不连接 TokenDance）。默认关闭。"""
    import platform_admin
    return bool(platform_admin.policy().get("allow_unconnected"))


def _team_conf():
    with store.project_scope("default"):
        return store.conf()


def evaluate(state, grace_until, own, trial_on, now=None):
    """返回 True 表示应拒绝使用平台模型。没有状态（尚未迁移）的团队放行，由迁移补齐。"""
    if own or not state:
        return False
    if state in ("pending", "connected"):
        return True
    if state == "trial":
        return not trial_on
    if state == "legacy":
        return not trial_on and (now or time.time()) > float(grace_until or 0)
    return False


def blocked(cfg=None, now=None):
    if store.team_id() == "legacy":
        return False
    cfg = cfg or _team_conf()
    state = cfg.get("model_account")
    if not state or cfg.get("own_upstream"):
        return False
    exp = float(cfg.get("trial_expires") or 0)   # 第 07 段：体验额度到期后按未连接处理
    if state == "trial" and exp and (now or time.time()) > exp:
        return True
    return evaluate(state, cfg.get("model_account_grace_until"), False, trial_switch(), now)


def refuse():
    return fail(MESSAGE, 403, reason_code=REASON, connect_url=CONNECT_PATH)


def requires_model(fn):
    """需要模型的接口：团队没有可用的模型账户时由服务端直接拒绝。"""
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        if blocked():
            return refuse()
        return fn(*a, **kw)
    return wrapper


def ensure_available():
    """后台任务里调用模型前的兜底检查（llm.chat）。"""
    if blocked():
        raise ModelAccountMissing(MESSAGE)


def _sync_relay(state, grace_until=0.0):
    import admin
    team = store.team_id()
    try:
        admin.relay_call("/admin/team-access", {"team": team, "state": state, "grace_until": grace_until})
        return True
    except Exception as e:  # noqa: BLE001 - Relay 暂时不可用时 Hub 仍会拒绝，迁移会再次同步
        log.warning("模型账户状态未同步到中转（团队 %s）：%s", team[:8], str(e)[:120])
        return False


def set_state(state, grace_until=0.0):
    if state not in STATES:
        raise ValueError("模型账户状态无效")
    with store.project_scope("default"):
        store.set_cfg("model_account", state)
        store.set_cfg("model_account_grace_until", float(grace_until or 0))
        store.set_cfg("model_account_synced", _sync_relay(state, grace_until))
    import proactive
    proactive.mark_dirty()   # 模型账户状态变化（如需要重新授权）：主动式 AI 下一轮立即评估


def sync_switch(enabled):
    """平台试用开关同步到模型服务（网站管理员调整平台策略时调用）。"""
    import admin
    with store.team_scope("legacy"):
        try:
            admin.relay_call("/admin/team-access", {"platform_trial": bool(enabled)})
            return True
        except Exception as e:  # noqa: BLE001
            log.warning("平台试用开关未同步到中转：%s", str(e)[:120])
            return False


def migrate_team(now=None):
    """给当前团队补齐模型账户状态。可以重复执行：已有状态的团队不改状态，只补做未成功的模型服务同步。"""
    if store.team_id() == "legacy":
        return None
    cfg = _team_conf()
    state = cfg.get("model_account")
    if state:
        if not cfg.get("model_account_synced"):
            with store.project_scope("default"):
                store.set_cfg("model_account_synced", _sync_relay(state, cfg.get("model_account_grace_until") or 0))
        return state
    if cfg.get("own_upstream"):
        set_state("connected")
        return "connected"
    set_state("legacy", (now or time.time()) + GRACE_DAYS * 86400)
    return "legacy"


def alive_teams():
    root = os.path.join(store.STORAGE, "teams")
    if not os.path.isdir(root):
        return []
    from accounts import team_alive
    return [tid for tid in sorted(os.listdir(root)) if re.fullmatch("[a-f0-9]{32}", tid) and team_alive(tid)]


def migrate_all(now=None):
    out = {}
    for tid in alive_teams():
        with store.team_scope(tid):
            try:
                out[tid] = migrate_team(now)
            except Exception:  # noqa: BLE001
                log.exception("模型账户迁移失败（团队 %s）", tid[:8])
    return out


def _claim_reconcile_day(day):
    """同一天只让一个进程拿到对账权：在事务里锁住配置行后比较日期。"""
    with store.project_scope("default"), store.tx() as db:
        last = store.get_cfg_in_tx(db, RECONCILE_DAY_KEY, "", for_update=True)
        if last == day:
            return False
        store.set_cfg_in_tx(db, RECONCILE_DAY_KEY, day)
        return True


def daily_reconcile(now=None):
    """每个已连接的团队每天最多自动执行一次 TokenDance 对账。失败只记事件，不打断业务。返回是否执行。"""
    if store.team_id() == "legacy":
        return False
    cfg = _team_conf()
    if not cfg.get("own_upstream") or cfg.get("model_account") != "connected" or cfg.get(AUTO_RECONCILE_KEY) is False:
        return False
    day = time.strftime("%Y-%m-%d", time.localtime(now or time.time()))
    if cfg.get(RECONCILE_DAY_KEY) == day or not _claim_reconcile_day(day):   # 先看已记录的日期，避免每轮巡检都加锁
        return False
    import tokendance
    try:
        with store.project_scope("default"):
            n, cost = tokendance.reconcile()
        if n:
            store.event(None, "budget", f"自动对账：按 TokenDance 实际扣费结算 {n} 次调用，共 ¥{cost:.4f}")
    except Exception as e:  # noqa: BLE001
        store.event(None, "budget", "自动对账未完成，明天会再试；也可以在「用量与费用」手动结算：" + str(e)[:120])
    return True


def tick(now=None):
    """后台巡检（recovery 线程）每轮对每个团队调用一次。"""
    migrate_team(now)
    cfg = _team_conf()   # 第 07 段：体验额度到期后同步给模型服务
    exp = float(cfg.get("trial_expires") or 0)
    if cfg.get("model_account") == "trial" and exp and (now or time.time()) > exp and not cfg.get("own_upstream"):
        set_state("pending")
        store.event(None, "settings", "体验额度已到期，连接模型账户后可继续使用 AI 功能")
    daily_reconcile(now)


def view():
    cfg = _team_conf()
    is_admin = g.me["role"] == "admin"
    state = cfg.get("model_account") or ""
    own = bool(cfg.get("own_upstream"))
    is_blocked = blocked(cfg)
    trial_on = trial_switch()
    banner = ""
    if store.team_id() != "legacy" and not own and state in ("pending", "connected", "legacy", "trial"):
        if state == "legacy" and not is_blocked:
            banner = "grace" if not trial_on else ""
        elif is_blocked:
            banner = "connect" if is_admin else "wait"
    return {"state": state or ("connected" if own else ""), "connected": own, "blocked": is_blocked, "banner": banner,
            "grace_until": cfg.get("model_account_grace_until") or None, "can_connect": is_admin and store.team_id() != "legacy",
            "trial_available": is_admin and trial_on and not own and not _trial_claimed(), "trial_amount": _trial_amount(), "auto_reconcile": cfg.get(AUTO_RECONCILE_KEY) is not False,
            "message": MESSAGE if is_admin else MEMBER_WAIT}


@bp.get("/api/model-account")
@member_required()
def status():
    return ok(**view())


@bp.post("/api/model-account/platform-trial")
@member_required(admin=True)
def platform_trial():
    if store.team_id() == "legacy":
        return fail("令牌团队使用平台模型服务，无需选择", 400)
    if not trial_switch():
        return fail("网站暂未开放平台试用额度，请连接 TokenDance 后使用 AI 功能", 403, reason_code="platform_trial_closed")
    if _team_conf().get("own_upstream"):
        return fail("团队已连接自己的模型账户，不需要试用额度", 409)
    err = claim_trial()
    if err:
        return err
    set_state("trial")
    store.event(g.me["id"], "settings", "团队暂时使用平台试用额度")
    return ok(**view())


@bp.post("/api/model-account/settings")
@member_required(admin=True)
def settings():
    d = request.get_json(silent=True) or {}
    if "auto_reconcile" not in d:
        return fail("请提供 auto_reconcile")
    with store.project_scope("default"):
        store.set_cfg(AUTO_RECONCILE_KEY, bool(d["auto_reconcile"]))
    return ok(**view())


# ---------- 第 07 段：体验额度领取规则 ----------
def claim_trial(now=None):
    """同一账号只领一次；同一 IP 每天有次数上限；全站达到上限后停止发放。通过时返回 None。"""
    import accounts
    import platform_admin
    now = now or time.time()
    acc = accounts.current_account()
    team = store.team_id()
    claimer = acc["id"] if acc else None
    if claimer is None and getattr(g, "me", None):
        try:
            with accounts.registry() as c:
                row = c.execute("SELECT account FROM memberships WHERE team=? AND member=?", (team, g.me["id"])).fetchone()
                if row:
                    claimer = int(row["account"])
        except Exception:
            claimer = None
    # 纯令牌登录且无账号映射：按团队限领一次（用团队编号派生一个负数作为领取人）
    if claimer is None:
        claimer = -int(team[:12], 16) if re.fullmatch("[a-f0-9]{12,}", team or "") else -1
    p = platform_admin.policy()
    if platform_admin.trial_stats(now)["capped"]:
        return fail("体验额度今天已发完，请明天再来，或连接自己的模型账户", 403, reason_code="trial_capped")
    ip = accounts.digest(accounts._client_ip())
    amount = float(p["trial_cny"] or 0)
    days = float(p["trial_days"] or 0)
    daily_cap = float(p.get("trial_daily_cap_cny") or 0)
    total_cap = float(p.get("trial_total_cap_cny") or 0)
    import sqlite3
    day_start = now - (now % 86400)  # UTC 当日零点
    try:
        with accounts.registry(True) as c:
            today_sum = float(c.execute("SELECT COALESCE(SUM(amount),0) s FROM trial_claims WHERE ts>=?", (day_start,)).fetchone()["s"] or 0)
            total_sum = float(c.execute("SELECT COALESCE(SUM(amount),0) s FROM trial_claims").fetchone()["s"] or 0)
            if (daily_cap > 0 and today_sum >= daily_cap) or (total_cap > 0 and total_sum >= total_cap):
                return fail("体验额度今天已发完，请明天再来，或连接自己的模型账户", 403, reason_code="trial_capped")
            if c.execute("SELECT 1 FROM trial_claims WHERE account=? OR team=?", (claimer, team)).fetchone():
                return fail("每个账号只能领取一次体验额度", 409, reason_code="trial_claimed")
            per_ip = int(p["trial_claims_per_ip_day"] or 0)
            if per_ip and c.execute("SELECT COUNT(*) n FROM trial_claims WHERE ip=? AND ts>?", (ip, now - 86400)).fetchone()["n"] >= per_ip:
                return fail("这个网络今天领取次数已满，请明天再试", 429, reason_code="trial_ip_limit")
            c.execute("INSERT INTO trial_claims(account,team,ip,amount,ts,expires) VALUES(?,?,?,?,?,?)",
                      (claimer, team, ip, amount, now, now + days * 86400 if days else 0))
    except sqlite3.IntegrityError:
        return fail("每个账号或团队只能领取一次体验额度", 409, reason_code="trial_claimed")
    __import__('funnel').record('trial_claimed', team=team, account=claimer)
    with store.project_scope("default"):
        store.set_cfg("trial_expires", now + days * 86400 if days else 0)
    return None


def _trial_amount():
    try:
        import platform_admin
        return float(platform_admin.policy().get("trial_cny") or 0)
    except Exception:
        return None


def _trial_claimed():
    """当前账号是否已领过体验额度（令牌登录没有账号时视为未领，领取时再拦）。"""
    try:
        import accounts
        acc = accounts.current_account()
        if not acc:
            return False
        with accounts.registry() as c:
            return bool(c.execute("SELECT 1 FROM trial_claims WHERE account=?", (acc["id"],)).fetchone())
    except Exception:
        return False
