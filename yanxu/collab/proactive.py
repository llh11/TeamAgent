"""主动式 AI · 信号引擎（第 10 步）。

先用规则，再用模型：问题由确定性规则直接查数据库发现，不调用模型、不消耗额度，结果可复现。
本模块只负责“发现问题”：生成信号、去重、标记已解决、调度评估。通知、界面、执行动作在后续步骤实现。

- 规则是纯函数：输入一份数据快照（dict），输出信号列表；阈值从团队设置 proactive 读取，缺省用 DEFAULTS。
- 信号存放在团队的 default 项目库 signals 表；同一 dedupe_key 在冷却期内只更新原记录。
- 评估调度：recovery 巡检线程每轮调用 tick()；按周期（默认 15 分钟）或被标记“需要评估”时执行。
  多进程/多机部署用 signal_evals 表的唯一槽位做锁，同一团队同一周期只评估一次（数据库是各进程共享的，
  因此不依赖 Redis；作业很轻，直接在巡检线程内执行，不占用 RQ 队列）。
- 即时触发：任务交付、审核退回、约定变更、模型账户状态变化处调用 mark_dirty()，下一轮巡检（约 10 秒）立即评估。
"""
from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field

import store

log = logging.getLogger(__name__)

SEVERITIES = ("info", "warn", "high")
DEFAULTS = {
    "eval_minutes": 15,          # 定时评估周期
    "cooldown_hours": 6,         # 同一问题在冷却期内只更新原信号
    "task_overdue_factor": 2.0,  # 超过预计时长的倍数仍未提交才提醒
}
DONE = ("done", "review")        # 已交付（含待验收）
ALLOW_ZERO: set = set()         # 允许取 0（表示关闭该项）的阈值键
TEAM_RULES: set = set()         # 团队级规则：每轮只评估一次，信号记在 default 项目下
SNAPSHOT_HOOKS: list = []       # 后续步骤给项目快照补数据
TEAM_SNAPSHOT_HOOKS: list = []  # 团队级快照补数据


@dataclass
class Signal:
    type: str
    team: str
    project: str
    subject: dict                 # {"kind": "task"|"member"|"contract"|"cost", "id": ...}
    severity: str
    audience: list                # ["owner"|"admin"|"member:<id>"|"org_owner"]
    evidence: dict                # 来源记录 ID、时间、可跳转链接
    dedupe_key: str
    suggested_actions: list = field(default_factory=list)   # [{"name": 动作名, "args": {...}}]，第 12 步才执行
    created_at: float = 0.0

    def __post_init__(self):
        if self.severity not in SEVERITIES:
            raise ValueError("severity 只能是 info / warn / high")
        for a in self.audience:
            if not (a in ("owner", "admin", "org_owner") or (a.startswith("member:") and a[7:].isdigit())):
                raise ValueError("audience 无效：" + a)


# ---------------- 规则 ----------------
RULES: dict = {}


def rule(name, feature=None):
    """登记规则。feature 为功能模块名（第 05 步）；模块关闭时规则不运行。"""
    def wrap(fn):
        RULES[name] = (fn, feature)
        return fn
    return wrap


def _link(snap, kind, ident):
    return f"/app?project={snap['project']}#{kind}-{ident}"


@rule("task_overdue")
def task_overdue(snap):
    """任务开工后超过预计时长的 N 倍（默认 2 倍）仍未提交，提醒负责人。恰好等于阈值不提醒。"""
    factor = float(snap["settings"]["task_overdue_factor"])
    now, out = snap["now"], []
    for t in snap["tasks"]:
        if t["status"] != "doing" or not t.get("started_at") or not t.get("assignee"):
            continue
        limit = factor * max(int(t.get("est_min") or 0), 1) * 60
        elapsed = now - float(t["started_at"])
        if elapsed <= limit:
            continue
        out.append(Signal(
            type="task_overdue", team=snap["team"], project=snap["project"],
            subject={"kind": "task", "id": t["id"]},
            severity="high" if elapsed > 2 * limit else "warn",
            audience=["owner", f"member:{t['assignee']}"],
            evidence={"task_id": t["id"], "title": t.get("title") or "", "started_at": t["started_at"], "assignee": t["assignee"],
                      "status": t["status"], "est_min": t.get("est_min"), "elapsed_min": round(elapsed / 60),
                      "link": _link(snap, "task", t["id"])},
            dedupe_key=f"task_overdue:{snap['project']}:{t['id']}",
            suggested_actions=[{"name": "remind_owner", "args": {"task_id": t["id"]}},
                               {"name": "reassign", "args": {"task_id": t["id"]}},
                               {"name": "split_task", "args": {"task_id": t["id"]}}],
            created_at=now))
    return out


