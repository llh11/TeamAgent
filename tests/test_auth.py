"""令牌与 relay 加固：不接受 URL 令牌、令牌摘要迁移、管理密钥独立、SSRF IP 固定、错误信息脱敏。"""
import importlib.util
import io
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT / 'shared')]
import app, store, auth  # noqa: E402


def load_relay(storage, admin='admin-secret-test'):
    real_open = open

    def boot_open(path, *a, **k):
        if str(path).endswith('relay.json'):
            return io.StringIO('{"hub_url":"http://hub.test","relay_secret":"secret","admin_secret":"%s"}' % admin)
        return real_open(path, *a, **k)
    spec = importlib.util.spec_from_file_location('relay_auth_under_test', ROOT / 'relay/main.py')
    relay = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, {'RELAY_HUB_URL': 'http://hub.test', 'RELAY_SECRET': 'secret', 'RELAY_ADMIN_SECRET': admin, 'RELAY_STRICT_BOOT': '0',
                                 'CLOUDPIVOT_STORAGE': storage}), patch('builtins.open', side_effect=boot_open):
        spec.loader.exec_module(relay)
    return relay


class HubTokenTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for obj, key, val in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', str(Path(self.tmp.name) / 'hub.sqlite3')),
                              (store, '_ready', False), (store, '_tenant_ready', set())]:
            p = patch.object(obj, key, val); p.start(); self.addCleanup(p.stop)
        p = patch.dict(app.app.config, TESTING=True); p.start(); self.addCleanup(p.stop)
        store.run("INSERT INTO members(name,role,token,relay_key,budget_cny,created_at) VALUES('甲','admin','tm_plain','rk_a',10,?)", (time.time(),))
        self.c = app.app.test_client()

    def test_query_token_rejected(self):
        self.assertEqual(self.c.get('/api/budget?token=tm_plain').status_code, 401)
        self.assertEqual(self.c.get('/api/budget', headers={'Authorization': 'Bearer tm_plain'}).status_code, 200)

    def test_plain_token_migrates_to_digest(self):
        self.assertIsNotNone(auth.find_member_by_token('tm_plain'))
        row = store.row("SELECT token_hash FROM members WHERE name='甲'")
        self.assertEqual(row['token_hash'], auth.token_digest('tm_plain'))
        self.assertIsNone(auth.find_member_by_token('tm_wrong'))

    def test_install_script_rejects_token_param(self):
        self.assertEqual(self.c.get('/install.ps1?t=tm_plain').status_code, 403)

    def test_leave_team_clears_token_hash_mcp_tokens_and_leases(self):
        import accounts
        m = auth.find_member_by_token('tm_plain')
        self.assertIsNotNone(m)
        mid = m['id']
        store.run("INSERT INTO mcp_tokens(member_id,digest,created_at,scopes) VALUES(?,?,?,?)", (mid, 'dig_1', time.time(), ''))
        store.run("INSERT INTO task_leases(task_id,member_id,node,run) VALUES(?,?,?,?)", (1, mid, 'n1', 'r1'))
        accounts.leave_team('legacy', mid, '注销离开')
        row = store.row('SELECT role,token,token_hash,relay_key FROM members WHERE id=?', (mid,))
        self.assertEqual(row['role'], 'removed')
        self.assertIsNone(row['token'])
        self.assertIsNone(row['token_hash'])
        self.assertIsNone(row['relay_key'])
        self.assertIsNone(store.row('SELECT 1 FROM mcp_tokens WHERE member_id=?', (mid,)))
        self.assertIsNone(store.row('SELECT 1 FROM task_leases WHERE member_id=?', (mid,)))


class RelayHardeningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.relay = load_relay(self.tmp.name)
        self.client = TestClient(self.relay.app)
        self.addCleanup(self.client.close)

    def test_hub_secret_cannot_call_admin(self):
        self.assertEqual(self.client.get('/admin/config', headers={'X-Relay-Secret': 'secret'}).status_code, 403)
        self.assertEqual(self.client.get('/admin/config', headers={'X-Relay-Admin-Secret': 'secret'}).status_code, 403)
        self.assertEqual(self.client.get('/admin/config', headers={'X-Relay-Admin-Secret': 'admin-secret-test'}).status_code, 200)

    def test_strict_boot_requires_distinct_admin_secret(self):
        strong = 'x' * 24
        with self.assertRaises(RuntimeError):
            self.relay.validate_production_boot({'hub_url': 'http://hub', 'relay_secret': strong, 'admin_secret': ''})
        with self.assertRaises(RuntimeError):
            self.relay.validate_production_boot({'hub_url': 'http://hub', 'relay_secret': strong, 'admin_secret': strong})
        self.assertTrue(self.relay.validate_production_boot({'hub_url': 'http://hub', 'relay_secret': strong, 'admin_secret': 'y' * 24}))

    def test_pinned_ip_rejects_private_resolution(self):
        fake = [(2, 1, 6, '', ('10.0.0.5', 443))]
        with patch.object(self.relay.socket, 'getaddrinfo', return_value=fake):
            with self.assertRaises(ValueError):
                self.relay.resolve_pinned_ip('rebind.example.com', 443)
        good = [(2, 1, 6, '', ('93.184.216.34', 443))]
        with patch.object(self.relay.socket, 'getaddrinfo', return_value=good):
            self.assertEqual(self.relay.resolve_pinned_ip('example.com', 443), '93.184.216.34')

    def test_hub_failure_message_is_generic(self):
        def boom(req):
            raise httpx.ConnectError('http://10.1.2.3:8024 refused')
        self.relay.http = httpx.AsyncClient(transport=httpx.MockTransport(boom))
        from pathlib import Path as P
        P(self.relay.UPF).write_text('{"upstream_url":"http://up.test/v1","upstream_key":"k","models":["m"],"default_model":"m"}')
        with patch.object(self.relay, 'check_upstream_url', lambda u: u):
            r = self.client.post('/v1/chat/completions', headers={'Authorization': 'Bearer rk_x'}, json={'model': 'm', 'messages': []})
        self.assertEqual(r.status_code, 502)
        self.assertNotIn('10.1.2.3', r.text)


class SecurityHardeningUnitTests(unittest.TestCase):
    def test_legacy_ip_redirect_escapes_html_and_braces(self):
        c = app.app.test_client()
        r = c.get(
            '/app?x="><script>alert(1)</script>&y={bad}',
            headers={'Host': '199.7.140.112', 'Accept': 'text/html'},
        )
        self.assertEqual(r.status_code, 301)
        body = r.get_data(as_text=True)
        self.assertNotIn('<script>alert(1)</script>', body)
        self.assertIn('&lt;script&gt;', body)

    def test_download_key_never_falls_back_to_storage_or_constant(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            with patch.object(store, 'STORAGE', tmp), patch.object(store, 'relay_secret', return_value=''), \
                 patch.dict(os.environ, {}, clear=False):
                os.environ.pop('TEAMAGENT_DOWNLOAD_SECRET', None)
                k1 = auth._download_key()
                k2 = auth._download_key()
                self.assertEqual(k1, k2)
                self.assertGreaterEqual(len(k1), 32)
                self.assertNotEqual(k1, tmp.encode('utf-8'))
                self.assertNotEqual(k1, b'teamagent-download')



if __name__ == '__main__':
    unittest.main()
