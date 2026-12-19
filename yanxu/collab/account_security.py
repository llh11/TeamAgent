"""第 14 段：账号安全——图形验证码、按账号锁定、注册邮箱验证、找回密码。

验证码做成可替换接口（CaptchaProvider），默认自建 SVG，不依赖外部服务。
失败计数复用 accounts.attempts 表；IP 限流（accounts.limited）保持不变。
"""
import hashlib
import hmac
import logging
import os
import random
import re
import secrets
import time

log = logging.getLogger(__name__)

LOCK_WINDOW = 900          # 15 分钟
LOCK_FAILS = 10            # 15 分钟内失败 10 次锁定
CAPTCHA_AFTER = 3          # 连续失败 3 次后要求图形验证码
CAPTCHA_TTL = 300
CODE_MAX_TRIES = 5         # 同一邮箱验证码连续输错 5 次即作废
RESET_SENT = '如果这个邮箱绑定了账号，验证码已经发出，请查收邮件'   # 不泄露账号是否存在
EMAIL_RE = re.compile(r'[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}')

# 10x14 网格上的矢量笔画（不含 <text> 节点，防止正则直接提取验证码明文）
_GLYPHS = {
    '2': 'M1,3 C2,0 9,0 9,4 C9,7 1,10 1,14 L10,14',
    '3': 'M1,2 C3,0 9,0 9,4 C9,6 6,7 4,7 C7,7 10,9 9,12 C8,14 2,14 1,12',
    '4': 'M8,14 L8,1 L1,10 L10,10',
    '5': 'M9,1 L2,1 L1,6 C4,5 9,6 9,10 C9,13 4,14 1,12',
    '6': 'M9,2 C5,0 1,3 1,9 C1,13 4,14 7,14 C10,13 10,8 6,7 C3,7 1,9 1,10',
    '7': 'M1,1 L10,1 L4,14',
    '8': 'M5,7 C1,6 1,1 5,1 C9,1 9,6 5,7 C1,8 1,14 5,14 C9,14 9,8 5,7',
    '9': 'M9,5 C9,1 2,1 1,5 C1,8 5,9 9,7 L9,9 C9,13 5,14 2,13',
    'A': 'M1,14 L5,1 L9,14 M2.5,10 L7.5,10',
    'B': 'M1,1 L1,14 M1,1 L6,1 C9,1 9,7 6,7 L1,7 M6,7 C10,7 10,14 6,14 L1,14',
    'C': 'M9,3 C6,0 1,1 1,7 C1,13 6,15 9,12',
    'D': 'M1,1 L1,14 M1,1 L5,1 C10,1 10,14 5,14 L1,14',
    'E': 'M9,1 L1,1 L1,14 L9,14 M1,7 L7,7',
    'F': 'M9,1 L1,1 L1,14 M1,7 L7,7',
    'G': 'M9,3 C6,0 1,1 1,7 C1,13 6,15 9,12 L9,8 L5,8',
    'H': 'M1,1 L1,14 M9,1 L9,14 M1,7 L9,7',
    'J': 'M8,1 L8,10 C8,14 2,14 1,11',
    'K': 'M1,1 L1,14 M9,1 L1,8 L9,14',
    'M': 'M1,14 L1,1 L5,9 L9,1 L9,14',
    'N': 'M1,14 L1,1 L9,14 L9,1',
    'P': 'M1,14 L1,1 L6,1 C10,1 10,8 6,8 L1,8',
    'Q': 'M5,1 C1,1 1,14 5,14 C9,14 9,1 5,1 M6,10 L10,14',
    'R': 'M1,14 L1,1 L6,1 C10,1 10,7 6,7 L1,7 M5,7 L9,14',
    'S': 'M9,3 C7,0 1,0 1,4 C1,7 9,7 9,11 C9,14 3,15 1,12',
    'T': 'M0,1 L10,1 M5,1 L5,14',
    'U': 'M1,1 L1,10 C1,14 9,14 9,10 L9,1',
    'V': 'M1,1 L5,14 L9,1',
    'W': 'M0,1 L2.5,14 L5,6 L7.5,14 L10,1',
    'X': 'M1,1 L9,14 M9,1 L1,14',
    'Y': 'M1,1 L5,7 L9,1 M5,7 L5,14',
    'Z': 'M1,1 L9,1 L1,14 L9,14',
}


def _h(*parts):
    return hashlib.sha256('\x00'.join(str(p) for p in parts).encode()).hexdigest()


# ---------------- 图形验证码（可替换） ----------------
class CaptchaProvider:
    """替换方法：实现 issue() -> (id, svg) 与 check(id, answer) -> bool，再赋给 PROVIDER。"""
    def issue(self):
        raise NotImplementedError

    def check(self, cid, answer):
        raise NotImplementedError


