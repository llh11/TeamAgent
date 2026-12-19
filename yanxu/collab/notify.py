"""主动式 AI · 通知中心与提醒偏好（第 11 步）。

信号（hub/proactive.py）按 audience 展开到具体成员，写入 notifications 表。主动但不打扰：
- 同一个人在 MERGE_WINDOW 内收到的同类未读提醒合并为一条（例如“3 个任务超时”）；
- 免打扰时段（默认 23:00–08:00，按成员时区）内产生的提醒延后到时段结束送达；
- 每日送达上限（默认 10 条），超出的并入每日汇总，次日免打扰结束时送达；
- 每类提醒都能一键关闭；团队管理员设团队默认值，成员只能在默认值基础上调低。
渠道目前只有站内（网页铃铛）与桌面端（TeamAgent 待办窗口），外部渠道在第 15、16 步。
"""
from __future__ import annotations

import datetime as dt
import json
import time
from zoneinfo import ZoneInfo

from flask import Blueprint, g, request

import store
from auth import fail, member_required, ok

bp = Blueprint("notify", __name__)

MERGE_WINDOW = 2 * 3600
TYPES = {
    "task_overdue": {"label": "任务超时", "group": "{n} 个任务超时"},
    "upstream_delivered": {"label": "上游已交付，可以开工", "group": "{n} 个任务可以开工"},
}
CHANNELS = {"site": "站内（网页铃铛）", "desktop": "桌面端（TeamAgent 待办窗口）", "email": "邮件（需先验证邮箱，按类型选择）"}
DEFAULTS = {"types": {}, "channels": {"site": True, "desktop": True},
            "quiet": {"start": "23:00", "end": "08:00"}, "daily_limit": 10, "tz": "Asia/Shanghai"}
SNOOZE = {"1h": "1 小时后", "tomorrow": "明天"}


def register_type(key, label, group):
    """后续步骤的规则登记自己的提醒类型（显示名与合并标题）。"""
    TYPES[key] = {"label": label, "group": group}


# ---------------- 偏好 ----------------
def _hhmm(value):
    if not isinstance(value, str) or len(value) != 5 or value[2] != ":":
        raise ValueError("时间格式应为 HH:MM")
    h, m = int(value[:2]), int(value[3:])
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError("时间格式应为 HH:MM")
    return value


def _zone(name):
    try:
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - 未知时区按默认时区处理
        return ZoneInfo(DEFAULTS["tz"])


def team_prefs():
    with store.project_scope("default"):
        raw = store.conf().get("notify_defaults") or {}
    out = json.loads(json.dumps(DEFAULTS))
    if isinstance(raw, dict):
        out["types"].update({k: bool(v) for k, v in (raw.get("types") or {}).items() if k in TYPES})
        out["channels"].update({k: bool(v) for k, v in (raw.get("channels") or {}).items() if k in CHANNELS})
        if "quiet" in raw and (raw["quiet"] is None or isinstance(raw["quiet"], dict)):
            out["quiet"] = raw["quiet"]   # None 表示团队不设免打扰
        if isinstance(raw.get("daily_limit"), int):
            out["daily_limit"] = raw["daily_limit"]
        if isinstance(raw.get("tz"), str):
            out["tz"] = raw["tz"]
    return out


def member_prefs(member_id):
    with store.project_scope("default"):
        r = store.row("SELECT prefs FROM notify_prefs WHERE member_id=?", (member_id,))
    try:
        value = json.loads(r["prefs"]) if r else {}
    except (TypeError, ValueError):
        value = {}
    return value if isinstance(value, dict) else {}


def effective(member_id):
    """成员实际生效的偏好：开关与渠道取“团队且成员”，上限取较小值，免打扰取团队与成员时段的并集。"""
    team, mine = team_prefs(), member_prefs(member_id)
    types = {k: team["types"].get(k, True) and (mine.get("types") or {}).get(k, True) for k in TYPES}
    channels = {k: team["channels"].get(k, True) and (mine.get("channels") or {}).get(k, True) for k in CHANNELS}
    limit = team["daily_limit"]
    if isinstance(mine.get("daily_limit"), int):
        limit = min(limit, mine["daily_limit"])
    quiet = [q for q in (team.get("quiet"), mine.get("quiet")) if q]
    email_types = {k: bool((mine.get("email_types") or {}).get(k)) for k in TYPES}   # 第 16 步：邮件按类型由成员选择，默认不发
    return {"types": types, "channels": channels, "daily_limit": limit, "quiet": quiet, "tz": mine.get("tz") or team["tz"],
            "email_types": email_types}


def _in_window(local, window):
    start, end = [int(x[:2]) * 60 + int(x[3:]) for x in (window["start"], window["end"])]
    minute = local.hour * 60 + local.minute
    return start <= minute < end if start < end else (minute >= start or minute < end) if start != end else False