@rule("upstream_delivered")
def upstream_delivered(snap):
    """上游任务都已交付、下游任务仍待开工时，提醒下游负责人可以开始。
    第 17 步：上游的约定已确认（且不是硬依赖）也算可以开工——按约定先行。"""
    by_id = {t["id"]: t for t in snap["tasks"]}
    agreed = snap.get("agreed_contracts") or {}
    now, out = snap["now"], []
    for t in snap["tasks"]:
        deps = t.get("deps") or []
        if t["status"] != "todo" or not deps or not t.get("assignee"):
            continue
        ups = [by_id.get(d) for d in deps]
        hard = set(t.get("hard_deps") or [])
        by_contract = [u for u in ups if u and u["status"] not in DONE and u["id"] in agreed and str(u["id"]) not in hard]
        if not all(u and (u["status"] in DONE or u in by_contract) for u in ups):
            continue
        last = max(ups, key=lambda u: float(u.get("finished_at") or 0))
        out.append(Signal(
            type="upstream_delivered", team=snap["team"], project=snap["project"],
            subject={"kind": "task", "id": t["id"]}, severity="info",
            audience=[f"member:{t['assignee']}"],
            evidence={"task_id": t["id"], "title": t.get("title") or "", "upstream": [u["id"] for u in ups], "assignee": t["assignee"],
                      "status": t["status"], "delivered_at": last.get("finished_at"), "link": _link(snap, "task", t["id"]),
                      "reason": "contract" if by_contract else "upstream", "contracts": [agreed[u["id"]] for u in by_contract]},
            dedupe_key=f"upstream_delivered:{snap['project']}:{t['id']}",
            suggested_actions=[{"name": "start_task", "args": {"task_id": t["id"]}}],
            created_at=now))
    return out


def run_rules(snap, enabled=None):
    """对一份快照运行全部（或指定）规则，返回 (信号列表, 已运行的规则名)。"""
    signals, ran = [], []
    for name, (fn, feature) in RULES.items():
        if enabled is not None and name not in enabled:
            continue
        ran.append(name)
        signals += fn(snap)
    return signals, ran


# ---------------- 快照 ----------------
def settings():
    with store.project_scope("default"):
        own = store.conf().get("proactive") or {}
    merged = dict(DEFAULTS)
    for k, v in own.items() if isinstance(own, dict) else ():
        if k in DEFAULTS and isinstance(v, (int, float)) and not isinstance(v, bool) and (v > 0 or v == 0 and k in ALLOW_ZERO):
            merged[k] = v
    return merged


def _deps(raw):
    try:
        value = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    return [int(x) for x in value if isinstance(x, int) or (isinstance(x, str) and x.isdigit())]


def build_snapshot(project, now=None, conf=None):
    """读取当前团队某个项目的数据快照（只读）。"""
    with store.project_scope(project):
        tasks = store.rows("SELECT id,title,assignee,status,est_min,progress,priority,deps,started_at,finished_at,blocked_at,created_at FROM tasks")
    for t in tasks:
        t["deps"] = _deps(t.get("deps"))
    snap = {"team": store.team_id(), "project": project, "now": float(now if now is not None else time.time()),
            "settings": conf or settings(), "tasks": tasks}
    for hook in SNAPSHOT_HOOKS:
        snap = hook(snap)
    return snap


def build_team_snapshot(now=None, conf=None):
    """团队级快照（费用等），项目记为 default。"""
    snap = build_snapshot("default", now, conf)
    for hook in TEAM_SNAPSHOT_HOOKS:
        snap = hook(snap)
    return snap


