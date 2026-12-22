"""阶段 4：设置分卡只写本卡字段，个人额度不影响团队配置，个人接入令牌的撤销与过期，Studio 复现包下载路径。"""
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT / 'shared'), str(ROOT)]
import admin
import app
import store


class SettingsScopeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, value in [('STORAGE', tmp.name), ('DB_PATH', str(Path(tmp.name) / 'hub.sqlite3')),
                            ('_ready', False), ('_tenant_ready', set())]:
            p = patch.object(store, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.c = app.app.test_client()
        self.owner = store.run("INSERT INTO members(name,role,token,budget_cny) VALUES('负责人','admin','owner',50)")
        self.worker = store.run("INSERT INTO members(name,role,token,budget_cny) VALUES('队员','member','worker',20)")
        self.admin = {'Authorization': 'Bearer owner'}
        self.member = {'Authorization': 'Bearer worker'}
        self.relay = []
        p = patch.object(admin, 'relay_call', side_effect=lambda path, body=None: self.relay.append((path, body)) or {})
        p.start()
        self.addCleanup(p.stop)
        r = self.c.post('/api/admin/settings', headers=self.admin, json={
            'total_budget': 300, 'gift_cny': 10, 'default_model': 'model-a', 'planner_model': 'model-b',
            'prices': {}, 'track': '旧赛道', 'duration_min': 120, 'deploy_site': 'demo'}).get_json()
        self.assertTrue(r['ok'], r)
        self.before = {k: store.conf()[k] for k in ('total_budget', 'gift_cny', 'default_model', 'planner_model', 'prices', 'downgrade')}
        self.relay.clear()

    def test_project_parameters_do_not_touch_models_budget_or_prices(self):
        r = self.c.post('/api/admin/settings', headers=self.admin,
                        json={'track': '新赛道', 'duration_min': 240, 'deploy_site': 'site2'}).get_json()
        self.assertTrue(r['ok'], r)
        cfg = store.conf()
        self.assertEqual((cfg['track'], cfg['duration_min'], cfg['deploy_site']), ('新赛道', 240, 'site2'))
        self.assertEqual({k: cfg[k] for k in self.before}, self.before)
        self.assertEqual(self.relay, [], '项目参数不应写入模型服务配置')

    def test_budget_card_does_not_touch_models_or_project(self):
        r = self.c.post('/api/admin/settings', headers=self.admin, json={
            'total_budget': 500, 'gift_cny': 0, 'prices': {}, 'downgrade': {'below_cny': 5, 'model': 'model-a'}}).get_json()
        self.assertTrue(r['ok'], r)
        cfg = store.conf()
        self.assertEqual((cfg['default_model'], cfg['planner_model'], cfg['track']), ('model-a', 'model-b', '旧赛道'))
        self.assertEqual(cfg['total_budget'], 500)
        self.assertEqual(self.relay, [])

    def test_personal_quota_does_not_change_team_settings(self):
        r = self.c.post('/api/me/budget', headers=self.member, json={'budget': 30}).get_json()
        self.assertTrue(r['ok'], r)
        self.assertEqual(store.row('SELECT budget_cny FROM members WHERE id=?', (self.worker,))['budget_cny'], 30)
        cfg = store.conf()
        self.assertEqual({k: cfg[k] for k in self.before}, self.before)
        self.assertEqual(self.c.post('/api/admin/settings', headers=self.member, json={'track': 'x'}).status_code, 403)

    def _mcp(self, token):
        return self.c.post('/mcp', headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/json'},
                           json={'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list', 'params': {}})

    def test_mcp_token_never_expires_unless_asked(self):
        for path, body in (('/api/me/mcp-token/refresh', {'scopes': 'submit'}), ('/api/me/mcp-token', {'action': 'generate', 'scopes': 'read'})):
            self.assertIsNone(self.c.post(path, headers=self.member, json=body).get_json()['expires_at'], path)
            status = self.c.get('/api/me/mcp-token', headers=self.member).get_json()
            self.assertTrue(status['active'])
            self.assertIsNone(status['expires_at'])

    def test_access_token_scope_expiry_and_revoke(self):
        gen = self.c.post('/api/me/mcp-token/refresh', headers=self.member, json={'scopes': 'read', 'ttl_sec': 60}).get_json()
        self.assertTrue(gen['ok'], gen)
        tools = [t['name'] for t in self._mcp(gen['token']).get_json()['result']['tools']]
        self.assertEqual(sorted(tools), sorted(['list_teams', 'list_projects', 'whoami', 'list_claimable_tasks']))
        status = self.c.get('/api/me/mcp-token', headers=self.member).get_json()
        self.assertTrue(status['active'])
        self.assertNotIn('token', status, '状态接口不得回显令牌')
        later = time.time() + 120
        with patch.object(time, 'time', return_value=later):
            self.assertFalse(self.c.get('/api/me/mcp-token', headers=self.member).get_json()['active'])
            self.assertEqual(self._mcp(gen['token']).status_code, 401)
        gen2 = self.c.post('/api/me/mcp-token/refresh', headers=self.member, json={'scopes': 'submit', 'ttl_sec': 600}).get_json()
        self.assertEqual(self._mcp(gen['token']).status_code, 401, '重新生成后旧令牌立即失效')
        self.assertEqual(self._mcp(gen2['token']).status_code, 200)
        rev = self.c.post('/api/me/mcp-token', headers=self.member, json={'action': 'revoke'}).get_json()
        self.assertFalse(rev['active'])
        self.assertEqual(self._mcp(gen2['token']).status_code, 401)

    def test_client_configs_are_machine_readable_with_placeholder_only(self):
        cfg = self.c.get('/api/me/mcp-config', headers=self.member).get_json()
        for key, c in cfg['clients'].items():
            if 'json' in c:
                text = json.dumps(c['json'])
                parsed = json.loads(text.replace('<YOUR_TEAMAGENT_MCP_TOKEN>', 'mcp_x'))
                self.assertIn('teamagent', parsed['mcpServers'])
                self.assertNotRegex(text, r'mcp_[a-f0-9]{32}_[a-f0-9]{64}')
            else:
                self.assertIn('bearer_token_env_var', c['toml'])


class StudioReproDownloadTests(unittest.TestCase):
    def test_repro_download_uses_paper_bundle_path(self):
        sys.path.insert(0, str(ROOT / 'client'))
        import agent_studio
        calls = []
        fake = type('S', (), {'hub_raw': lambda self, path, *a, **k: calls.append(path) or (b'PK', 'application/zip')})()
        with tempfile.TemporaryDirectory() as home, patch.object(Path, 'home', return_value=Path(home)), \
                patch('subprocess.Popen'):
            r = agent_studio.Studio.hub_download(fake, None, 'paper-7-repro.zip', 7)
            self.assertTrue(Path(r['path']).read_bytes() == b'PK')
            agent_studio.Studio.hub_download(fake, 3, 'a.txt')
        self.assertEqual(calls, ['/api/papers/7/repro-bundle?download=1', '/api/assets/3/file'])


if __name__ == '__main__':
    unittest.main()
