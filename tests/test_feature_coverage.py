"""第 05 段：功能开关前缀补全。用真实默认值（不全开）验证关闭时所有前缀 404，开启后放行。"""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]
import admin  # noqa: E402
import app  # noqa: E402
import features  # noqa: E402
import store  # noqa: E402

pytestmark = pytest.mark.real_feature_defaults

PATHS = {
    'forge': ['/api/engine/eval', '/api/engine/skills', '/api/engine/releases'],
    'org_view': ['/api/orgs', '/api/org-metrics', '/api/team/goal-requests',
                 '/api/tasks/1/prep', '/api/reports'],
    'proactive': ['/api/radar', '/api/briefs', '/api/briefs/settings'],
    'pilot': ['/api/pilot/records'],
    'runners': ['/api/runners'],
}


class PrefixMatchTests(unittest.TestCase):
    def test_wildcard_segment(self):
        self.assertEqual(features.key_for_path('/api/tasks/12/prep'), 'org_view')
        self.assertEqual(features.key_for_path('/api/tasks/12/precheck'), 'org_view')
        self.assertIsNone(features.key_for_path('/api/tasks/12'))
        self.assertIsNone(features.key_for_path('/api/tasks//prep'))

    def test_basic_engine_search_stays_core(self):
        for p in ('/api/engine', '/api/engine/search', '/api/engine/bundles', '/api/engine/feedback',
                  '/api/engine/policy', '/api/engine/strategies/x/review'):
            self.assertIsNone(features.key_for_path(p), p)

    def test_core_list_has_no_switchable_modules(self):
        self.assertFalse(any('科研' in c or c == '经验库' for c in features.CORE))

    def test_proactive_defaults_off(self):
        self.assertFalse(features.BY_KEY['proactive']['default'])


class FeatureCoverageTests(unittest.TestCase):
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
        c = app.app.test_client()
        c.post('/api/accounts/register', json={'username': 'cov_owner', 'name': '所有者', 'password': 'test-password-long', 'agree': True})
        r = c.post('/api/accounts/teams', json={'name': '开关覆盖', 'kind': 'dev'}).get_json()
        self.hdr = {'Authorization': 'Bearer ' + r['token']}

    def _blocked(self, path):
        r = self.hub.get(path, headers=self.hdr)
        body = r.get_json(silent=True) or {}
        return r.status_code == 404 and body.get('reason_code') == 'feature_disabled'

    def test_each_switch_blocks_all_prefixes_when_off_and_releases_when_on(self):
        for key, paths in PATHS.items():
            with self.subTest(feature=key):
                for p in paths:
                    self.assertTrue(self._blocked(p), (key, p, '默认关闭时应 404'))
                r = self.hub.post('/api/features', headers=self.hdr, json={'features': {key: True}})
                self.assertEqual(r.status_code, 200, r.get_json())
                for p in paths:
                    self.assertFalse(self._blocked(p), (key, p, '开启后不应再被开关拦截'))

    def test_engine_search_reachable_with_forge_off(self):
        self.assertFalse(self._blocked('/api/engine/search?q=x'))


if __name__ == '__main__':
    unittest.main()