def deliver_time(now, prefs):
    """免打扰时段内产生的提醒延后到时段结束；返回送达时间戳。"""
    zone = _zone(prefs["tz"])
    t = dt.datetime.fromtimestamp(now, zone)
    for _ in range(4):   # 两个时段相接时可能需要再顺延一次
        hit = next((w for w in prefs["quiet"] if _in_window(t, w)), None)
        if not hit:
            break
        h, m = int(hit["end"][:2]), int(hit["end"][3:])
        end = t.replace(hour=h, minute=m, second=0, microsecond=0)
        if end <= t:
            end += dt.timedelta(days=1)
        t = end
    return t.timestamp()


def _day(ts, prefs):
    return dt.datetime.fromtimestamp(ts, _zone(prefs["tz"])).strftime("%Y-%m-%d")


def _next_morning(ts, prefs):
    zone = _zone(prefs["tz"])
    t = dt.datetime.fromtimestamp(ts, zone)
    end = (prefs["quiet"][0]["end"] if prefs["quiet"] else "08:00")
    nxt = (t + dt.timedelta(days=1)).replace(hour=int(end[:2]), minute=int(end[3:]), second=0, microsecond=0)
    return nxt.timestamp()


# ---------------- 投递 ----------------
def _recipients(audience):
    import projects
    with store.project_scope("default"):
        members = {m["id"]: m for m in store.rows("SELECT id,role FROM members WHERE role IN ('admin','member')")}
    out = []
    for a in audience:
        if a.startswith("member:"):
            out.append(int(a[7:]))
        elif a == "admin":
            out += [i for i, m in members.items() if m["role"] == "admin"]
        elif a == "owner":
            owner = projects.owner_id()
            if owner:
                out.append(owner)
        # org_owner 在第 19 步启用
    return [i for i in dict.fromkeys(out) if i in members]


def _text(signal):
    e, kind = signal.evidence or {}, signal.type
    title = e.get("title") or ""
    if kind == "task_overdue":
        return f"任务超时：{title}", f"已进行 {e.get('elapsed_min')} 分钟，预计 {e.get('est_min')} 分钟，仍未提交。"
    if kind == "upstream_delivered":
        if e.get("reason") == "contract":
            return f"可以开工：{title}", "上游的约定已确认，可以按约定先开工；上游交付后再核对真实产出。"
        return f"可以开工：{title}", "上游任务已全部交付，这个任务现在可以开始。"
    if e.get("headline"):   # 第 13 步起的规则在依据里自带一句话标题与说明
        return str(e["headline"])[:120], str(e.get("body") or "")[:300]
    return TYPES.get(kind, {}).get("label", kind), title


def deliver(project, created, now=None):
    """把本轮新产生的信号投递给接收人。created: [(signal_id, Signal)]。返回写入/合并的条数。"""
    now = float(now if now is not None else time.time())
    written = 0
    with store.project_scope("default"):
        for sid, s in created:
            title, body = _text(s)
            item = {"signal": sid, "title": title, "body": body, "link": (s.evidence or {}).get("link", ""), "severity": s.severity}
            for member in _recipients(s.audience):
                prefs = effective(member)
                if not prefs["types"].get(s.type, True) or not any(prefs["channels"].values()):
                    continue
                at = deliver_time(now, prefs)
                status = json.dumps({"site": "delayed" if at > now else "delivered" if prefs["channels"]["site"] else "off",
                                     "desktop": "pending" if prefs["channels"]["desktop"] else "off"})
                written += 1
                from channels import mail
                mail.enqueue(member, s.type, title, body, item["link"] or "/app", now)   # 第 16 步：成员选择了邮件的类型另发邮件
                with store.tx() as db:
                    same = db.execute("SELECT id,n_items,items,severity FROM notifications WHERE member_id=? AND type=? AND project=? "
                                      "AND is_read=0 AND dismissed=0 AND digest=0 AND created_at>? ORDER BY id DESC LIMIT 1",
                                      (member, s.type, project, now - MERGE_WINDOW)).fetchone()
                    if same:
                        same = dict(same)
                        items = (json.loads(same["items"] or "[]") + [item])[-50:]
                        n = int(same["n_items"]) + 1
                        sev = max(same["severity"], s.severity, key=("info", "warn", "high").index)
                        db.execute("UPDATE notifications SET n_items=?,items=?,title=?,body=?,severity=?,link=? WHERE id=?",
                                   (n, json.dumps(items, ensure_ascii=False), TYPES.get(s.type, {}).get("group", "{n} 条提醒").format(n=n),
                                    body, sev, "", same["id"]))
                        continue
                    day = _day(at, prefs)
                    sent = db.execute("SELECT COUNT(*) AS n FROM notifications WHERE member_id=? AND day=? AND digest=0",
                                      (member, day)).fetchone()
                    if int(dict(sent)["n"]) >= prefs["daily_limit"]:
                        digest = db.execute("SELECT id,n_items,items FROM notifications WHERE member_id=? AND day=? AND digest=1",
                                            (member, day)).fetchone()
                        if digest:
                            digest = dict(digest)
                            items = (json.loads(digest["items"] or "[]") + [item])[-100:]
                            n = int(digest["n_items"]) + 1
                            db.execute("UPDATE notifications SET n_items=?,items=?,title=? WHERE id=?",
                                       (n, json.dumps(items, ensure_ascii=False), f"每日汇总：今天另有 {n} 条提醒", digest["id"]))
                        else:
                            db.execute("INSERT INTO notifications(member_id,project,signal_id,type,severity,title,body,link,items,n_items,"
                                       "created_at,deliver_at,channel_status,digest,day) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,1,?)",
                                       (member, "", None, "digest", "info", "每日汇总：今天另有 1 条提醒",
                                        "今天的提醒已达到上限，其余提醒汇总在这里。", "", json.dumps([item], ensure_ascii=False), 1,
                                        now, _next_morning(at, prefs), status, day))
                        continue
                    db.execute("INSERT INTO notifications(member_id,project,signal_id,type,severity,title,body,link,items,n_items,"
                               "created_at,deliver_at,channel_status,digest,day) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,0,?)",
                               (member, project, sid, s.type, s.severity, title, body, item["link"],
                                json.dumps([item], ensure_ascii=False), 1, now, at, status, day))
    return written


