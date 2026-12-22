"""个人 AI 钱包：谁发起 AI 能力，就用谁的额度，费用归谁。

付款来源（按顺序）：
1. credit    新用户赠送额度（默认 10 元，跟随账号、跨团队通用、不过期，不受团队预算、成员额度和用途限制）；
2. personal  本人连接的 TokenPay（TokenDance 应用归因授权，扣本人余额）；
3. none      都没有：拒绝调用并引导连接 TokenPay。
team 只剩两种情况：团队自己填写了模型接口（企业自建、私有模型，数据只能发往该接口），或成员没有绑定账号（只有团队令牌）。

发起人：网页和桌面端操作是当前登录成员；后台作业沿用提交作业的人；定时任务没有操作人，归任务所属成员或团队所有者。
账本在账号注册表（credit_ledger），先预占再结算，跨团队并发也不会超发。
"""
import contextlib
import contextvars
import logging
import re
import time

import store
from flask import g, has_request_context

log = logging.getLogger(__name__)
_actor = contextvars.ContextVar("ai_initiator", default=None)   # ('m', 团队, 成员) 或 ('a', 账号)
RESERVE_TTL = 1800.0
MAX_INFLIGHT = 24
EMPTY = "你的 AI 额度已用完。连接 TokenPay 后可继续使用，费用从你自己的余额扣除"
NONE_YET = "你还没有可用的 AI 额度。连接 TokenPay 后即可使用，费用从你自己的余额扣除"


def _registry(write=False):
    import accounts
    return accounts.registry(write)


# ---------------- 发起人 ----------------
@contextlib.contextmanager
def acting(member=None, account=None):
    """明确指定发起人：自动任务归它所属的成员。"""
    mark = _actor.set(("a", int(account)) if account else ("m", store.team_id(), int(member)) if member else None)
    try:
        yield
    finally:
        _actor.reset(mark)


@contextlib.contextmanager
def restored(captured):
    """后台作业恢复提交时的发起人。"""
    mark = _actor.set(tuple(captured) if captured else None)
    try:
        yield
    finally:
        _actor.reset(mark)


def capture():
    """当前发起人；没有操作人（定时任务）时返回团队所有者。"""
    actor = _actor.get()
    if actor:
        return actor
    if has_request_context():
        if getattr(g, "me", None):
            return ("m", getattr(g, "me_team", None) or store.team_id(), int(g.me["id"]))
        if getattr(g, "account", None):
            return ("a", int(g.account["id"]))
    if store.team_id() == "legacy":
        return None
    import projects
    owner = projects.owner_id()
    return ("m", store.team_id(), int(owner)) if owner else None


def account_of(team, member):
    with _registry() as c:
        r = c.execute("SELECT account FROM memberships WHERE team=? AND member=?", (team, member)).fetchone()
    return int(r["account"]) if r else None


def member_of(team, account):
    with _registry() as c:
        r = c.execute("SELECT member FROM memberships WHERE team=? AND account=?", (team, account)).fetchone()
    return int(r["member"]) if r else None


def identify(actor):
    """发起人 → (本团队成员编号或 None, 账号编号或 None)。"""
    if not actor:
        return None, None
    if actor[0] == "a":
        return member_of(store.team_id(), actor[1]), int(actor[1])
    account = account_of(actor[1], actor[2])
    if actor[1] == store.team_id():
        return int(actor[2]), account
    return (member_of(store.team_id(), account), account) if account else (None, None)


def header():
    """云端 AI 调用模型时带上的发起人标记；Hub 只在云端 AI 的系统密钥下采信它。"""
    member, account = identify(capture())
    return f"a{account}" if account else f"m{member}" if member else ""


def parse_header(value):
    m = re.fullmatch(r"([am])([1-9]\d{0,17})", str(value or ""))
    if not m:
        return capture()
    return ("a", int(m[2])) if m[1] == "a" else ("m", store.team_id(), int(m[2]))


