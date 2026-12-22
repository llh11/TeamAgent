"""第 31 步：智能组织视图开关、雷达并入通知中心、新手引导五步、术语表。"""
import os
from pathlib import Path
import sys
import tempfile
import unittest

import pytest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]

import app, store, features, projects  # noqa: E402


class OrgViewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for obj, key, val in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                              (store, '_ready', False), (store, '_tenant_ready', set())]:
            p = patch.object(obj, key, val); p.start(); self.addCleanup(p.stop)
        for k in ('site_overrides', 'team_settings'):
            p = patch.object(features, k, return_value={}); p.start(); self.addCleanup(p.stop)
        p = patch.object(features, 'ensure_migrated', return_value=None); p.start(); self.addCleanup(p.stop)
        p = patch.object(projects, 'current', return_value={'id': 'default', 'kind': 'dev', 'state': 'active', 'name': 'dev'}); p.start(); self.addCleanup(p.stop)
        self.c = app.app.test_client()

    @pytest.mark.real_feature_defaults
    def test_default_off_and_routes_refused(self):
        self.assertFalse(features.BY_KEY['org_view']['default'])
        self.assertFalse(features.resolve()['org_view'])
        for path in ('/api/reports/team', '/api/reports/settings', '/api/me/twin', '/api/twin/team-quota'):
            key = features.key_for_path(path)
            self.assertEqual(key, 'org_view', path)
            self.assertFalse(features.resolve()[key], path)
        with app.app.test_request_context('/'):
            resp, code = features.refuse('org_view')
        self.assertEqual(code, 404)
        self.assertEqual(resp.get_json()['reason_code'], 'feature_disabled')

    def test_infra_routes_not_gated(self):
        for path in ('/api/memory', '/api/memory/share', '/api/policy', '/api/notifications'):   # prep 归智能组织、radar 归主动提醒（见 test_feature_coverage）
            self.assertIsNone(features.key_for_path(path), path)

    def test_enabled_when_team_turns_on(self):
        with patch.object(features, 'team_settings', return_value={'org_view': True}):
            self.assertTrue(features.resolve()['org_view'])

    def test_suggest_rule(self):
        def fake(counts):
            return lambda sql, args=(): counts['m'] if 'members' in sql else counts['a']
        for m, a, want in ((1, 0, False), (2, 0, True), (1, 1, True)):
            with patch.object(features, '_count', side_effect=fake({'m': m, 'a': a})):
                self.assertIs(features.org_view_ready(), want)


def test_radar_moved_into_notify_drawer():
    html = (ROOT / 'hub/web/index.html').read_text(encoding='utf-8')
    assert html.count('id="radar-card"') == 1
    assert html.index('id="notify-drawer"') < html.index('id="radar-card"') < html.index('id="notify-list"')


def test_front_gates_and_rename():
    js = (ROOT / 'hub/web/notify.js').read_text(encoding='utf-8')
    assert js.count("feature: 'org_view'") >= 5   # 第 11 段：提醒设置改为注册表，按注册项里的开关声明统计
    assert "if (!featureOn('org_view')) { document.getElementById('agent-cards')?.remove(); return; }" in js
    assert "a.textContent = '智能组织'" in js
    assert "'org_view'" in (ROOT / 'hub/web/app.js').read_text(encoding='utf-8')


def test_tour_steps_and_glossary():
    tour = (ROOT / 'hub/web/onboarding.js').read_text(encoding='utf-8')
    live = (ROOT / 'deploy/web-experience/src/features.js').read_text(encoding='utf-8')
    def steps(src):
        return src[src.index('function tourSteps() {'):src.index('function startTour() {')]
    assert steps(live) == steps(tour)   # 线上源码与旧源文件同步
    assert 6 <= steps(live).count(', title: ') <= 8   # 引导固定 6–8 步
    assert 'n<8' in live   # 续看进度的上限与步数一致
    assert '跳过引导' in tour and 'tourStart' in tour
    g = (ROOT / 'docs/术语表.md').read_text(encoding='utf-8')
    for w in ('智能组织', '智能体', '动作卡片 | hub/actions.py'):
        assert w in g


if __name__ == '__main__':
    unittest.main()
