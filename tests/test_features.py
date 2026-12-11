"""第 05 步：功能开关与低频模块默认关闭。

新团队低频模块默认关闭、核心模块始终开启；关闭的模块路由返回 404「该功能未在本团队启用」；
团队所有者可开关、成员 403；网站管理员全站覆盖优先于团队设置；老团队迁移按已有数据保持开启且可重复执行。
"""
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]
import admin  # noqa: E402
import app  # noqa: E402
import features  # noqa: E402
import store  # noqa: E402

# 第 05 段：新增 org_view 前缀补全与 proactive（主动提醒）开关，均默认关闭
LOW = ['forge', 'network', 'a2a', 'pilot', 'runners', 'org_view', 'proactive']


class FeatureSwitchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for target, name, value in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                                    (store, '_ready', False), (store, '_tenant_ready', set()),
                                    (admin, 'relay_call', lambda *a, **k: {})]:
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.hub = app.app.test_client()
        self.owner = self.account('owner5', '所有者')
        r = self.owner.post('/api/accounts/teams', json={'name': '功能团队', 'kind': 'dev'}).get_json()
        self.assertTrue(r['ok'], r)
        self.team, self.hdr = r['team_id'], {'Authorization': 'Bearer ' + r['token']}
        invite = self.hub.post('/api/team/invitations', headers=self.hdr, json={'label': '队员'}).get_json()
        member = self.account('member5', '队员')
        joined = member.post('/api/accounts/join', json={'code': invite['code']}).get_json()
        self.mhdr = {'Authorization': 'Bearer ' + joined['token']}

    def account(self, username, name):
        c = app.app.test_client()
        r = c.post('/api/accounts/register', json={'username': username, 'name': name, 'password': 'test-password-long', 'agree': True})
        self.assertEqual(r.status_code, 200, r.get_json())
        return c

    def assert_disabled(self, r, key):
        self.assertEqual(r.status_code, 404, (key, r.get_json()))
        body = r.get_json()
        self.assertEqual((body['error'], body['reason_code'], body['feature']), (features.DISABLED, 'feature_disabled', key))

    def set_features(self, hdr, **values):
        return self.hub.post('/api/features', headers=hdr, json={'features': values})

    def test_new_team_defaults_off_and_routes_refuse(self):
        view = self.hub.get('/api/features', headers=self.hdr).get_json()
        self.assertEqual({f['key']: f['enabled'] for f in view['features']}, dict.fromkeys(LOW, False))
        self.assertTrue(view['can_edit'])
        self.assertIn('任务与审核验收', view['core'])
        overview = self.hub.get('/api/overview', headers=self.hdr).get_json()
        self.assertTrue(set(LOW) <= set(overview['features']), '概览把开关带给网页和电脑端')
        self.assertFalse(any(overview['features'].values()), '新团队低频模块全部关闭')
        for path, key in [('/api/pilot/config', 'pilot'), ('/api/runners', 'runners'), ('/api/runners/jobs', 'runners'),
                          ('/api/engine/eval', 'forge'), ('/api/engine/releases', 'forge'), ('/api/engine/skills', 'forge'),
                          ('/api/engine/network', 'network')]:
            self.assert_disabled(self.hub.get(path, headers=self.hdr), key)
        self.assert_disabled(self.hub.post('/a2a', headers=self.hdr, json={'jsonrpc': '2.0', 'id': 1, 'method': 'tasks/get'}), 'a2a')
        # 核心模块不受影响
        for path in ('/api/engine', '/api/projects', '/api/budget'):
            self.assertEqual(self.hub.get(path, headers=self.hdr).status_code, 200, path)

    def test_owner_toggles_member_gets_403_and_data_is_kept(self):
        r = self.set_features(self.mhdr, pilot=True)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.hub.get('/api/features', headers=self.mhdr).get_json()['can_edit'], False)
        r = self.set_features(self.hdr, pilot=True).get_json()
        self.assertTrue(r['enabled']['pilot'])
        self.assertNotEqual(self.hub.get('/api/pilot/config', headers=self.hdr).status_code, 404)
        with store.team_scope(self.team):
            store.set_cfg('pilot_probe', 1)
        self.set_features(self.hdr, pilot=False)
        self.assert_disabled(self.hub.get('/api/pilot/config', headers=self.hdr), 'pilot')
        with store.team_scope(self.team):
            self.assertEqual(store.conf().get('pilot_probe'), 1, '关闭模块不删除数据')
        self.assertEqual(self.set_features(self.hdr, nope=True).status_code, 400)
        self.assertEqual(self.set_features(self.hdr, pilot='yes').status_code, 400)

    def test_dependencies(self):
        r = self.set_features(self.hdr, network=True).get_json()
        self.assertTrue(r['enabled']['network'] and r['enabled']['forge'], '开启经验网络时一并开启经验库')
        self.assertNotEqual(self.hub.get('/api/engine/network', headers=self.hdr).status_code, 404)
        r = self.set_features(self.hdr, forge=False).get_json()
        self.assertFalse(r['enabled']['network'], '关闭经验库时经验网络一并关闭')
        self.assert_disabled(self.hub.get('/api/engine/network', headers=self.hdr), 'network')

    def test_site_override_wins_over_team(self):
        features.set_site_overrides({'pilot': True})
        self.assertTrue(features.feature_enabled(self.team, 'pilot'))
        self.assertNotEqual(self.hub.get('/api/pilot/config', headers=self.hdr).status_code, 404)
        r = self.set_features(self.hdr, pilot=False)
        self.assertEqual(r.status_code, 409)
        features.set_site_overrides({'pilot': False})
        self.assert_disabled(self.hub.get('/api/pilot/config', headers=self.hdr), 'pilot')
        features.set_site_overrides({'pilot': None})
        self.assertFalse(features.feature_enabled(self.team, 'pilot'))
        with self.assertRaises(ValueError):
            features.set_site_overrides({'pilot': 'on'})

    def test_traffic_map_is_site_only(self):
        r = self.hub.get('/api/platform/traffic?days=7&group=country')
        self.assertEqual((r.status_code, r.get_json()['error']), (404, features.SITE_DISABLED))
        self.assertNotIn('traffic_map', self.hub.get('/api/features', headers=self.hdr).get_json()['enabled'])
        features.set_site_overrides({'traffic_map': True})
        self.assertEqual(self.hub.get('/api/platform/traffic?days=7&group=country').status_code, 401, '开启后回到原有的管理员校验')

    def test_migration_keeps_modules_with_data_and_is_repeatable(self):
        with store.team_scope(self.team), store.project_scope('default'):
            store.set_cfg('features_migrated', False)
            store.set_cfg('features', {})
            store.run("INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)", (time.time(), 1, None, 'a2a_handoff', 'x'))
            r = features.migrate_team()
            self.assertTrue(r['migrated'])
            self.assertEqual(r['counts']['a2a'], 1)
            self.assertEqual(r['features'], {**dict.fromkeys(LOW, False), 'a2a': True, 'traffic_map': False, 'research': False})
            again = features.migrate_team()
            self.assertFalse(again['migrated'], '迁移可重复执行，不覆盖之后的设置')
        lines = []
        results = features.migrate_all(lines.append)
        self.assertTrue(any(self.team in line for line in lines), lines)
        self.assertEqual(results[0]['team'], 'site')


if __name__ == '__main__':
    unittest.main()
