"""第 04 步：隐私政策与用户协议、注册同意、版本更新后重新确认、各入口。"""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT / 'shared'), str(ROOT / 'client')]
import accounts  # noqa: E402
import app  # noqa: E402
import legal  # noqa: E402
import store  # noqa: E402


class LegalConsentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for name, value in [('STORAGE', self.tmp.name), ('DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                            ('_ready', False), ('_tenant_ready', set())]:
            p = patch.object(store, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.c = app.app.test_client()

    def register(self, client=None, **extra):
        body = {'username': 'reader1', 'name': '读者', 'password': 'test-password-long', **extra}
        return (client or self.c).post('/api/accounts/register', json=body)

    def consents(self, username='reader1'):
        with accounts.registry() as c:
            aid = c.execute('SELECT id FROM accounts WHERE username=?', (username,)).fetchone()['id']
            return [dict(r) for r in c.execute('SELECT version,ts,source FROM legal_consents WHERE account=? ORDER BY id', (aid,))]

    def bump(self, version):
        with store.team_scope('legacy'):
            store.set_cfg('legal_version', version)

    def test_register_requires_agreement_on_server(self):
        for extra in ({}, {'agree': False}, {'agree': 'yes'}):
            r = self.register(**extra)
            self.assertEqual(r.status_code, 400, extra)
            self.assertEqual(r.get_json()['error'], legal.AGREE_REQUIRED)
        with accounts.registry() as c:
            self.assertIsNone(c.execute("SELECT id FROM accounts WHERE username='reader1'").fetchone(), '不同意时不创建账号')

    def test_consent_records_version_and_time(self):
        r = self.register(agree=True)
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertFalse(r.get_json()['legal']['needs_consent'])
        [row] = self.consents()
        self.assertEqual((row['version'], row['source']), (legal.DEFAULT_VERSION, 'register'))
        self.assertGreater(row['ts'], 0)

    def test_version_bump_asks_old_users_to_reconfirm_without_blocking_session(self):
        self.register(agree=True)
        self.bump('2027-01-01')
        me = self.c.get('/api/accounts/me').get_json()
        self.assertEqual(me['ok'], True, '已打开的会话不被阻塞')
        self.assertEqual((me['legal']['needs_consent'], me['legal']['version']), (True, '2027-01-01'))
        self.assertEqual(self.c.get('/api/accounts/teams').status_code, 200)
        other = app.app.test_client()
        login = other.post('/api/accounts/login', json={'username': 'reader1', 'password': 'test-password-long'}).get_json()
        self.assertTrue(login['legal']['needs_consent'], '登录时看到重新确认的提示')
        stale = other.post('/api/accounts/consent', json={'agree': True, 'version': legal.DEFAULT_VERSION})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(other.post('/api/accounts/consent', json={'version': '2027-01-01'}).status_code, 400)
        done = other.post('/api/accounts/consent', json={'agree': True, 'version': '2027-01-01'}).get_json()
        self.assertFalse(done['legal']['needs_consent'])
        self.assertEqual([(r['version'], r['source']) for r in self.consents()],
                         [(legal.DEFAULT_VERSION, 'register'), ('2027-01-01', 'reconfirm')])
        self.assertEqual(app.app.test_client().post('/api/accounts/consent', json={'agree': True, 'version': '2027-01-01'}).status_code, 401)

    def test_pages_render_current_version_and_placeholders(self):
        self.bump('2027-02-02')
        for path, title in (('/privacy', '隐私政策'), ('/terms', '用户协议')):
            r = self.c.get(path)
            html = r.get_data(as_text=True)
            self.assertEqual(r.status_code, 200)
            self.assertIn(title, html)
            self.assertIn('版本 2027-02-02', html)
            # 公开发布前已填入运营主体与联系邮箱，不能再残留占位符
            self.assertIn('运营主体：TeamAgent 项目协作中台运营团队', html)
            self.assertIn('support@teamagents.top', html)
            self.assertNotIn('【', html)
            self.assertNotIn('{{', html)
        privacy = self.c.get('/privacy').get_data(as_text=True)
        for item in ('账号信息', '团队与项目内容', '模型调用记录', 'IP 归属地', '.teamhub', 'hub_account', 'TokenDance',
                     '飞书', '钉钉', '企业微信', '邮件服务', '保存期限', '注销账号', '未满 18 周岁', '联系我们'):
            self.assertIn(item, privacy)
        self.assertEqual(self.c.get('/api/legal').get_json()['version'], '2027-02-02')

    def test_closing_account_removes_consent_records(self):
        self.register(agree=True)
        r = self.c.post('/api/accounts/delete', json={'confirm': 'reader1', 'password': 'test-password-long'})
        self.assertEqual(r.status_code, 200, r.get_json())
        with accounts.registry() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) n FROM legal_consents').fetchone()['n'], 0)


class LegalEntryTests(unittest.TestCase):
    """四个入口：首页页脚、注册页、登录页、Studio 登录界面。"""

    def read(self, rel):
        return (ROOT / rel).read_text(encoding='utf-8')

    def test_home_footers_link_both_pages(self):
        html = self.read('hub/web/landing.html')
        footer = html[html.rindex('<footer'):]
        self.assertIn('href="/privacy"', footer, 'landing.html')
        self.assertIn('href="/terms"', footer, 'landing.html')

    def test_web_login_and_register_have_links_and_checkbox(self):
        html = self.read('hub/web/index.html')
        login = html[html.index('<section id="login"'):html.index('</section>', html.index('<section id="login"'))]
        self.assertIn('id="accountAgree"', login)
        self.assertIn('我已阅读并同意《<a href="/terms"', login)
        self.assertIn('class="legal-links sub"><a href="/terms"', login)
        js = self.read('hub/web/accounts.js')
        self.assertIn("$('registerAgree').hidden = mode !== 'signup'", js)
        self.assertIn('checkLegal(r.legal)', js)

    def test_studio_login_has_links_checkbox_and_server_check(self):
        ui = self.read('client/studio/team.js')
        self.assertIn('name="agree"', ui)
        self.assertIn('data-legal="privacy"', ui)
        self.assertIn('data-legal="terms"', ui)
        import agent_studio
        studio = object.__new__(agent_studio.Studio)
        import threading
        studio.lock = threading.RLock()
        studio.cfg = lambda: {}
        studio.team_running = lambda: False
        with self.assertRaisesRegex(ValueError, '勾选同意'):
            studio.account_workspace('register', {'hub': 'https://www.teamagents.top', 'username': 'abc', 'password': 'x' * 12, 'name': 'n'})


if __name__ == '__main__':
    unittest.main()