def recheck(sig):
    """按当前数据重跑信号对应的规则，仍能得到同一 dedupe_key 返回 True（第 12 步执行动作前校验）。"""
    if not sig or sig.get("state") != "open" or sig.get("type") not in RULES:
        return False
    snap = build_team_snapshot() if sig["type"] in TEAM_RULES else build_snapshot(sig["project"])
    found, _ = run_rules(snap, [sig["type"]])
    return any(s.dedupe_key == sig["dedupe_key"] for s in found)


# ---------------- 存储 ----------------
def _row(s: Signal, now):
    return (s.type, s.project, s.subject.get("kind", ""), str(s.subject.get("id", "")), s.severity,
            json.dumps(s.audience, ensure_ascii=False), json.dumps(s.evidence, ensure_ascii=False, default=str),
            s.dedupe_key, json.dumps(s.suggested_actions, ensure_ascii=False, default=str))


def save(project, signals, ran, now=None):
    """写入一个项目本轮的评估结果：去重更新、冷却期外重新提醒、消失的问题标记已解决。返回统计。"""
    now = float(now if now is not None else time.time())
    cooldown = float(settings()["cooldown_hours"]) * 3600
    stats = {"new": 0, "updated": 0, "resolved": 0}
    seen, created = set(), []
    with store.project_scope("default"), store.tx() as db:
        for s in signals:
            if s.dedupe_key in seen:
                continue
            seen.add(s.dedupe_key)
            old = db.execute("SELECT id,state,created_at,resolved_at FROM signals WHERE dedupe_key=? ORDER BY id DESC LIMIT 1",
                             (s.dedupe_key,)).fetchone()
            old = dict(old) if old else None
            if old and old["state"] == "handled" and now - float(old["resolved_at"] or 0) < cooldown:
                continue   # 第 12 步：已由人处理的问题，冷却期内不再提醒
            fresh = old and (old["state"] == "open" and now - float(old["created_at"]) < cooldown
                             or old["state"] == "resolved" and now - float(old["resolved_at"] or 0) < cooldown)
            if fresh:
                db.execute("UPDATE signals SET severity=?,audience=?,evidence=?,actions=?,state='open',resolved_at=NULL,"
                           "updated_at=?,seen_count=seen_count+1 WHERE id=?",
                           (s.severity, json.dumps(s.audience, ensure_ascii=False),
                            json.dumps(s.evidence, ensure_ascii=False, default=str),
                            json.dumps(s.suggested_actions, ensure_ascii=False, default=str), now, old["id"]))
                stats["updated"] += 1
                continue
            if old and old["state"] == "open":   # 冷却期已过：旧信号收尾，新开一条以便重新提醒
                db.execute("UPDATE signals SET state='superseded',resolved_at=? WHERE id=?", (now, old["id"]))
            sid = db.execute("INSERT INTO signals(type,project,subject_kind,subject_id,severity,audience,evidence,dedupe_key,actions,"
                             "state,created_at,updated_at,seen_count) VALUES(?,?,?,?,?,?,?,?,?,'open',?,?,1)", _row(s, now) + (now, now)).lastrowid
            created.append((sid, s))
            stats["new"] += 1
        if ran:
            marks = ",".join("?" for _ in ran)
            for r in db.execute(f"SELECT id,dedupe_key FROM signals WHERE state='open' AND project=? AND type IN ({marks})",
                                (project, *ran)).fetchall():
                if r["dedupe_key"] not in seen:
                    db.execute("UPDATE signals SET state='resolved',resolved_at=?,updated_at=? WHERE id=?", (now, now, r["id"]))
                    stats["resolved"] += 1
    if created:   # 第 11 步：新信号送到接收人（站内与桌面端），冷却期内的重复信号只更新、不再提醒
        import notify
        stats["notified"] = notify.deliver(project, created, now)
        import channels
        channels.dispatch_signals(project, created, now)   # 第 15 步：按机器人配置同时发到群里（先入队列）
        import orgs as org
        try:
            org.forward_signals(project, created, now)   # 第 19 步：组织级高风险信号推给老板
        except Exception:
            log.exception("Org forward failed")
        import twin
        try:
            twin.on_signals(project, created, now)   # 第 21 步：可以开工时为负责人生成开工准备包
        except Exception:
            log.exception("Twin prep failed")
    return stats


