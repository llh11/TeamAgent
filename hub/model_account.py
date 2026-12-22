"""模型账户状态：判断发起人能不能用 AI，以及团队自填模型接口的状态。

费用跟人走（见 wallet.py）：成员发起的调用用本人的赠送额度或本人的 TokenPay。
团队状态（团队配置 model_account）只用于两种不走个人钱包的情况：团队自己填写了模型接口（connected），
以及没有绑定账号、只有团队令牌的成员（沿用原规则）：
- pending 未连接，拒绝；trial 网站开启平台模型开关后可用；
- legacy 本功能上线前就在使用平台模型的老团队，开关关闭时有 14 天宽限期；
- connected 有团队自带上游。清除后按 pending 处理。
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
WALLET_REASON = "wallet_empty"
WALLET_PATH = "/app#tokenpay"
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


def team_blocked(cfg=None, now=None):
    """不走个人钱包的调用（团队自填接口、未绑定账号的成员）是否应拒绝。"""
    if store.team_id() == "legacy":
        return False
    cfg = cfg or _team_conf()
    state = cfg.get("model_account")
    if not state or cfg.get("own_upstream"):
        return False
    return evaluate(state, cfg.get("model_account_grace_until"), False, trial_switch(), now)


def problem(now=None):
    """当前发起人不能使用 AI 的原因；可以使用时返回空字符串。"""
    if store.team_id() == "legacy":
        return ""
    import wallet
    who = wallet.decide()
    if who["kind"] == "team":
        return MESSAGE if team_blocked(now=now) else ""
    return who["reason"]


def blocked(now=None):
    return bool(problem(now))


def refuse(reason=""):
    reason = reason or problem() or MESSAGE
    if reason == MESSAGE:
        return fail(MESSAGE, 403, reason_code=REASON, connect_url=CONNECT_PATH)
    return fail(reason, 402, reason_code=WALLET_REASON, connect_url=WALLET_PATH)


def requires_model(fn):
    """需要模型的接口：团队没有可用的模型账户时由服务端直接拒绝。"""
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        reason = problem()
        if reason:
            return refuse(reason)
        return fn(*a, **kw)
    return wrapper


def ensure_available():
    """后台任务里调用模型前的兜底检查（llm.chat）。"""
    reason = problem()
    if reason:
        raise ModelAccountMissing(reason)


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


def _note_provider(cfg):
    """补记团队上游的类型：旧版团队级 TokenDance 授权已停用，改为每人连接自己的 TokenPay。"""
    if not cfg.get("own_upstream") or cfg.get("team_provider"):
        return
    import admin
    try:
        r = admin.relay_call("/admin/team-config?team=" + store.team_id()) or {}
    except Exception:  # noqa: BLE001 - 模型服务恢复后下一轮再补
        return
    if not r.get("has_key"):
        return
    provider = "tokendance" if r.get("provider") == "tokendance" else "custom"
    store.set_cfg("team_provider", provider)
    if provider == "tokendance":
        store.set_cfg("tokendance_health", {})   # 不再展示和提醒旧团队账户的余额
        store.event(None, "settings", "模型费用改为谁发起谁承担：请每位成员使用自己的赠送额度，或连接自己的 TokenPay")


def migrate_team(now=None):
    """给当前团队补齐模型账户状态。可以重复执行：已有状态的团队不改状态，只补做未成功的模型服务同步。"""
    if store.team_id() == "legacy":
        return None
    cfg = _team_conf()
    _note_provider(cfg)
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
    daily_reconcile(now)
    import tokenpay
    tokenpay.daily(store.team_id(), now)


def view():
    import wallet
    cfg = _team_conf()
    is_admin = g.me["role"] == "admin"
    who = wallet.decide(("m", store.team_id(), g.me["id"]))
    account, team_pays = who["account"], who["kind"] == "team"
    reason = (MESSAGE if team_blocked(cfg) else "") if team_pays else who["reason"]
    linked = bool(account and wallet.connected(account))
    has = wallet.credit(account) if account else {"claimed": False, "granted": 0.0, "spent": 0.0, "left": 0.0, "expired": False}
    if team_pays:
        state = cfg.get("model_account") or ("connected" if cfg.get("own_upstream") else "")
        banner = ("connect" if is_admin or account else "wait") if reason else ""
        if state == "legacy" and not reason and not cfg.get("own_upstream") and not trial_switch():
            banner = "grace"
    else:
        state = {"credit": "trial", "personal": "connected", "none": "pending"}[who["kind"]]
        banner = "connect" if reason else ""
    amount = wallet.credit_amount()
    return {"state": state, "payer": who["kind"], "connected": linked or bool(team_pays and cfg.get("own_upstream")), "tokenpay": linked,
            "blocked": bool(reason), "banner": banner, "grace_until": cfg.get("model_account_grace_until") or None,
            "can_connect": bool(account) and store.team_id() != "legacy", "need_account": not account and store.team_id() != "legacy",
            "trial_available": bool(account) and not has["claimed"] and amount > 0, "trial_amount": amount,
            "mode": "platform_trial" if who["kind"] == "credit" and not linked else "",
            "trial_limit": has["granted"], "trial_spent": has["spent"], "trial_remaining": has["left"], "trial_expired": has["expired"],
            "auto_reconcile": cfg.get(AUTO_RECONCILE_KEY) is not False, "message": reason or MESSAGE}


@bp.get("/api/model-account")
@member_required()
def status():
    return ok(**view())


GRANT_ERRORS = {
    "trial_closed": ("网站暂未开放赠送额度，请连接 TokenPay 后使用 AI", 403),
    "trial_capped": ("赠送额度今天已发完，明天会自动可领，也可以现在连接 TokenPay", 403),
    "trial_claimed": ("每个账号只有一份赠送额度，你已经领取过", 409),
    "trial_ip_limit": ("这个网络今天领取次数已满，请明天再试，或连接 TokenPay", 429),
}


@bp.post("/api/model-account/platform-trial")
@member_required(mcp=False)
def platform_trial():
    """老账号补领赠送额度；新账号注册时已自动到账。"""
    import accounts
    import wallet
    account = wallet.account_of(store.team_id(), g.me["id"]) if store.team_id() != "legacy" else None
    if not account:
        return fail("请先绑定账号，赠送额度跟随账号发放", 400, reason_code="need_account")
    err = wallet.grant(account, accounts.digest(accounts._client_ip()))
    if err:
        msg, code = GRANT_ERRORS[err]
        return fail(msg, code, reason_code=err)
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