# ---------------- 赠送额度 ----------------
def credit_amount():
    import platform_admin
    return float(platform_admin.policy()["credit_cny"] or 0)


def grant(account, ip="", now=None):
    """给账号发放一次赠送额度。成功返回 None，否则返回原因代码。每个账号只有一份，由主键保证。"""
    import platform_admin
    now = now or time.time()
    p = platform_admin.policy()
    amount = float(p["credit_cny"] or 0)
    if amount <= 0:
        return "trial_closed"
    daily, total = float(p["trial_daily_cap_cny"] or 0), float(p["trial_total_cap_cny"] or 0)
    per_ip = int(p["trial_claims_per_ip_day"] or 0)
    with _registry(True) as c:
        if c.execute("SELECT 1 FROM trial_claims WHERE account=?", (account,)).fetchone():
            c.execute("DELETE FROM credit_pending WHERE account=?", (account,))
            return "trial_claimed"
        today = float(c.execute("SELECT COALESCE(SUM(amount),0) s FROM trial_claims WHERE ts>=?", (now - now % 86400,)).fetchone()["s"] or 0)
        ever = float(c.execute("SELECT COALESCE(SUM(amount),0) s FROM trial_claims").fetchone()["s"] or 0)
        if (daily and today + amount > daily) or (total and ever + amount > total):
            return "trial_capped"
        if per_ip and ip and c.execute("SELECT COUNT(*) n FROM trial_claims WHERE ip=? AND ts>?", (ip, now - 86400)).fetchone()["n"] >= per_ip:
            return "trial_ip_limit"
        c.execute("INSERT INTO trial_claims(account,team,ip,amount,ts,expires) VALUES(?,?,?,?,?,?)", (account, None, ip, amount, now, 0))
        c.execute("DELETE FROM credit_pending WHERE account=?", (account,))
    __import__("funnel").record("trial_claimed", account=account)
    return None


def ensure_credit(account):
    """新注册账号默认到账；当时遇到全站上限的，之后每次使用时自动补发，不需要用户再领取。"""
    with _registry() as c:
        r = c.execute("SELECT ip FROM credit_pending WHERE account=?", (account,)).fetchone()
    return grant(account, r["ip"] or "") if r else None


def _import_old_team_trial(row):
    """旧版体验额度按团队记账：把该团队已用的平台费用一次性折算到账号账本。"""
    ident = f"legacy:{row['account']}"
    with _registry() as c:
        if c.execute("SELECT 1 FROM credit_ledger WHERE request_id=?", (ident,)).fetchone():
            return
    import accounts
    spent = 0.0
    if accounts.team_alive(row["team"]):
        with store.team_scope(row["team"]):
            spent = float(store.row("SELECT COALESCE(SUM(cost),0) s FROM usage WHERE COALESCE(upstream,'platform')='platform' AND payer IS NULL")["s"] or 0)
    with _registry(True) as c:
        c.execute("INSERT OR IGNORE INTO credit_ledger(request_id,account,team,amount,state,created,expires) VALUES(?,?,?,?,?,?,?)",
                  (ident, row["account"], row["team"], spent, "settled", time.time(), 0))


def _sums(c, account, now):
    settled = float(c.execute("SELECT COALESCE(SUM(amount),0) s FROM credit_ledger WHERE account=? AND state='settled'", (account,)).fetchone()["s"] or 0)
    r = c.execute("SELECT COALESCE(SUM(amount),0) s, COUNT(*) n FROM credit_ledger WHERE account=? AND state='reserved' AND expires>?", (account, now)).fetchone()
    return settled, float(r["s"] or 0), int(r["n"] or 0)


def _claim_row(c, account):
    r = c.execute("SELECT account,team,amount,expires FROM trial_claims WHERE account=?", (account,)).fetchone()
    return dict(r) if r else None