def open_signals(project=None):
    sql, args = "SELECT * FROM signals WHERE state='open'", ()
    if project:
        sql, args = sql + " AND project=?", (project,)
    with store.project_scope("default"):
        out = store.rows(sql + " ORDER BY id", args)
    for r in out:
        for k in ("audience", "evidence", "actions"):
            r[k] = json.loads(r[k] or ("[]" if k != "evidence" else "{}"))
    return out


# ---------------- 评估与调度 ----------------
def claim(slot, now=None):
    """多进程锁：同一团队的同一个槽位只有一个调用方能拿到。"""
    now = float(now if now is not None else time.time())
    token = uuid.uuid4().hex
    with store.project_scope("default"):
        store.run("DELETE FROM signal_evals WHERE ts<?", (now - 2 * 86400,))
        store.run("INSERT OR IGNORE INTO signal_evals(slot,ts,owner) VALUES(?,?,?)", (slot, now, token))
        got = store.row("SELECT owner FROM signal_evals WHERE slot=?", (slot,))
    return bool(got and got["owner"] == token)


def _enabled_rules(team):
    import features
    out = []
    for name, (_, feature) in RULES.items():
        if feature is None or features.feature_enabled(team, feature):
            out.append(name)
    return out


def evaluate_team(team, slot=None, now=None):
    """同步评估一个团队的全部进行中项目。slot 不为空时先抢占槽位，抢不到返回 None（别的进程正在或已经评估）。"""
    import projects
    now = float(now if now is not None else time.time())
    with store.team_scope(team):
        if slot and not claim(slot, now):
            return None
        conf = settings()
        enabled = _enabled_rules(team)
        disabled = [n for n in RULES if n not in enabled]
        local = [n for n in enabled if n not in TEAM_RULES]
        result = {"team": team, "projects": {}}
        for p in projects.listing():
            if p.get("state", "active") != "active":
                continue
            snap = build_snapshot(p["id"], now, conf)
            signals, ran = run_rules(snap, local)
            stats = save(p["id"], signals, ran + [n for n in disabled if n not in TEAM_RULES], now)   # 关闭的模块：旧信号一并收尾
            result["projects"][p["id"]] = stats
        team_rules = [n for n in enabled if n in TEAM_RULES]
        if team_rules or any(n in TEAM_RULES for n in disabled):
            signals, ran = run_rules(build_team_snapshot(now, conf), team_rules) if team_rules else ([], [])
            result["team_rules"] = save("default", signals, ran + [n for n in disabled if n in TEAM_RULES], now)
        return result


_dirty: set = set()
_dirty_lock = threading.Lock()
_last_slot: dict = {}


def mark_dirty(team=None):
    """在任务交付、审核退回、约定变更、模型账户异常等处调用：下一轮巡检立即评估该团队。
    只改进程内集合，可以安全地在数据库事务中调用。"""
    with _dirty_lock:
        _dirty.add(team or store.team_id())


def tick(now=None):
    """recovery 巡检线程每轮在团队作用域内调用。"""
    team = store.team_id()
    now = float(now if now is not None else time.time())
    period = int(now // (float(settings()["eval_minutes"]) * 60))
    with _dirty_lock:
        dirty = team in _dirty
        _dirty.discard(team)
    if dirty:
        slot = f"d:{int(now // 30)}"          # 即时触发：30 秒内多次标记只评估一次
    elif _last_slot.get(team) != period:
        slot = f"p:{period}"
    else:
        return None
    _last_slot[team] = period
    try:
        out = evaluate_team(team, slot=slot, now=now)
        if out is None and dirty:   # 同一 30 秒窗口已评估过：标记不丢，下一个窗口再评估
            with _dirty_lock:
                _dirty.add(team)
        return out
    except Exception:
        log.exception("Signal evaluation failed for team %s", team[:8])
        return None
