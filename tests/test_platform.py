"""网站管理后台与多团队模型接入: 新团队接入平台模型服务、平台额度、团队自带模型、网站管理员身份与团队隔离。"""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT / 'shared')]
import app, store, accounts, admin, platform_admin  # noqa: E402


class Platform(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for obj, key, val in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', str(Path(self.tmp.name) / 'hub.sqlite3')),
                              (store, '_ready', False), (store, '_tenant_ready', set())]:
            p = patch.object(obj, key, val); p.start(); self.addCleanup(p.stop)
        p = patch.dict(app.app.config, TESTING=True); p.start(); self.addCleanup(p.stop)
        store.run("INSERT INTO members(name,role,token,relay_key,budget_cny,created_at) VALUES('原管理员','admin','tm_old','rk_old',100,?)", (time.time(),))
        store.set_cfg('relay_url', 'http://relay.example')
        store.set_cfg('relay_secret', 'platform-secret')
        store.set_cfg('prices', {'m': {'input': 2, 'output': 4, 'enabled': True}})
        self.relay_calls = []
        p = patch.object(admin, 'relay_call', side_effect=lambda path, body=None: self.relay_calls.append((path, body)) or {'upstream_url': '', 'has_key': False})
        p.start(); self.addCleanup(p.stop)
        self.alice = app.app.test_client()
        self.alice.post('/api/accounts/register', json=dict(agree=True, username='alice', name='甲', password='test-password-long'))
        r = self.alice.post('/api/accounts/teams', json=dict(name='新团队')).json
        self.tid, self.hdr = r['team_id'], {'Authorization': 'Bearer ' + r['token']}
        with store.team_scope(self.tid):
            self.rk = store.row("SELECT relay_key FROM members WHERE role='admin'")['relay_key']
        self.relay_calls.clear()   # 建团队时同步“模型账户未连接”状态到中转，不计入下面的断言

    def use_platform_trial(self):
        """第 03 步起新团队默认先连接 TokenDance；这里按网站兜底开关让团队暂时使用平台模型。"""
        store.set_cfg('platform_allow_unconnected', True)
        r = self.alice.post('/api/model-account/platform-trial', json={}, headers=self.hdr)
        self.assertEqual(r.status_code, 200, r.json)

    def team_config_calls(self):
        return [c for c in self.relay_calls if c[0] == '/admin/team-config']

    def authorize(self):
        return self.alice.post('/internal/authorize', json={'relay_key': self.rk, 'model': 'm', 'team': self.tid},
                               headers={'X-Relay-Secret': 'platform-secret'})

    def site_admin(self, client):
        Path(self.tmp.name, 'site-admin.code').write_text('claim-123')
        self.assertEqual(client.post('/api/platform/claim', json={'code': 'wrong'}).status_code, 403)
        self.assertEqual(client.post('/api/platform/claim', json={'code': 'claim-123'}).status_code, 200)
        self.assertFalse(Path(self.tmp.name, 'site-admin.code').exists())   # 一次性

    def test_new_team_uses_platform_relay_without_leaking_secrets(self):
        with store.team_scope(self.tid):
            cfg = store.conf()
            self.assertEqual(cfg['relay_url'], 'http://relay.example')   # 一键安装与云端 AI 可以使用平台中转
            self.assertEqual((cfg['relay_secret'], cfg['prices']), ('', {}))   # 中转密钥与平台单价不进入团队配置
            self.assertTrue(cfg['platform_mode'])
            self.assertEqual(store.relay_secret(), 'platform-secret')
        # 未连接模型账户的新团队不能用平台模型；网站开放试用额度后可以使用
        self.assertEqual(self.authorize().status_code, 403)
        self.use_platform_trial()
        # 中转回调按团队密钥路由到新团队; 新团队默认附带赠送体验金(¥50), 可直接开箱使用
        r = self.authorize()
        self.assertEqual(r.status_code, 200, r.json)
        self.assertGreaterEqual(r.json['remaining'], 49.9)
        self.assertEqual(self.alice.post('/internal/authorize', json={'relay_key': self.rk}, headers={'X-Relay-Secret': 'x'}).status_code, 403)

    def test_site_admin_is_an_account_not_a_team_admin(self):
        # 原团队管理员的成员令牌不能进入网站管理后台
        self.assertEqual(self.alice.get('/api/platform/overview', headers={'Authorization': 'Bearer tm_old'}).status_code, 403)
        bob = app.app.test_client()
        bob.post('/api/accounts/register', json=dict(agree=True, username='bob', name='乙', password='test-password-long'))
        self.assertEqual(bob.get('/api/platform/overview').status_code, 403)
        self.assertEqual(app.app.test_client().get('/api/platform/overview').status_code, 401)
        self.site_admin(bob)
        self.assertTrue(bob.get('/api/platform/me').json['site_admin'])
        d = bob.get('/api/platform/overview').json
        self.assertEqual([t['name'] for t in d['teams']], ['新团队'])
        self.assertEqual(d['teams'][0]['mode'], 'platform')
        self.assertIn('甲（alice）', d['teams'][0]['accounts'])
        # 网站管理员可以添加其他管理员, 不能移除最后一位
        self.assertEqual(bob.post('/api/platform/admins', json={'username': 'bob', 'remove': True}).status_code, 409)
        self.assertEqual(bob.post('/api/platform/admins', json={'username': 'alice'}).status_code, 200)
        self.assertTrue(self.alice.get('/api/platform/me').json['site_admin'])

    def test_platform_quota_and_disable_are_set_by_site_admin(self):
        bob = app.app.test_client()
        bob.post('/api/accounts/register', json=dict(agree=True, username='bob', name='乙', password='test-password-long'))
        self.site_admin(bob)
        self.assertEqual(bob.post('/api/platform/policy', json={'trial_cny': 5}).status_code, 200)
        self.use_platform_trial()
        r = self.authorize()
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual(r.json['price_snapshot']['input'], 2)   # 平台模型按平台单价计费
        # 记账后用量计入平台额度
        u = self.alice.post('/internal/usage', json={'relay_key': self.rk, 'team': self.tid, 'member_id': r.json['member_id'], 'model': 'm',
                                                    'usage': {'prompt_tokens': 3000000, 'completion_tokens': 0}, 'request_id': 'r1',
                                                    'price_snapshot': r.json['price_snapshot'], 'started_ts': time.time()},
                            headers={'X-Relay-Secret': 'platform-secret'})
        self.assertEqual(u.status_code, 200, u.json)
        with store.team_scope(self.tid):
            self.assertEqual(platform_admin.team_spent(), 6)
        self.assertEqual(self.authorize().status_code, 402)   # 6 元超过 5 元额度
        self.assertEqual(bob.post(f'/api/platform/teams/{self.tid}', json={'quota': 50}).status_code, 200)
        self.assertEqual(self.authorize().status_code, 200)
        bob.post(f'/api/platform/teams/{self.tid}', json={'disabled': True})
        r = self.authorize()
        self.assertEqual(r.status_code, 403)
        self.assertIn('未开通', r.json['error'])
        t = bob.get('/api/platform/overview').json['teams'][0]
        self.assertEqual((t['quota'], t['spent'], t['disabled']), (50, 6, True))

    def test_team_admin_configures_own_model_without_touching_platform(self):
        # 团队管理员只改其他设置时不触碰中转
        self.alice.post('/api/admin/settings', json={'brief': '说明', 'default_model': 'm'}, headers=self.hdr)
        self.assertEqual(self.relay_calls, [])
        self.alice.post('/api/admin/settings', json={'upstream_url': 'https://api.mine.example', 'upstream_key': 'sk-mine', 'models': ['x']}, headers=self.hdr)
        path, body = self.team_config_calls()[-1]
        self.assertEqual(path, '/admin/team-config')   # 写入本团队的中转配置, 不是平台上游
        self.assertEqual((body['team'], body['upstream_key'], body['upstream_url']), (self.tid, 'sk-mine', 'https://api.mine.example/v1'))
        with store.team_scope(self.tid):
            self.assertFalse(store.conf()['platform_mode'])
        r = self.authorize()   # 自带模型: 不受平台额度约束, 团队预算未设(0)即不限额
        self.assertEqual(r.status_code, 200, r.json)
        # 团队自己的预算照常生效
        self.alice.post('/api/budget/set', json={'total_budget': 1}, headers=self.hdr)
        with store.team_scope(self.tid):
            store.run("INSERT INTO usage(ts,member_id,model,cost,upstream) VALUES(?,1,'x',2,'own')", (time.time(),))
        self.assertIn('团队总预算', self.authorize().json['error'])
        r = self.alice.post('/api/admin/settings', json={'clear_upstream': True}, headers=self.hdr)
        self.assertIn('网站暂未开放平台模型', r.json['relay_error'])   # 改回平台模型只在网站开放试用额度时可用
        store.set_cfg('platform_allow_unconnected', True)
        self.alice.post('/api/admin/settings', json={'clear_upstream': True}, headers=self.hdr)
        self.assertEqual(self.team_config_calls()[-1], ('/admin/team-config', {'team': self.tid, 'clear': True}))
        with store.team_scope(self.tid):
            self.assertTrue(store.conf()['platform_mode'])
            self.assertEqual(platform_admin.team_spent(), 0)   # 自带模型期间的用量不计入平台额度

    def test_claim_reports_unreadable_code_file_instead_of_crashing(self):
        bob = app.app.test_client()
        bob.post('/api/accounts/register', json=dict(agree=True, username='bob', name='乙', password='test-password-long'))
        Path(self.tmp.name, 'site-admin.code').write_text('claim-123')
        real_open = open
        def deny(path, *a, **k):
            if str(path).endswith('site-admin.code'):
                raise PermissionError('denied')
            return real_open(path, *a, **k)
        with patch('builtins.open', deny):
            r = bob.post('/api/platform/claim', json={'code': 'claim-123'})
        self.assertEqual(r.status_code, 503)
        self.assertIn('权限', r.json['error'])

    def test_create_team_with_research_kind_and_goal(self):
        r = self.alice.post('/api/accounts/teams', json=dict(name='交通论文组', kind='research', brief='研究时空图模型')).json
        with store.team_scope(r['team_id']):
            cfg = store.conf()
            self.assertEqual((cfg['project_kind'], cfg['brief']), ('research', '研究时空图模型'))
            p = store.row('SELECT * FROM papers')
            self.assertEqual((p['title'], p['goal']), ('交通论文组', '研究时空图模型'))
            self.assertGreater(store.row('SELECT COUNT(*) n FROM paper_sections')['n'], 3)
        ov = self.alice.get('/api/overview', headers={'Authorization': 'Bearer ' + r['token']}).json
        self.assertEqual(ov['project_state']['kind'], 'research')

    def test_platform_page_is_served(self):
        r = app.app.test_client().get('/platform')
        self.assertEqual(r.status_code, 200)
        self.assertIn('网站管理后台', r.get_data(as_text=True))


if __name__ == '__main__':
    unittest.main()
