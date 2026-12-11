"""第 31 步补充：科研模块只对科研项目开放（服务端拦截、设置不可手动开关、MCP 工具按项目类型隐藏）。"""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]

import app, store, projects, features, member_mcp  # noqa: E402

DEV = {'id': 'p-dev', 'kind': 'dev', 'state': 'active', 'name': 'dev'}
RES = {'id': 'p-res', 'kind': 'research', 'state': 'active', 'name': 'res'}


def paper_rules():
    return [r for r in app.app.url_map.iter_rules() if r.rule.startswith('/api/papers')]


class ResearchGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for obj, key, val in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                              (store, '_ready', False), (store, '_tenant_ready', set())]:
            p = patch.object(obj, key, val); p.start(); self.addCleanup(p.stop)
        p = patch.object(features, 'site_overrides', return_value={}); p.start(); self.addCleanup(p.stop)
        p = patch.object(features, 'team_settings', return_value={}); p.start(); self.addCleanup(p.stop)
        p = patch.object(features, 'ensure_migrated', return_value=None); p.start(); self.addCleanup(p.stop)
        self.c = app.app.test_client()

    def _call_all(self, project):
        out = []
        with patch.object(projects, 'current', return_value=project):
            for r in paper_rules():
                for m in sorted((r.methods or set()) - {'HEAD', 'OPTIONS'}):
                    import re
                    url = re.sub(r'<(?:int:)?[^>]+>', '1', r.rule)
                    resp = self.c.open(url, method=m, json={} if m != 'GET' else None)
                    out.append((m, r.rule, resp.status_code, resp.get_json(silent=True) or {}))
        return out

    def test_all_paper_routes_refused_in_dev_project(self):
        calls = self._call_all(DEV)
        self.assertGreaterEqual(len(paper_rules()), 65)  # 64 个科研路由 + runners.py 的 repro-bundle
        self.assertGreaterEqual(len(calls), 66)
        for m, rule, code, body in calls:
            self.assertEqual(code, 403, f'{m} {rule}')
            self.assertEqual(body.get('reason_code'), 'feature_disabled', f'{m} {rule}')
            self.assertEqual(body.get('error'), '该功能仅用于科研项目', f'{m} {rule}')

    def test_research_project_passes_guard(self):
        for m, rule, code, body in self._call_all(RES):
            self.assertFalse(code == 403 and body.get('reason_code') == 'feature_disabled', f'{m} {rule}')

    def test_switch_kind_back_and_forth_restores_access(self):
        for project, blocked in ((RES, False), (DEV, True), (RES, False)):
            with patch.object(projects, 'current', return_value=project):
                self.assertEqual(not features.resolve()['research'], blocked)

    def test_not_a_team_toggle_and_core_label(self):
        self.assertNotIn('论文写作', features.CORE)
        self.assertEqual(features.BY_KEY['research'].get('project_kind'), 'research')   # 第 05 段：科研改为开关，仅科研项目开放
        with app.app.test_request_context('/'):
            with patch.object(projects, 'current', return_value=DEV), patch.object(projects, 'owner_id', return_value=1):
                v = features.view()
        self.assertNotIn('research', [f['key'] for f in v['features']])
        self.assertTrue(features.BY_KEY['research'].get('project_kind'))


class McpPaperToolsTests(unittest.TestCase):
    def test_paper_tools_detected(self):
        self.assertEqual(member_mcp.PAPER_TOOLS, {'list_papers', 'get_paper', 'get_section', 'save_section', 'submit_section', 'review_section'})

    def test_research_project_detection(self):
        import contextlib
        ident = {'team': 'legacy'}
        nul = lambda *a, **k: contextlib.nullcontext()
        with app.app.test_request_context('/', headers={'X-Project-ID': 'default'}),                 patch.object(store, 'team_scope', nul), patch.object(store, 'project_scope', nul):
            with patch.object(projects, 'is_research', return_value=False):
                self.assertIs(member_mcp._research_project(ident), False)
            with patch.object(projects, 'is_research', return_value=True):
                self.assertIs(member_mcp._research_project(ident), True)
            with patch.object(projects, 'is_research', side_effect=RuntimeError('db')):
                self.assertIsNone(member_mcp._research_project(ident))

    def test_list_and_call_wiring(self):
        src = (ROOT / 'hub' / 'member_mcp.py').read_text(encoding='utf-8')
        self.assertIn('hide_papers = _research_project(identity) is False', src)
        self.assertIn('not (name in PAPER_TOOLS and hide_papers)', src)
        self.assertIn("_research_project(identity, args) is False", src)


if __name__ == '__main__':
    unittest.main()