# ---------------- 接口 ----------------
def _visible_sql():
    return "member_id=? AND dismissed=0 AND deliver_at<=? AND snoozed_until<=?"


def _view(r):
    r = dict(r)
    r["items"] = json.loads(r.get("items") or "[]")
    r["channel_status"] = json.loads(r.get("channel_status") or "{}")
    r["read"] = bool(r.pop("is_read"))
    r["count"] = r.pop("n_items")
    return r


def unread_count(member_id, now=None):
    now = float(now if now is not None else time.time())
    with store.project_scope("default"):
        r = store.row(f"SELECT COUNT(*) AS n FROM notifications WHERE {_visible_sql()} AND is_read=0", (member_id, now, now))
    return int(r["n"]) if r else 0


@bp.get("/api/notifications")
@member_required()
def listing():
    now = time.time()
    try:
        page = max(1, int(request.args.get("page", 1)))
        size = min(50, max(1, int(request.args.get("size", 20))))
    except ValueError:
        return fail("分页参数无效，请使用正整数")
    sql = f"SELECT * FROM notifications WHERE {_visible_sql()}"
    args = [g.me["id"], now, now]
    if request.args.get("unread") in ("1", "true"):
        sql += " AND is_read=0"
    with store.project_scope("default"):
        rows = store.rows(sql + " ORDER BY deliver_at DESC, id DESC LIMIT ? OFFSET ?", (*args, size + 1, (page - 1) * size))
    return ok(items=[_view(r) for r in rows[:size]], page=page, has_more=len(rows) > size, unread=unread_count(g.me["id"], now))


@bp.get("/api/notifications/unread")
@member_required()
def unread():
    return ok(unread=unread_count(g.me["id"]))


def _mine(nid):
    with store.project_scope("default"):
        r = store.row("SELECT * FROM notifications WHERE id=? AND member_id=?", (nid, g.me["id"]))
    return r


@bp.post("/api/notifications/<int:nid>/<action>")
@member_required()
def act(nid, action):
    r = _mine(nid)
    if not r:
        return fail("没有找到这条提醒，可能已被删除", 404)
    now, d = time.time(), request.get_json(silent=True) or {}
    with store.project_scope("default"):
        if action == "read":
            store.run("UPDATE notifications SET is_read=1 WHERE id=?", (nid,))
        elif action == "dismiss":
            store.run("UPDATE notifications SET dismissed=1,is_read=1 WHERE id=?", (nid,))
        elif action == "snooze":
            key = d.get("for")
            if key not in SNOOZE:
                return fail("请选择稍后提醒的时间：1 小时后或明天")
            prefs = effective(g.me["id"])
            until = now + 3600 if key == "1h" else _next_morning(now, prefs)
            store.run("UPDATE notifications SET snoozed_until=?,is_read=0 WHERE id=?", (until, nid))
        elif action == "mute":
            if r["type"] == "digest":
                return fail("每日汇总不能单独关闭，可以在团队设置 → 提醒中调低每日上限")
            mine = member_prefs(g.me["id"])
            mine.setdefault("types", {})[r["type"]] = False
            _save_member(g.me["id"], mine)
            store.run("UPDATE notifications SET dismissed=1,is_read=1 WHERE member_id=? AND type=?", (g.me["id"], r["type"]))
        else:
            return fail("不支持的操作", 404)
    return ok(unread=unread_count(g.me["id"]))