def credit(account, now=None):
    now = now or time.time()
    ensure_credit(account)
    with _registry() as c:
        row = _claim_row(c, account)
    if not row:
        return {"claimed": False, "granted": 0.0, "spent": 0.0, "reserved": 0.0, "left": 0.0, "expired": False}
    if row["team"]:
        _import_old_team_trial(row)
    with _registry() as c:
        settled, reserved, _ = _sums(c, account, now)
    granted, expired = float(row["amount"] or 0), bool(row["expires"] and now > row["expires"])
    return {"claimed": True, "granted": granted, "spent": round(settled, 6), "reserved": round(reserved, 6),
            "left": 0.0 if expired else round(max(0.0, granted - settled), 6), "expired": expired}


def reserve(account, team, request_id, estimate, now=None):
    """原子预占。预占额不超过剩余额度，最后几分钱也能用完。返回 (剩余, 错误代码)。"""
    now = now or time.time()
    with _registry(True) as c:
        row = _claim_row(c, account)
        c.execute("DELETE FROM credit_ledger WHERE account=? AND state='reserved' AND expires<=?", (account, now))
        settled, reserved, inflight = _sums(c, account, now)
        granted = float(row["amount"] or 0) if row and not (row["expires"] and now > row["expires"]) else 0.0
        if granted - settled <= 0:
            return 0.0, "credit_empty"
        left = granted - settled - reserved
        if left <= 0 or inflight >= MAX_INFLIGHT:
            return 0.0, "credit_busy"
        c.execute("INSERT OR IGNORE INTO credit_ledger(request_id,account,team,amount,state,created,expires) VALUES(?,?,?,?,?,?,?)",
                  (request_id, account, team, min(float(estimate), left), "reserved", now, now + RESERVE_TTL))
    return left, None


def release(request_id):
    with _registry(True) as c:
        c.execute("DELETE FROM credit_ledger WHERE request_id=? AND state='reserved'", (request_id,))


def settle(request_id, account, team, cost):
    """按实际用量结算。中转会重试上报，重复结算不改变已入账金额。"""
    now = time.time()
    with _registry(True) as c:
        n = c.execute("UPDATE credit_ledger SET amount=?,state='settled',expires=0 WHERE request_id=? AND state='reserved'", (cost, request_id)).rowcount
        if n != 1:   # 预占已过期回收：补记
            c.execute("INSERT OR IGNORE INTO credit_ledger(request_id,account,team,amount,state,created,expires) VALUES(?,?,?,?,?,?,?)",
                      (request_id, account, team, cost, "settled", now, 0))


def adjust(request_id, cost):
    """待定价的调用补定价后，同步赠送额度账本。"""
    with _registry(True) as c:
        c.execute("UPDATE credit_ledger SET amount=? WHERE request_id=? AND state='settled'", (cost, request_id))


# ---------------- 付款来源 ----------------
def connected(account):
    with _registry() as c:
        return bool(c.execute("SELECT 1 FROM tokenpay_accounts WHERE account=?", (account,)).fetchone())


def custom_team_model(cfg, provider=None):
    """团队自己填写的模型接口。旧版团队级 TokenDance 授权不算，已改为每人连接自己的 TokenPay。"""
    if provider is None:
        provider = (cfg.get("team_provider") or "custom") if cfg.get("own_upstream") else ""
    return provider == "custom"


def decide(actor=None, provider=None):
    """本次调用由谁付款。返回 dict(kind, account, member, reason)。"""
    if store.team_id() == "legacy":
        return {"kind": "team", "account": None, "member": None, "reason": ""}
    member, account = identify(actor or capture())
    out = {"kind": "team", "account": account, "member": member, "reason": ""}
    with store.project_scope("default"):
        cfg = store.conf()
    if account is None or custom_team_model(cfg, provider):
        return out
    import platform_admin
    has = credit(account)
    if has["left"] > 0 and not platform_admin.team_settings(store.team_id()).get("disabled"):
        if has["left"] > has["reserved"] or not connected(account):
            return dict(out, kind="credit")
    if connected(account):
        return dict(out, kind="personal")
    return dict(out, kind="none", reason=EMPTY if has["claimed"] else NONE_YET)
