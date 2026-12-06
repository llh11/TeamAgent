"""2026-10-31 安全审查的回归测试: 额度 NaN 绕过、管理员借所有者令牌、模型服务地址 SSRF、客户端拉取路径越界、参数错误不再 500。"""
from pathlib import Path
import os
import socket
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT), str(ROOT / 'shared'), str(ROOT / 'client')]
import app, store, netguard, budget  # noqa: E402
import teamctl as C  # noqa: E402


class SecurityReview(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for obj, key, val in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', str(Path(self.tmp.name) / 'hub.sqlite3')),
                              (store, '_ready', False), (store, '_tenant_ready', set())]:
            p = patch.object(obj, key, val); p.start(); self.addCleanup(p.stop)
        self.c = app.app.test_client()
        now = time.time()
        self.owner = store.run("INSERT INTO members(name,role,token,relay_key,created_at) VALUES('所有者','admin','own','rk_own',?)", (now,))
        self.admin = store.run("INSERT INTO members(name,role,token,relay_key,created_at) VALUES('管理员','admin','adm','rk_adm',?)", (now,))
        self.member = store.run("INSERT INTO members(name,role,token,relay_key,budget_cny,created_at) VALUES('成员','member','mem','rk_mem',10,?)", (now,))
        store.set_cfg('owner_member', self.owner)
        store.set_cfg('total_budget', 1000)

    def req(self, path, body=None, token='mem'):
        h = {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'}
        r = self.c.post(path, data=body, headers=h) if body is not None else self.c.get(path, headers=h)
        return r.status_code, r.get_json()

    def test_member_budget_rejects_nan_and_infinity(self):
        for raw in ('{"budget": NaN}', '{"budget": Infinity}', '{"budget": "nan"}', '{"budget": "-1"}'):
            code, _ = self.req('/api/me/budget', raw)
            self.assertEqual(code, 400, raw)
        self.assertEqual(store.row('SELECT budget_cny b FROM members WHERE id=?', (self.member,))['b'], 10)
        self.assertEqual(self.req('/api/me/budget', '{"budget": 20}')[0], 200)
        self.assertEqual(self.req('/api/budget/set', '{"members": {"%d": NaN}}' % self.member, 'own')[0], 400)
        self.assertEqual(self.req('/api/admin/settings', '{"total_budget": NaN}', 'own')[0], 400)
        self.assertEqual(store.conf()['total_budget'], 1000)

    def test_admin_cannot_read_owner_token(self):
        _, r = self.req('/api/admin/settings', token='adm')
        tokens = {m['name']: m['token'] for m in r['members']}
        self.assertEqual(tokens, {'所有者': None, '管理员': 'adm', '成员': 'mem'})
        _, r = self.req('/api/admin/settings', token='own')
        self.assertEqual({m['name']: m['token'] for m in r['members']}, {'所有者': 'own', '管理员': 'adm', '成员': 'mem'})

    def test_relay_url_cannot_target_internal_or_own_server(self):
        for url in ('http://127.0.0.1:8080', 'http://localhost:9000', 'http://10.0.0.5', 'http://169.254.169.254/latest',
                    'http://[::1]:80', 'file:///etc/passwd', 'http://user:pw@example.com'):
            code, r = self.req('/api/admin/config', '{"relay_url": "%s"}' % url, 'own')
            self.assertEqual(code, 400, url)
        self.assertEqual(store.conf()['relay_url'], '')
        self.assertEqual(netguard.check('https://www.teamagents.top/relay'), 'https://www.teamagents.top/relay')
        self.assertEqual(self.req('/api/admin/config', '{"relay_url":"http://199.7.140.33:8025"}', 'own')[0], 200)
        self.assertEqual(store.conf()['relay_url'], 'https://www.teamagents.top/relay')
        with patch.object(socket, 'getaddrinfo', return_value=[(2, 1, 6, '', ('93.184.216.34', 80))]):
            self.assertEqual(self.req('/api/admin/config', '{"relay_url": "http://relay.example.com/"}', 'own')[0], 200)
        self.assertEqual(store.conf()['relay_url'], 'http://relay.example.com')
        self.assertEqual(self.req('/api/admin/config', '{"deploy_site": "../other"}', 'own')[0], 400)

    def test_outbound_requests_do_not_follow_redirects(self):
        with patch.object(urllib.request.HTTPRedirectHandler, 'redirect_request', side_effect=AssertionError('followed')):
            handler = netguard._NoRedirect()
            req = urllib.request.Request('http://relay.example.com/v1')
            with self.assertRaises(urllib.error.HTTPError):
                handler.redirect_request(req, None, 302, 'Found', {}, 'http://127.0.0.1/')

    def test_legacy_ip_hosts_redirect_to_official_domains(self):
        for legacy in ('http://199.7.140.112:8024', 'http://199.7.140.33:8024'):
            html_resp = self.c.get('/', base_url=legacy, headers={'Accept': 'text/html'})
            self.assertEqual(html_resp.status_code, 301)
            self.assertIn('teamagents.top', html_resp.headers.get('Location', ''))
            self.assertIn(b'teamagents.top', html_resp.data)
            self.assertIn(b'teamworkagent.top', html_resp.data)
            api_resp = self.c.get('/api/overview', base_url=legacy)
            self.assertEqual(api_resp.status_code, 410)
            self.assertIn('teamagents.top', api_resp.get_json()['error'])

    def test_installers_advertise_current_server_and_support_one_time_code(self):
        store.run("UPDATE members SET relay_key='rk_example' WHERE token='own'")
        store.run("INSERT OR REPLACE INTO config VALUES('relay_url',?)", ('"http://199.7.140.33:8025"',))
        for installer in ('install.ps1', 'install.bat', 'install.sh'):
            code_status, code_res = self.req('/api/me/install-code', '{}', 'own')
            self.assertEqual(code_status, 200)
            ic = code_res['code']
            response = self.c.get(f'/{installer}?code={ic}', base_url='https://www.teamagents.top')
            self.assertEqual(response.status_code, 200)
            self.assertIn(b'https://www.teamagents.top', response.data)
            if installer == 'install.bat':
                self.assertIn(b'/install.ps1?code=ic_', response.data)
                self.assertNotIn(b'?t=own', response.data)
            elif installer == 'install.sh':
                self.assertIn(b'--install-code', response.data)
                self.assertIn(b"CODE='ic_", response.data)
                self.assertNotIn(b"TOKEN='own'", response.data)
                self.assertNotIn(b'rk_example', response.data)
                self.assertNotIn(b'OPENAI_API_KEY', response.data)
            else:
                self.assertIn(b'https://www.teamagents.top/relay', response.data)
            self.assertNotIn(b'199.7.140.33', response.data)
            self.assertNotIn(b'199.7.140.112', response.data)
            # One-time code cannot be reused
            again = self.c.get(f'/{installer}?code={ic}', base_url='https://www.teamagents.top')
            self.assertEqual(again.status_code, 403)

    def test_security_headers_present_on_html(self):
        resp = self.c.get('/app', base_url='https://www.teamagents.top')
        self.assertEqual(resp.headers.get('X-Content-Type-Options'), 'nosniff')
        self.assertEqual(resp.headers.get('X-Frame-Options'), 'SAMEORIGIN')
        self.assertEqual(resp.headers.get('Cross-Origin-Opener-Policy'), 'same-origin')
        self.assertIn('max-age=31536000', resp.headers.get('Strict-Transport-Security', ''))
        self.assertIn("script-src 'self'", resp.headers.get('Content-Security-Policy', ''))

    def test_bad_parameters_return_400(self):
        self.assertEqual(self.req('/api/issues?since=abc')[0], 400)
        self.assertEqual(self.req('/api/repo/changes?since=x')[0], 400)
        self.assertEqual(self.req('/api/repo/push', '{"task_id": "x"}', 'own')[0], 400)
        code, r = self.req('/api/repo/push', '{"files": [{"path": "a.txt", "content_b64": "***"}]}', 'own')
        self.assertEqual((code, r['rejected'][0]['reason']), (200, '内容不是有效的 base64'))

    def test_client_pull_never_writes_outside_workdir(self):
        root = os.path.join(self.tmp.name, 'work'); os.makedirs(root)
        for bad in ('../x', '/etc/x', 'C:/x', 'a/../../x', 'a\\..\\..\\x', 'a/b:stream', '', '.', 'a//b'):
            self.assertIsNone(C.inside_dir(root, bad), bad)
        self.assertEqual(C.inside_dir(root, 'src/app.py'), os.path.join(os.path.realpath(root), 'src', 'app.py'))


if __name__ == '__main__':
    unittest.main()
