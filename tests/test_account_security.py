"""第 14 段：账号安全回归——注册邮箱验证、找回密码、会话失效、提示一致、验证码与锁定、IP 限流。"""
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]
import app
import accounts
import account_security as S
import store

PW = 'secure-pass-123'


class AccountSecurityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.mails = []
        ps = [patch.object(store, 'STORAGE', self.tmp.name),
              patch.object(store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
              patch.object(store, '_ready', False),
              patch.dict(os.environ, {'TEAMAGENT_SIGNUP_CHECKS': '1'}),
              patch('channels.mail.send_mail', side_effect=lambda to, subj, body, *a, **k: self.mails.append((to, body)))]
        for p in ps:
            p.start(); self.addCleanup(p.stop)
        self.c = app.app.test_client()

    def code_for(self, email):
        body = [b for to, b in self.mails if to == email][-1]
        return re.search(r'\d{6}', body).group(0)

    def signup(self, client, username, email):
        with patch.object(S.PROVIDER, 'check', return_value=True):
            self.assertEqual(client.post('/api/accounts/register/code', json=dict(email=email)).status_code, 200)
        r = client.post('/api/accounts/register', json=dict(agree=True, username=username, name='甲', password=PW,
                                                           email=email, email_code=self.code_for(email)))
        self.assertEqual(r.status_code, 200, r.json)
        return r

    def test_register_requires_verified_email(self):
        r = self.c.post('/api/accounts/register', json=dict(agree=True, username='noemail', name='甲', password=PW))
        self.assertEqual(r.status_code, 400)
        r = self.c.post('/api/accounts/register', json=dict(agree=True, username='badcode', name='甲', password=PW,
                                                          email='x@example.com', email_code='000000'))
        self.assertEqual(r.status_code, 400)
        self.signup(self.c, 'alice', 'alice@example.com')
        # 可以用邮箱登录
        other = app.app.test_client()
        self.assertEqual(other.post('/api/accounts/login', json=dict(username='alice@example.com', password=PW)).status_code, 200)

    def test_forgot_password_flow_revokes_sessions_and_hides_existence(self):
        self.signup(self.c, 'bob', 'bob@example.com')
        self.assertEqual(self.c.get('/api/accounts/me').status_code, 200)
        with patch.object(S.PROVIDER, 'check', return_value=True):
            known = self.c.post('/api/accounts/password/forgot', json=dict(email='bob@example.com')).json
            unknown = self.c.post('/api/accounts/password/forgot', json=dict(email='nobody@example.com')).json
        self.assertEqual(known, unknown)   # 存在与否返回一致
        self.assertFalse([1 for to, _ in self.mails if to == 'nobody@example.com'])
        r = self.c.post('/api/accounts/password/reset', json=dict(email='bob@example.com', code=self.code_for('bob@example.com'), password='new-secure-pass-9'))
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual(self.c.get('/api/accounts/me').status_code, 401)   # 旧会话失效
        fresh = app.app.test_client()
        self.assertEqual(fresh.post('/api/accounts/login', json=dict(username='bob', password=PW)).status_code, 401)
        self.assertEqual(fresh.post('/api/accounts/login', json=dict(username='bob', password='new-secure-pass-9')).status_code, 200)

    def test_failures_trigger_captcha_then_lock(self):
        self.signup(self.c, 'carol', 'carol@example.com')
        c = app.app.test_client()
        for i in range(3):
            r = c.post('/api/accounts/login', json=dict(username='carol', password='wrong-pass-xx'))
            self.assertEqual(r.status_code, 401)
        self.assertTrue(r.json.get('need_captcha'))
        r = c.post('/api/accounts/login', json=dict(username='carol', password=PW))
        self.assertEqual(r.json.get('reason_code'), 'captcha_required')
        with patch.object(S.PROVIDER, 'check', return_value=True):
            for i in range(7):
                c.post('/api/accounts/login', json=dict(username='carol', password='wrong-pass-xx'))
            r = c.post('/api/accounts/login', json=dict(username='carol', password=PW))
        self.assertEqual(r.json.get('reason_code'), 'account_locked')
        self.assertTrue(any(to == 'carol@example.com' and '锁定' in b for to, b in self.mails))
        # 通过邮箱找回密码后应立即解除按账号锁定
        with patch.object(S.PROVIDER, 'check', return_value=True):
            self.assertEqual(c.post('/api/accounts/password/forgot', json=dict(email='carol@example.com')).status_code, 200)
        r = c.post('/api/accounts/password/reset',
                   json=dict(email='carol@example.com', code=self.code_for('carol@example.com'), password='unlocked-new-pass-9'))
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual(c.post('/api/accounts/login', json=dict(username='carol', password='unlocked-new-pass-9')).status_code, 200)

    def test_email_code_invalidated_after_max_wrong_tries(self):
        with patch.object(S.PROVIDER, 'check', return_value=True):
            self.assertEqual(self.c.post('/api/accounts/register/code', json=dict(email='brute@example.com')).status_code, 200)
        real_code = self.code_for('brute@example.com')
        wrong_code = '000000' if real_code != '000000' else '111111'
        for _ in range(S.CODE_MAX_TRIES):
            self.assertFalse(S.take_code('brute@example.com', 'register', wrong_code))
        # 达到错误上限后，即使再输入正确验证码也应已被作废
        self.assertFalse(S.take_code('brute@example.com', 'register', real_code))

    def test_svg_captcha_is_single_use(self):
        store.ready() if hasattr(store, 'ready') else None
        cid, svg = S.PROVIDER.issue()
        self.assertTrue(svg.startswith('<svg'))
        self.assertNotIn('<text', svg)
        self.assertIn('<path', svg)
        for ch in S.SvgCaptcha.CHARS:
            self.assertIn(ch, S._GLYPHS)
        with accounts.registry() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM attempts WHERE key LIKE 'captcha:%'").fetchone()[0], 1)
        self.assertFalse(S.PROVIDER.check(cid, 'WRONG'))
        self.assertFalse(S.PROVIDER.check('', ''))

    def test_ip_rate_limit_counts(self):
        source = Path(accounts.__file__).read_text(encoding='utf-8')
        for key in ("limited('login', 40)", "limited('forgot', 12)", "limited('reset', 20)", "limited('register_code', 12)"):
            self.assertIn(key, source)
        with patch.object(S.PROVIDER, 'check', return_value=True):
            codes = [self.c.post('/api/accounts/password/forgot', json=dict(email=f'u{i}@example.com')).status_code for i in range(13)]
        self.assertEqual(codes[:12], [200] * 12)
        self.assertEqual(codes[12], 429)


if __name__ == '__main__':
    unittest.main()
