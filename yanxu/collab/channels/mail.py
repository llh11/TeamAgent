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
import shutil
import smtplib
import socket
import ssl
import struct
import subprocess
import time
import urllib.error
import urllib.request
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
DEFAULT_SENDER = "TeamAgent <noreply@teamagents.top>"
DEFAULT_RESEND_URL = "https://api.resend.com/emails"
UNAVAILABLE = "网站管理员还没有配置发信邮箱（SMTP 或免 SMTP 发信），邮件提醒暂不可用。"


# ---------------- 平台发信配置（支持 免SMTP本机直发 / 免SMTP HTTPS接口 / 自定义SMTP） ----------------
def smtp_conf():
    with store.project_scope("default"):
        c = store.platform_conf().get("platform_smtp") or {}
    return c if isinstance(c, dict) else {}


def mail_mode(c=None):
    c = smtp_conf() if c is None else (c or {})
    m = str(c.get("mode") or "").strip().lower()
    if m in ("direct", "resend", "smtp"):
        return m
    if c.get("host"):
        return "smtp"
    if c.get("api_key"):
        return "resend"
    return ""


def _effective_sender(c):
    return str(c.get("sender") or "").strip() or DEFAULT_SENDER


_PORT25 = {"ts": 0.0, "ok": None}
DIRECT_BLOCKED = "本机自发不可用：服务器 25 端口出站被封，请改用 HTTPS 发信接口或自定义 SMTP"


def direct_ok(now=None):
    """本机自发要求服务器能连出 25 端口；探测结果缓存 10 分钟。"""
    import socket
    now = float(now if now is not None else time.time())
    if _PORT25["ok"] is not None and now - _PORT25["ts"] < 600:
        return _PORT25["ok"]
    ok_ = False
    for host in ("mx1.qq.com", "gmail-smtp-in.l.google.com"):
        try:
            with socket.create_connection((host, 25), timeout=5):
                ok_ = True
                break
        except OSError:
            continue
    _PORT25.update(ts=now, ok=ok_)
    return ok_


def available():
    c = smtp_conf()
    m = mail_mode(c)
    if m == "direct":
        return direct_ok()
    if m == "resend":
        return bool(c.get("api_key") and _effective_sender(c))
    if m == "smtp":
        return bool(c.get("host") and c.get("port") and c.get("sender"))
    return False


def ssl_context():
    """TLS 上下文：校验证书与主机名。测试中替换为信任本地自签证书。"""
    return ssl.create_default_context()


def _check_host(host, port):
    """出站校验：目标主机不能解析到本机或内网（netguard）。测试中放行本地假服务器。"""
    import netguard
    netguard.check(f"https://{host}:{int(port)}/")


def _check_url(url):
    import netguard
    netguard.check(url)


def _dns_mx_udp(domain, server="8.8.8.8", timeout=4):
    """零依赖纯 Python UDP DNS MX 查询，避免依赖 dnspython。"""
    tid = secrets.randbelow(65536)
    qname = b"".join(bytes([len(p)]) + p.encode("ascii") for p in domain.strip(".").split(".") if p) + b"\x00"
    packet = struct.pack("!HHHHHH", tid, 0x0100, 1, 0, 0, 0) + qname + struct.pack("!HH", 15, 1)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    try:
        sock.sendto(packet, (server, 53))
        data, _ = sock.recvfrom(4096)
    finally:
        sock.close()
    if len(data) < 12:
        return []
    _, _, qdcount, ancount, _, _ = struct.unpack("!HHHHHH", data[:12])
    pos = 12

    def read_name(idx):
        labels, jumped, orig = [], False, idx
        for _ in range(64):
            if idx >= len(data):
                break
            length = data[idx]
            if length == 0:
                idx += 1
                break
            if (length & 0xC0) == 0xC0 and idx + 1 < len(data):
                ptr = ((length & 0x3F) << 8) | data[idx + 1]
                if not jumped:
                    orig = idx + 2
                    jumped = True
                idx = ptr
                continue
            idx += 1
            labels.append(data[idx:idx + length].decode("ascii", "ignore"))
            idx += length
        return ".".join(labels).rstrip("."), (orig if jumped else idx)

    for _ in range(qdcount):
        _, pos = read_name(pos)
        pos += 4
    records = []
    for _ in range(ancount):
        if pos + 12 > len(data):
            break
        _, pos = read_name(pos)
        rtype, _, _, rdlen = struct.unpack("!HHIH", data[pos:pos + 10])
        pos += 10
        end = pos + rdlen
        if rtype == 15 and rdlen >= 3 and end <= len(data):
            pref = struct.unpack("!H", data[pos:pos + 2])[0]
            mx_host, _ = read_name(pos + 2)
            if mx_host:
                records.append((pref, mx_host.lower()))
        pos = end
    return [h for _, h in sorted(records)]


