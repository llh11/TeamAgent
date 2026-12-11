"""第 13 段：电脑端减负回归。"""
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'client'))
sys.path.insert(0, str(ROOT / 'client' / 'teamagent_pkg'))


def read(p):
    return (ROOT / p).read_text(encoding='utf-8')


class StudioSlimTests(unittest.TestCase):
    def test_browser_disabled_by_default(self):
        self.assertIn('"browser_enabled": False', read('client/teamagent_pkg/config.py'))
        work = read('client/teamagent_pkg/agent_work.py')
        self.assertNotIn("get('browser_enabled', True)", work)
        self.assertEqual(work.count('预览组件未安装'), 2)

    def test_install_all_enables_only_after_success(self):
        s = read('client/agent_studio.py')
        self.assertIn("('preview','mcp','all')", s)
        body = s[s.index('def install(self,kind)'):s.index('def check_update')]
        self.assertLess(body.index('install_preview'), body.index('browser_enabled=True'))
        self.assertIn('NODE_MISSING', body)
        self.assertIn('nodejs.org', s)

    def test_app_id_renamed_with_legacy(self):
        s = read('client/agent_studio.py')
        self.assertIn("APP_ID='TeamAgent'", s)
        self.assertIn("LEGACY_APP_ID='TeamAgent.Studio'", s)

    def test_team_mode_hides_personal_model(self):
        s = read('client/studio/app.js')
        self.assertIn("${workspace==='personal'?`<section class=\"panel settings-panel\"><h2>个人工作区的 AI 模型", s)
        self.assertIn('团队模式使用团队的 AI 模型，无需填写', s)
        self.assertEqual(s.count("button('install-preview'"), 1)
        self.assertNotIn("button('install-mcp'", s)

    def test_toolbox_groups_by_workspace(self):
        s = read('client/studio/app.js')
        self.assertIn("['更多',['activity','humans','orch','code','design','usage']]", s)
        self.assertIn("T?'团队经验':'本机经验'", s)
        self.assertIn("T?'设置':'个人设置'", s)

    def test_first_run_three_steps(self):
        s = read('client/studio/team.js')
        for word in ('登录', '选团队和项目', '开始接单'):
            self.assertIn(word, s[s.index('function firstRunSteps'):s.index('function teamView')])

    def test_user_readme_has_no_dev_details(self):
        s = read('client/README.md')
        for bad in ('python ', 'teamctl', 'RelayKey', 'RelayUrl', 'setup_local'):
            self.assertNotIn(bad, s)
        self.assertTrue((ROOT / 'docs/dev/电脑端开发说明.md').is_file())


if __name__ == '__main__':
    unittest.main()
