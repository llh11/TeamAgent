"""外部渠道（二）：邮件（第 16 步）。

- SMTP 由网站管理员在平台设置中配置（主机、端口、账号、密码、发件人），密码只写不读；必须使用 TLS
  （465 端口用 SMTPS，其余端口强制 STARTTLS，服务器不支持时拒绝发送）。未配置时邮件渠道整体不可用，接口给出原因。
- 成员在个人设置里填写接收提醒的邮箱，验证码（10 分钟有效，同一邮箱每小时最多 5 次）验证后才接收；
  已验证邮箱记在账号上（accounts.sqlite3 的 account_emails），加入其他团队时直接复用。
- 发送先写入 mail_outbox，复用第 15 步的退避重试（channels.RETRY_DELAYS）；每人每天最多 5 封，简报除外。
- 每封邮件底部有“退订此类邮件”（带签名的一次性令牌，只能用于退订，不能登录或调用其他接口）与“管理提醒设置”链接。
- 简报为 HTML + 纯文本双版本；其余提醒为纯文本。日志与接口中不出现 SMTP 密码。
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import html
import json
import logging
import re
import secrets
import smtplib
import ssl
import time
import uuid
from email.message import EmailMessage

from flask import Blueprint, g, request

import notify
import store
from auth import fail, member_required, ok

log = logging.getLogger(__name__)
bp = Blueprint("mail", __name__)
CODE_TTL = 600
CODES_PER_HOUR = 5
DAILY_MAILS = 5
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,190}\.[A-Za-z]{2,24}$")
UNAVAILABLE = "网站管理员还没有配置发信邮箱（SMTP），邮件提醒暂不可用。"


# ---------------- 平台 SMTP 配置 ----------------
def smtp_conf():
    with store.project_scope("default"):
        c = store.platform_conf().get("platform_smtp") or {}
    return c if isinstance(c, dict) else {}


def available():
    c = smtp_conf()
    return bool(c.get("host") and c.get("port") and c.get("sender"))


def ssl_context():
    """TLS 上下文：校验证书与主机名。测试中替换为信任本地自签证书。"""
    return ssl.create_default_context()


def _check_host(host, port):
    """出站校验：SMTP 主机不能解析到本机或内网（netguard）。测试中放行本地假服务器。"""
    import netguard
    netguard.check(f"https://{host}:{int(port)}/")


def send_mail(to, subject, text, html_body=None):
    """通过平台 SMTP 发送一封邮件；必须 TLS。失败抛出不含密码的 RuntimeError。"""
    c = smtp_conf()
    if not available():
        raise RuntimeError(UNAVAILABLE)
    host, port = str(c["host"]), int(c["port"])
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = c["sender"], to, subject
    msg.set_content(text)
    if html_body:
        msg.add_alternative(html_body, subtype="html")
    try:
        _check_host(host, port)
        ctx = ssl_context()
        if port == 465 or c.get("security") == "ssl":
            server = smtplib.SMTP_SSL(host, port, timeout=20, context=ctx)
        else:
            server = smtplib.SMTP(host, port, timeout=20)
            server.ehlo()
            if not server.has_extn("starttls"):
                server.quit()
                raise RuntimeError("发信服务器不支持 TLS，已拒绝以明文发送")
            server.starttls(context=ctx)
            server.ehlo()
        with server:
            if c.get("username"):
                server.login(str(c["username"]), str(c.get("password") or ""))
            server.send_message(msg)
    except RuntimeError:
        raise
    except smtplib.SMTPAuthenticationError:
        raise RuntimeError("发信邮箱登录失败，请网站管理员检查账号与密码") from None
    except (smtplib.SMTPException, OSError, ssl.SSLError, ValueError) as e:
        raise RuntimeError(f"邮件发送失败（{type(e).__name__}）") from None


# ---------------- 账号邮箱 ----------------
def _account_of(member_id, team=None):
    import accounts
    with accounts.registry() as c:
        r = c.execute("SELECT account FROM memberships WHERE team=? AND member=?", (team or store.team_id(), member_id)).fetchone()
    return r[0] if r else None


def verified_email(member_id, team=None):
    import accounts
    acct = _account_of(member_id, team)
    if not acct:
        return None
    with accounts.registry() as c:
        r = c.execute("SELECT email FROM account_emails WHERE account=? AND verified IS NOT NULL", (acct,)).fetchone()
    return r[0] if r else None


def _hash(code, email):
    return hashlib.sha256(f"{email}:{code}".encode()).hexdigest()


@bp.get("/api/me/email")
@member_required()
def email_get():
    import accounts
    acct = _account_of(g.me["id"])
    row = None
    if acct:
        with accounts.registry() as c:
            row = c.execute("SELECT email,verified FROM account_emails WHERE account=?", (acct,)).fetchone()
    return ok(email=row[0] if row else "", verified=bool(row and row[1]), available=available(),
              reason="" if available() else UNAVAILABLE, has_account=bool(acct))


@bp.post("/api/me/email")
@member_required()
def email_set():
    """填写邮箱并发送验证码；同一邮箱每小时最多 5 次，验证码 10 分钟有效。"""
    import accounts
    if not available():
        return fail(UNAVAILABLE, 409, reason_code="smtp_unavailable")
    acct = _account_of(g.me["id"])
    if not acct:
        return fail("令牌登录的成员没有账号，无法绑定邮箱。请用账号登录后再设置。", 409)
    email = str((request.get_json(silent=True) or {}).get("email") or "").strip().lower()
    if not EMAIL_RE.fullmatch(email):
        return fail("邮箱格式不正确，请检查后重试")
    now = time.time()
    code = f"{secrets.randbelow(10**6):06d}"
    with accounts.registry(write=True) as c:
        n = c.execute("SELECT COUNT(*) FROM email_codes WHERE email=? AND ts>?", (email, now - 3600)).fetchone()[0]
        if n >= CODES_PER_HOUR:
            return fail("这个邮箱 1 小时内发送验证码太多次了，请稍后再试", 429, reason_code="email_code_rate")
        c.execute("DELETE FROM email_codes WHERE ts<?", (now - 86400,))
        c.execute("INSERT INTO email_codes(email,account,code_hash,expires,ts) VALUES(?,?,?,?,?)", (email, acct, _hash(code, email), now + CODE_TTL, now))
        old = c.execute("SELECT email FROM account_emails WHERE account=?", (acct,)).fetchone()
        if not old:
            c.execute("INSERT INTO account_emails(account,email,verified) VALUES(?,?,NULL)", (acct, email))
        elif old[0] != email:   # 换邮箱：旧的验证作废，新邮箱验证后才接收
            c.execute("UPDATE account_emails SET email=?,verified=NULL WHERE account=?", (email, acct))
    try:
        send_mail(email, "TeamAgent 邮箱验证码", f"你的验证码是 {code}，10 分钟内有效。\n\n如果不是你本人操作，请忽略这封邮件。")
    except RuntimeError as e:
        return fail(str(e), 502)
    return ok(sent=True)


@bp.post("/api/me/email/verify")
@member_required()
def email_verify():
    import accounts
    acct = _account_of(g.me["id"])
    code = str((request.get_json(silent=True) or {}).get("code") or "").strip()
    if not acct or not re.fullmatch(r"\d{6}", code):
        return fail("验证码应为 6 位数字")
    now = time.time()
    with accounts.registry(write=True) as c:
        row = c.execute("SELECT email FROM account_emails WHERE account=?", (acct,)).fetchone()
        hit = row and c.execute("SELECT 1 FROM email_codes WHERE account=? AND email=? AND code_hash=? AND expires>?",
                                (acct, row[0], _hash(code, row[0]), now)).fetchone()
        if not hit:
            return fail("验证码不正确或已过期，请重新获取", 400)
        c.execute("UPDATE account_emails SET verified=? WHERE account=?", (now, acct))
        c.execute("DELETE FROM email_codes WHERE account=?", (acct,))
    return ok(email=row[0], verified=True)


# ---------------- 退订令牌：只能用于退订 ----------------
def _signing_key():
    with store.team_scope("legacy"), store.project_scope("default"):
        key = store.conf().get("mail_signing_key")
        if not key:
            key = secrets.token_hex(32)
            store.set_cfg("mail_signing_key", key)
    return key.encode()


def _b64(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def unsubscribe_token(team, member_id, type_, now=None):
    payload = json.dumps({"p": "unsub", "t": team, "m": member_id, "k": type_, "n": uuid.uuid4().hex,
                          "e": int((now or time.time()) + 60 * 86400)}, separators=(",", ":")).encode()
    sig = hmac.new(_signing_key(), payload, hashlib.sha256).digest()
    return "u1." + _b64(payload) + "." + _b64(sig)


def _read_token(tok):
    try:
        ver, body, sig = str(tok or "").split(".")
        payload = _unb64(body)
        good = hmac.compare_digest(hmac.new(_signing_key(), payload, hashlib.sha256).digest(), _unb64(sig))
        data = json.loads(payload)
    except (ValueError, TypeError):
        return None
    if ver != "u1" or not good or data.get("p") != "unsub" or data.get("e", 0) < time.time():
        return None
    return data


PAGE = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>退订邮件提醒</title>"
        "<body style='font-family:sans-serif;max-width:520px;margin:48px auto;padding:0 16px;line-height:1.7'>{body}</body>")


@bp.get("/mail/unsubscribe")
def unsubscribe_page():
    """邮件里的退订链接：先显示确认页（防止邮件客户端预取时误退订），点击确认后才退订。"""
    data = _read_token(request.args.get("t"))
    if not data:
        return PAGE.format(body="<h1>链接无效或已过期</h1><p>请登录 TeamAgent，在 团队设置 → 提醒 中管理邮件提醒。</p>"), 400
    label = html.escape(notify.TYPES.get(data["k"], {}).get("label", "这类"))
    tok = html.escape(request.args.get("t"), quote=True)
    return PAGE.format(body=f"<h1>退订「{label}」邮件</h1><p>退订后不再收到这类邮件，站内提醒不受影响。</p>"
                            f"<form method=post action='/mail/unsubscribe'><input type=hidden name=t value='{tok}'>"
                            "<button type=submit>确认退订</button></form>")


@bp.post("/mail/unsubscribe")
def unsubscribe():
    tok = request.form.get("t") or (request.get_json(silent=True) or {}).get("t")
    data = _read_token(tok)
    if not data:
        return PAGE.format(body="<h1>链接无效或已过期</h1>"), 400
    with store.team_scope(data["t"]), store.project_scope("default"):
        if store.row("SELECT ts FROM mail_unsub_used WHERE nonce=?", (data["n"],)):   # 一次性：用过的令牌不能再用
            return PAGE.format(body="<h1>这个退订链接已经用过了</h1><p>如需调整，请登录后在 团队设置 → 提醒 中管理。</p>"), 400
        store.run("INSERT OR IGNORE INTO mail_unsub_used(nonce,ts) VALUES(?,?)", (data["n"], time.time()))
        mine = notify.member_prefs(int(data["m"]))
        email_types = dict(mine.get("email_types") or {})
        email_types[data["k"]] = False
        mine["email_types"] = email_types
        notify._save_member(int(data["m"]), mine)
    label = html.escape(notify.TYPES.get(data["k"], {}).get("label", "这类"))
    return PAGE.format(body=f"<h1>已退订「{label}」邮件</h1><p>以后不再收到这类邮件。可以随时在 团队设置 → 提醒 中重新开启。</p>")


# ---------------- 投递 ----------------
def _origin():
    import channels
    return channels.public_origin()


def _footer(team, member_id, type_):
    tok = unsubscribe_token(team, member_id, type_)
    return (f"{_origin()}/mail/unsubscribe?t={tok}", f"{_origin()}/app#team-settings/notify")


def compose(team, member_id, type_, title, body, link, data=None):
    """返回 (主题, 纯文本, HTML 或 None)。只含摘要与链接。"""
    unsub, manage = _footer(team, member_id, type_)
    text = f"{title}\n\n{body}\n\n在 TeamAgent 中查看：{link}\n\n—\n退订此类邮件：{unsub}\n管理提醒设置：{manage}\n"
    if type_ != "brief":
        return f"[TeamAgent] {title}", text, None
    rows = "".join(f"<li>{html.escape(line)}</li>" for line in (body or "").splitlines() if line.strip())
    page = (f"<div style='font-family:sans-serif;line-height:1.7;max-width:640px'><h2>{html.escape(title)}</h2><ul>{rows}</ul>"
            f"<p><a href='{html.escape(link, quote=True)}'>在 TeamAgent 中查看</a></p><hr>"
            f"<p style='font-size:12px;color:#666'><a href='{html.escape(unsub, quote=True)}'>退订此类邮件</a> · "
            f"<a href='{html.escape(manage, quote=True)}'>管理提醒设置</a></p></div>")
    return f"[TeamAgent] {title}", text, page


def _local_day(now):
    return dt.datetime.fromtimestamp(now, notify._zone(notify.team_prefs()["tz"])).strftime("%Y-%m-%d")


def enqueue(member_id, type_, title, body, link, now=None):
    """按成员偏好入队：邮件渠道开启、该类型选择了邮件、邮箱已验证、未超过每日 5 封（简报除外）。返回是否入队。"""
    now = float(now if now is not None else time.time())
    if not available():
        return False
    prefs = notify.effective(member_id)
    if not prefs["channels"].get("email") or not prefs.get("email_types", {}).get(type_):
        return False
    to = verified_email(member_id)
    if not to:
        return False
    day = _local_day(now)
    with store.project_scope("default"):
        if type_ != "brief":
            sent = int(store.row("SELECT COUNT(*) AS n FROM mail_outbox WHERE member_id=? AND day=? AND type!='brief'", (member_id, day))["n"])
            if sent >= DAILY_MAILS:
                return False
        subject, text, page = compose(store.team_id(), member_id, type_, title, body, link if link.startswith("http") else _origin() + link)
        store.run("INSERT INTO mail_outbox(member_id,type,subject,text,html,state,attempts,next_at,day,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                  (member_id, type_, subject, text, page or "", "queued", 0, now, day, now))
    return True


def tick(now=None):
    """巡检线程调用：发送到期的邮件，失败按第 15 步的退避间隔重试 3 次。"""
    import channels
    now = float(now if now is not None else time.time())
    out = []
    with store.project_scope("default"):
        due = store.rows("SELECT id FROM mail_outbox WHERE state='queued' AND next_at<=? ORDER BY id LIMIT 50", (now,))
    for row in due:
        token = uuid.uuid4().hex
        with store.project_scope("default"):
            store.run("UPDATE mail_outbox SET state='sending',owner=? WHERE id=? AND state='queued'", (token, row["id"]))
            item = store.row("SELECT * FROM mail_outbox WHERE id=?", (row["id"],))
        if not item or item["owner"] != token:
            continue
        to = verified_email(item["member_id"])
        try:
            if not to:
                raise RuntimeError("邮箱已解除验证")
            send_mail(to, item["subject"], item["text"], item["html"] or None)
            ok_, detail = True, "已送达"
        except RuntimeError as e:
            ok_, detail = False, str(e)
        attempts = int(item["attempts"]) + 1
        with store.project_scope("default"):
            if ok_:
                store.run("UPDATE mail_outbox SET state='sent',attempts=?,sent_at=?,detail=? WHERE id=?", (attempts, now, detail, item["id"]))
            elif attempts <= len(channels.RETRY_DELAYS) and to:
                store.run("UPDATE mail_outbox SET state='queued',owner=NULL,attempts=?,next_at=?,detail=? WHERE id=?",
                          (attempts, now + channels.RETRY_DELAYS[attempts - 1], detail, item["id"]))
            else:
                store.run("UPDATE mail_outbox SET state='failed',attempts=?,detail=? WHERE id=?", (attempts, detail, item["id"]))
        out.append((item["id"], ok_, detail))
    return out


# ---------------- 平台设置：网站管理员 ----------------
@bp.get("/api/platform/smtp")
def smtp_get():
    import platform_admin
    err = platform_admin._admin()
    if err:
        return err
    c = smtp_conf()
    return ok(smtp={"host": c.get("host", ""), "port": c.get("port") or 465, "username": c.get("username", ""),
                    "sender": c.get("sender", ""), "security": c.get("security", "ssl"),
                    "password_tail": ("…" + str(c["password"])[-4:]) if c.get("password") else ""}, available=available())


@bp.post("/api/platform/smtp")
def smtp_set():
    import platform_admin
    err = platform_admin._admin()
    if err:
        return err
    d = request.get_json(silent=True) or {}
    cur = dict(smtp_conf())
    host = str(d.get("host", cur.get("host", ""))).strip().lower()
    if host and not re.fullmatch(r"[a-z0-9.\-]{1,253}", host):
        return fail("SMTP 主机格式不正确，例如 smtp.exmail.qq.com")
    try:
        port = int(d.get("port", cur.get("port") or 465))
    except (TypeError, ValueError):
        return fail("端口应为数字，常用 465（SSL）或 587（STARTTLS）")
    if not 1 <= port <= 65535:
        return fail("端口应为 1 到 65535 之间的数字")
    sender = str(d.get("sender", cur.get("sender", ""))).strip()
    if sender and not EMAIL_RE.fullmatch(re.sub(r"^.*<(.+)>$", r"\1", sender)):
        return fail("发件人应为邮箱地址，例如 TeamAgent <noreply@example.com>")
    security = d.get("security", cur.get("security", "ssl"))
    if security not in ("ssl", "starttls"):
        return fail("加密方式只能是 SSL 或 STARTTLS（必须使用 TLS）")
    cur.update(host=host, port=port, sender=sender, security=security, username=str(d.get("username", cur.get("username", "")))[:200])
    if d.get("password"):
        cur["password"] = str(d["password"])[:200]
    if d.get("clear"):
        cur = {}
    store.set_cfg("platform_smtp", cur)   # platform_admin._admin() 已切到平台配置库
    store.event(None, "platform", f"网站管理员 {g.account['name']} 更新了发信邮箱设置")
    return ok(available=available())