def resolve_mx(domain):
    """查询目标域名的 MX 主机列表（按优先级排序）。测试中可 patch。"""
    domain = str(domain or "").strip().lower().rstrip(".")
    if not domain or not re.fullmatch(r"[a-z0-9.\-]{1,253}", domain):
        return []
    dig = shutil.which("dig")
    if dig:
        try:
            r = subprocess.run([dig, "+short", "+time=3", "+tries=1", "MX", domain],
                               capture_output=True, text=True, timeout=5, check=False)
            found = []
            for line in (r.stdout or "").splitlines():
                parts = line.strip().split()
                if len(parts) >= 2 and parts[0].isdigit():
                    host = parts[1].rstrip(".").lower()
                    if host:
                        found.append((int(parts[0]), host))
            if found:
                return [h for _, h in sorted(found)]
        except (OSError, subprocess.SubprocessError):
            pass
    for dns_srv in ("223.5.5.5", "8.8.8.8", "1.1.1.1"):
        try:
            hosts = _dns_mx_udp(domain, server=dns_srv)
            if hosts:
                return hosts
        except OSError:
            continue
    return [domain]


def _send_direct(msg, to, sender):
    """免配置 SMTP：优先使用本机 sendmail，否则直连收件方 MX 服务器（25 端口，支持 STARTTLS 机会加密）。"""
    sendmail = shutil.which("sendmail") or ("/usr/sbin/sendmail" if shutil.which("/usr/sbin/sendmail") else None)
    if sendmail:
        try:
            r = subprocess.run([sendmail, "-t", "-i"], input=msg.as_bytes(),
                               capture_output=True, timeout=20, check=False)
            if r.returncode == 0:
                return
        except (OSError, subprocess.SubprocessError):
            pass
    domain = to.rsplit("@", 1)[-1].lower()
    mx_hosts = resolve_mx(domain)
    if not mx_hosts:
        raise RuntimeError(f"未能解析收件域名 {domain} 的 MX 记录")
    sender_addr = re.sub(r"^.*<(.+)>$", r"\1", sender).strip()
    ehlo_host = sender_addr.rsplit("@", 1)[-1] if "@" in sender_addr else "teamagents.top"
    last_err = None
    for mx in mx_hosts[:3]:
        try:
            _check_host(mx, 25)
            with smtplib.SMTP(mx, 25, local_hostname=ehlo_host, timeout=12) as server:
                server.ehlo(ehlo_host)
                if server.has_extn("starttls"):
                    try:
                        server.starttls(context=ssl_context())
                        server.ehlo(ehlo_host)
                    except (smtplib.SMTPException, ssl.SSLError, OSError):
                        pass
                server.send_message(msg, from_addr=sender_addr, to_addrs=[to])
                return
        except RuntimeError:
            raise
        except (smtplib.SMTPException, OSError, ssl.SSLError, ValueError) as e:
            last_err = e
            continue
    if isinstance(last_err, (TimeoutError, socket.timeout, ConnectionRefusedError, OSError)):
        raise RuntimeError(
            f"本机直发（25 端口）连接失败（{type(last_err).__name__}）：当前服务器可能被云厂商封禁了 25 端口出站，"
            "请在网站后台切换为「HTTPS 发信接口（443 端口，免 SMTP）」或配置自定义 SMTP"
        ) from None
    raise RuntimeError(f"本机直发邮件失败（{type(last_err).__name__ if last_err else 'Unknown'}）") from None