@bp.post("/api/notifications/read-all")
@member_required()
def read_all():
    now = time.time()
    with store.project_scope("default"):
        store.run(f"UPDATE notifications SET is_read=1 WHERE {_visible_sql()}", (g.me["id"], now, now))
    return ok(unread=0)


def _save_member(member_id, prefs):
    with store.project_scope("default"):
        store.run("INSERT OR REPLACE INTO notify_prefs(member_id,prefs,updated_at) VALUES(?,?,?)",
                  (member_id, json.dumps(prefs, ensure_ascii=False), time.time()))


def _clean(d, base=None):
    """校验偏好输入；base 为团队默认值时，成员只能调低。返回清洗后的 dict。"""
    out = {}
    if "types" in d:
        if not isinstance(d["types"], dict) or any(k not in TYPES or not isinstance(v, bool) for k, v in d["types"].items()):
            raise ValueError("提醒类型无效")
        out["types"] = d["types"]
    if "channels" in d:
        if not isinstance(d["channels"], dict) or any(k not in CHANNELS or not isinstance(v, bool) for k, v in d["channels"].items()):
            raise ValueError("提醒渠道无效")
        out["channels"] = d["channels"]
    if "email_types" in d:
        if not isinstance(d["email_types"], dict) or any(k not in TYPES or not isinstance(v, bool) for k, v in d["email_types"].items()):
            raise ValueError("邮件提醒类型无效")
        out["email_types"] = d["email_types"]
    if "daily_limit" in d:
        v = d["daily_limit"]
        if not isinstance(v, int) or isinstance(v, bool) or not 0 <= v <= 200:
            raise ValueError("每日上限应为 0 到 200 之间的整数")
        out["daily_limit"] = v
    if "quiet" in d:
        q = d["quiet"]
        if q is not None:
            if not isinstance(q, dict):
                raise ValueError("免打扰时段无效")
            q = {"start": _hhmm(q.get("start")), "end": _hhmm(q.get("end"))}
        out["quiet"] = q
    if "tz" in d:
        try:
            ZoneInfo(str(d["tz"]))
        except Exception:  # noqa: BLE001
            raise ValueError("时区无效，例如 Asia/Shanghai") from None
        out["tz"] = str(d["tz"])
    if base is not None:
        for k, v in (out.get("types") or {}).items():
            if v and not base["types"].get(k, True):
                raise ValueError(f"团队已关闭「{TYPES[k]['label']}」提醒，成员不能单独开启")
        for k, v in (out.get("channels") or {}).items():
            if v and not base["channels"].get(k, True):
                raise ValueError(f"团队已关闭{CHANNELS[k]}渠道，成员不能单独开启")
        if out.get("daily_limit", 0) > base["daily_limit"]:
            raise ValueError(f"每日上限不能超过团队默认的 {base['daily_limit']} 条")
    return out


@bp.get("/api/notify/prefs")
@member_required()
def prefs_get():
    return ok(team=team_prefs(), mine=member_prefs(g.me["id"]), effective=effective(g.me["id"]),
              types=[{"key": k, "label": v["label"]} for k, v in TYPES.items()],
              channels=[{"key": k, "label": v} for k, v in CHANNELS.items()], can_edit_team=g.me["role"] == "admin")


@bp.post("/api/notify/prefs")
@member_required()
def prefs_set():
    d = request.get_json(silent=True) or {}
    try:
        clean = _clean(d, team_prefs())
    except ValueError as e:
        return fail(str(e))
    mine = member_prefs(g.me["id"])
    for k, v in clean.items():
        mine[k] = {**(mine.get(k) or {}), **v} if k in ("types", "channels", "email_types") else v
    _save_member(g.me["id"], mine)
    return ok(effective=effective(g.me["id"]), mine=mine)


@bp.post("/api/notify/team-prefs")
@member_required(admin=True)
def team_prefs_set():
    d = request.get_json(silent=True) or {}
    try:
        clean = _clean(d)
    except ValueError as e:
        return fail(str(e))
    with store.project_scope("default"):
        raw = store.conf().get("notify_defaults") or {}
        for k, v in clean.items():
            raw[k] = {**(raw.get(k) or {}), **v} if k in ("types", "channels") else v
        store.set_cfg("notify_defaults", raw)
    store.event(None, "settings", "管理员更新了团队提醒默认值")
    return ok(team=team_prefs())