class SvgCaptcha(CaptchaProvider):
    CHARS = '23456789ABCDEFGHJKMNPQRSTUVWXYZ'

    def issue(self):
        import accounts
        text = ''.join(secrets.choice(self.CHARS) for _ in range(5))
        cid = secrets.token_urlsafe(16)
        now = time.time()
        with accounts.registry(True) as c:
            c.execute('DELETE FROM attempts WHERE expires<?', (now,))
            c.execute('INSERT INTO attempts VALUES(?,?,?)', ('captcha_cid:' + _h(cid), 1, now + CAPTCHA_TTL))
            c.execute('INSERT INTO attempts VALUES(?,?,?)', ('captcha:' + _h(cid, text), 0, now + CAPTCHA_TTL))
        rnd = random.Random(secrets.randbits(32))
        curves = ''.join(
            f'<path d="M{rnd.randint(0,140)},{rnd.randint(0,44)} '
            f'Q{rnd.randint(0,140)},{rnd.randint(0,44)} {rnd.randint(0,140)},{rnd.randint(0,44)}" '
            f'fill="none" stroke="#9aa" stroke-width="1" opacity="0.7"/>'
            for _ in range(6)
        )
        dots = ''.join(
            f'<circle cx="{rnd.randint(2,138)}" cy="{rnd.randint(2,42)}" r="{rnd.uniform(0.6,1.4):.1f}" fill="#89a" opacity="0.6"/>'
            for _ in range(18)
        )
        glyphs = []
        for i, ch in enumerate(text):
            d = _GLYPHS[ch]
            x = 12 + i * 24 + rnd.randint(-2, 2)
            y = 12 + rnd.randint(-3, 3)
            ang = rnd.randint(-20, 20)
            sx = rnd.uniform(1.35, 1.65)
            sy = rnd.uniform(1.35, 1.65)
            glyphs.append(
                f'<g transform="translate({x},{y}) rotate({ang} 8 11) scale({sx:.2f},{sy:.2f})">'
                f'<path d="{d}" fill="none" stroke="#234" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
                f'</g>'
            )
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="140" height="44" viewBox="0 0 140 44">'
            '<rect width="140" height="44" fill="#f3f6f8"/>'
            f'{curves}{dots}{"".join(glyphs)}</svg>'
        )
        return cid, svg

    def check(self, cid, answer):
        import accounts
        if not cid or not answer:
            return False
        now = time.time()
        cid_key = 'captcha_cid:' + _h(cid)
        key = 'captcha:' + _h(cid, str(answer).strip().upper())
        with accounts.registry(True) as c:
            alive = c.execute('SELECT 1 FROM attempts WHERE key=? AND expires>?', (cid_key, now)).fetchone()
            c.execute('DELETE FROM attempts WHERE key=?', (cid_key,))   # 无论对错，单次验证后即作废
            if not alive:
                c.execute('DELETE FROM attempts WHERE key=?', (key,))
                return False
            hit = c.execute('SELECT 1 FROM attempts WHERE key=? AND expires>?', (key, now)).fetchone()
            c.execute('DELETE FROM attempts WHERE key=?', (key,))
        return bool(hit)


PROVIDER: CaptchaProvider = SvgCaptcha()


# ---------------- 按账号失败计数与锁定 ----------------
def _count(c, key):
    r = c.execute('SELECT count FROM attempts WHERE key=? AND expires>?', (key, time.time())).fetchone()
    return r[0] if r else 0


def login_state(account_key):
    """返回 (locked, need_captcha)。account_key 为规范化后的账号名或邮箱。"""
    import accounts
    k = _h(account_key)
    with accounts.registry() as c:
        locked = _count(c, 'lock:' + k) > 0
        fails = _count(c, 'fail:' + k)
    return locked, fails >= CAPTCHA_AFTER


def record_failure(account_key, account_id=None):
    import accounts
    k, now = _h(account_key), time.time()
    with accounts.registry(True) as c:
        c.execute('DELETE FROM attempts WHERE key IN (?,?) AND expires<=?', ('fail:' + k, 'lock:' + k, now))
        c.execute('INSERT INTO attempts VALUES(?,1,?) ON CONFLICT(key) DO UPDATE SET count=count+1, expires=?',
                  ('fail:' + k, now + LOCK_WINDOW, now + LOCK_WINDOW))
        fails = _count(c, 'fail:' + k)
        just_locked = fails >= LOCK_FAILS and not _count(c, 'lock:' + k)
        if just_locked:
            c.execute('INSERT INTO attempts VALUES(?,1,?) ON CONFLICT(key) DO UPDATE SET count=1,expires=?', ('lock:' + k, now + LOCK_WINDOW, now + LOCK_WINDOW))
            email = account_id and c.execute('SELECT email FROM account_emails WHERE account=? AND verified IS NOT NULL', (account_id,)).fetchone()
    if just_locked and email:
        _notify(email[0], 'TeamAgent 登录提醒', '你的账号在 15 分钟内连续登录失败 10 次，已暂时锁定 15 分钟。\n如果不是你本人操作，建议登录后修改密码。')


