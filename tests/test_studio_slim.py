"""第 13 段：电脑端减负回归。"""
import json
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

    def test_execution_settings_are_automatic(self):
        s = read('client/studio/app.js')
        form = s[s.index('function settings(){'):s.index('function reminderPanel')]
        for name in ('parallel', 'max_steps', 'design_preferences', 'allow_run', 'confirm_commands', 'team_experience'):
            self.assertNotIn(name, form)
        self.assertNotIn('执行与设计', s)
        # 旧版本保存过的限制不会被悄悄放开，界面给出恢复入口
        self.assertIn('${legacyExecutionNotice(s)}', form)
        self.assertIn("case'reset-execution':await api('settings',AUTO_EXECUTION)", s)
        # 恢复自动用的值与执行器默认值一致
        from teamagent_pkg.config import DEFAULTS
        for key, js in dict(parallel='3', max_steps='40', allow_run='true', confirm_commands='false',
                            team_experience='true', design_preferences="''").items():
            self.assertIn(f'{key}:{js}', s[s.index('const AUTO_EXECUTION='):s.index('function legacyExecutionNotice')])
            self.assertEqual(json.dumps(DEFAULTS[key]).replace('""', "''"), js)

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