def _send_resend(c, to, subject, text, html_body=None):
    """免 SMTP：通过 HTTPS 邮件接口（Resend 兼容，443 端口）发信。"""
    api_url = str(c.get("api_url") or DEFAULT_RESEND_URL).strip() or DEFAULT_RESEND_URL
    _check_url(api_url)
    payload = {"from": _effective_sender(c), "to": [to], "subject": subject, "text": text}
    if html_body:
        payload["html"] = html_body
    req = urllib.request.Request(
        api_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {c.get('api_key') or ''}",
            "Content-Type": "application/json",
            "User-Agent": "TeamAgent-Hub/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20, context=ssl_context()) as resp:
            if resp.status >= 400:
                raise RuntimeError(f"HTTPS 发信接口返回异常状态（{resp.status}）")
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            body = json.loads(e.read().decode("utf-8", "replace"))
            detail = str(body.get("message") or body.get("error") or "")[:120]
        except Exception:
            pass
        raise RuntimeError(f"HTTPS 发信接口拒绝请求（HTTP {e.code}{('：' + detail) if detail else ''}）") from None
    except (urllib.error.URLError, OSError, ssl.SSLError, ValueError) as e:
        raise RuntimeError(f"HTTPS 发信接口连接失败（{type(e).__name__}）") from None


def send_mail(to, subject, text, html_body=None):
    """发送一封邮件：支持 免SMTP本机直发 / 免SMTP HTTPS接口 / 自定义TLS SMTP。失败抛出不含密钥的 RuntimeError。"""
    c = smtp_conf()
    if not available():
        raise RuntimeError(UNAVAILABLE)
    mode = mail_mode(c)
    if mode == "resend":
        return _send_resend(c, to, subject, text, html_body)
    sender = _effective_sender(c)
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = sender, to, subject
    msg.set_content(text)
    if html_body:
        msg.add_alternative(html_body, subtype="html")
    if mode == "direct":
        return _send_direct(msg, to, sender)
    host, port = str(c["host"]), int(c["port"])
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
        raise RuntimeError("发信邮箱登录失败，请网站管理员检查账号与授权码/密码") from None
    except smtplib.SMTPSenderRefused:
        raise RuntimeError("发件人地址被 SMTP 服务器拒绝：使用 QQ/网易等邮箱时，发件人邮箱必须与 SMTP 登录账号一致（如 TeamAgent <你的邮箱>）") from None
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
    except RuntimeError:
        __import__('logging').getLogger(__name__).exception('Verification mail failed')
        return fail('验证码邮件没有发出去，请确认邮箱地址正确后稍后重试', 502)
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
    __import__('funnel').record('email_verified', account=acct)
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
    mode = mail_mode(c)
    return ok(
        smtp={
            "mode": mode or "direct",
            "host": c.get("host", ""),
            "port": c.get("port") or 465,
            "username": c.get("username", ""),
            "sender": c.get("sender", ""),
            "security": c.get("security", "ssl"),
            "password_tail": ("…" + str(c["password"])[-4:]) if c.get("password") else "",
            "api_url": c.get("api_url", DEFAULT_RESEND_URL),
            "api_key_tail": ("…" + str(c["api_key"])[-4:]) if c.get("api_key") else "",
        },
        mode=mode,
        available=available(),
        reason=DIRECT_BLOCKED if mode in ("direct", "") and not direct_ok() else "",
    )


@bp.post("/api/platform/smtp")
def smtp_set():
    import platform_admin
    err = platform_admin._admin()
    if err:
        return err
    d = request.get_json(silent=True) or {}
    if d.get("clear"):
        store.set_cfg("platform_smtp", {})
        store.event(None, "platform", f"网站管理员 {g.account['name']} 清空了发信配置")
        return ok(available=available(), mode=mail_mode())
    cur = dict(smtp_conf())
    req_mode = str(d.get("mode") or "").strip().lower()
    if not req_mode:
        req_mode = "smtp" if (d.get("host") or cur.get("host")) else ("resend" if (d.get("api_key") or cur.get("api_key")) else (mail_mode(cur) or "smtp"))
    if req_mode not in ("direct", "resend", "smtp"):
        return fail("发信方式只能是 direct（免 SMTP 本机直发）、resend（免 SMTP HTTPS 接口）或 smtp")
    sender = str(d.get("sender", cur.get("sender", ""))).strip()
    if sender and not EMAIL_RE.fullmatch(re.sub(r"^.*<(.+)>$", r"\1", sender)):
        return fail("发件人应为邮箱地址，例如 TeamAgent <noreply@teamagents.top>")
    cur["mode"] = req_mode
    cur["sender"] = sender or (DEFAULT_SENDER if req_mode in ("direct", "resend") else "")
    if req_mode == "smtp":
        host = str(d.get("host", cur.get("host", ""))).strip().lower()
        if host and not re.fullmatch(r"[a-z0-9.\-]{1,253}", host):
            return fail("SMTP 主机格式不正确，例如 smtp.exmail.qq.com")
        try:
            port = int(d.get("port", cur.get("port") or 465))
        except (TypeError, ValueError):
            return fail("端口应为数字，常用 465（SSL）或 587（STARTTLS）")
        if not 1 <= port <= 65535:
            return fail("端口应为 1 到 65535 之间的数字")
        security = d.get("security", cur.get("security", "ssl"))
        if security not in ("ssl", "starttls"):
            return fail("加密方式只能是 SSL 或 STARTTLS（必须使用 TLS）")
        cur.update(host=host, port=port, security=security, username=str(d.get("username", cur.get("username", "")))[:200])
        if d.get("password"):
            cur["password"] = str(d["password"])[:200]
    elif req_mode == "resend":
        api_url = str(d.get("api_url", cur.get("api_url") or DEFAULT_RESEND_URL)).strip() or DEFAULT_RESEND_URL
        if not api_url.startswith("https://"):
            return fail("HTTPS 发信接口地址必须以 https:// 开头")
        cur["api_url"] = api_url[:300]
        if d.get("api_key"):
            cur["api_key"] = str(d["api_key"]).strip()[:200]
    store.set_cfg("platform_smtp", cur)   # platform_admin._admin() 已切到平台配置库
    store.event(None, "platform", f"网站管理员 {g.account['name']} 更新了发信设置（{req_mode}）")
    return ok(available=available(), mode=mail_mode())


@bp.post("/api/platform/smtp/test")
def smtp_test():
    """网站管理员一键测试当前发信配置。"""
    import platform_admin
    err = platform_admin._admin()
    if err:
        return err
    d = request.get_json(silent=True) or {}
    to = str(d.get("to") or "").strip().lower()
    if not EMAIL_RE.fullmatch(to):
        return fail("请填写有效的测试收件邮箱")
    if not available():
        return fail(UNAVAILABLE, 409)
    try:
        send_mail(to, "TeamAgent 发信测试", "这是一封来自 TeamAgent 的测试邮件。看到这封邮件说明当前发信通道工作正常。")
    except RuntimeError:
        __import__('logging').getLogger(__name__).exception('Test mail failed')
        return fail('测试邮件没有发出去，请检查发信服务器、端口、账号和授权码后重试；详细原因已写入服务日志', 502)
    return ok(sent=True, mode=mail_mode())