def clear_failures(account_key):
    import accounts
    k = _h(account_key)
    with accounts.registry(True) as c:
        c.execute('DELETE FROM attempts WHERE key IN (?,?)', ('fail:' + k, 'lock:' + k))


# ---------------- 邮件验证码 ----------------
def signup_checks():
    """测试环境可用 TEAMAGENT_SIGNUP_CHECKS=0 关闭注册邮箱与图形验证码（老测试不带这些字段）。"""
    return os.environ.get('YANXU_SIGNUP_CHECKS', os.environ.get('TEAMAGENT_SIGNUP_CHECKS', '1')) != '0'


def email_verify_policy():
    """读取平台策略中的注册邮箱验证开关（不受测试环境变量 TEAMAGENT_SIGNUP_CHECKS 影响）。"""
    try:
        import platform_admin
        return bool(platform_admin.policy().get('email_verify_required', True))
    except Exception:
        log.exception('read email_verify_required failed')
        return True


def email_verify_required():
    """研序首版只启用图形验证码：邮箱验证需显式设置 YANXU_EMAIL_VERIFY=1 并配置 SMTP。"""
    if os.environ.get('YANXU_EMAIL_VERIFY', '0') != '1':
        return False
    if not signup_checks():
        return False
    return email_verify_policy()


def _notify(email, subject, body):
    try:
        from channels.mail import send_mail
        send_mail(email, subject, body)
    except Exception:
        log.exception('security mail failed')


def send_code(email, purpose, account=0):
    """发 6 位验证码；返回 None 或报错文案。purpose: register / reset。"""
    import accounts
    from channels.mail import CODE_TTL, CODES_PER_HOUR, _hash, send_mail
    now = time.time()
    code = f'{secrets.randbelow(10**6):06d}'
    with accounts.registry(True) as c:
        n = c.execute('SELECT COUNT(*) FROM email_codes WHERE email=? AND ts>?', (email, now - 3600)).fetchone()[0]
        if n >= CODES_PER_HOUR:
            return '这个邮箱 1 小时内发送验证码太多次了，请稍后再试'
        cur = c.execute('INSERT INTO email_codes(email,account,code_hash,expires,ts) VALUES(?,?,?,?,?)',
                        (email, account, _hash(purpose + ':' + code, email), now + CODE_TTL, now))
        row_id = cur.lastrowid
        c.execute('DELETE FROM attempts WHERE key=?', ('code_fail:' + _h(email, purpose, account),))
    try:
        send_mail(email, 'TeamAgent 验证码', f'你的验证码是 {code}，10 分钟内有效。\n\n如果不是你本人操作，请忽略这封邮件。')
    except Exception:
        log.exception('code mail failed')
        try:
            with accounts.registry(True) as c:
                c.execute('DELETE FROM email_codes WHERE id=?', (row_id,))
        except Exception:
            pass
        return '验证码邮件没有发出去，请确认邮箱地址正确后稍后重试'
    return None


def take_code(email, purpose, code, account=0):
    import accounts
    from channels.mail import CODE_TTL, _hash
    now = time.time()
    fail_key = 'code_fail:' + _h(email, purpose, account)
    valid_fmt = bool(re.fullmatch(r'\d{6}', str(code or '')))
    with accounts.registry(True) as c:
        hit = (c.execute('SELECT id FROM email_codes WHERE email=? AND account=? AND code_hash=? AND expires>?',
                         (email, account, _hash(purpose + ':' + str(code), email), now)).fetchone()
               if valid_fmt else None)
        if hit:
            c.execute('DELETE FROM email_codes WHERE email=? AND account=?', (email, account))
            c.execute('DELETE FROM attempts WHERE key=?', (fail_key,))
            return True
        has_active = c.execute('SELECT 1 FROM email_codes WHERE email=? AND account=? AND expires>?',
                               (email, account, now)).fetchone()
        if has_active:
            c.execute('DELETE FROM attempts WHERE key=? AND expires<=?', (fail_key, now))
            c.execute('INSERT INTO attempts VALUES(?,1,?) ON CONFLICT(key) DO UPDATE SET count=count+1, expires=?',
                      (fail_key, now + CODE_TTL, now + CODE_TTL))
            if _count(c, fail_key) >= CODE_MAX_TRIES:
                c.execute('DELETE FROM email_codes WHERE email=? AND account=?', (email, account))
                c.execute('DELETE FROM attempts WHERE key=?', (fail_key,))
    return False


def account_by_email(c, email):
    r = c.execute('SELECT account FROM account_emails WHERE email=? AND verified IS NOT NULL', (email,)).fetchone()
    return r[0] if r else None


def revoke_sessions(c, account_id):
    c.execute('DELETE FROM sessions WHERE account=?', (account_id,))
