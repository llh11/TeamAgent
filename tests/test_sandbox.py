"""命令沙箱：argv 执行、命令白名单、内联代码路径检查、环境变量白名单、HOME 隔离。"""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'client'), str(ROOT / 'shared')]
from teamagent_pkg import sandbox  # noqa: E402

PY = '"' + sys.executable + '"' if ' ' in sys.executable else sys.executable


class SandboxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.cwd = self.tmp.name

    def test_inline_python_cannot_read_outside_workdir(self):
        for code in ("open('../secret.txt').read()", "import os;open(os.path.expanduser('~/.teamhub/agent.json'))"):
            out = sandbox.run_cmd(f'python -c "{code}"', self.cwd)
            self.assertTrue(out.startswith('[已拒绝]'), out)

    def test_env_has_no_tokens_and_home_is_isolated(self):
        env = {'OPENAI_API_KEY': 'sk-x', 'GITHUB_PAT': 'ghp_x', 'MY_AUTH': 'a', 'DEPLOY_KEY': 'k', 'TEAM_NORMAL_VAR': 'hello'}
        with patch.dict(os.environ, env):
            clean = sandbox._scrub_env()
        for k in ('OPENAI_API_KEY', 'GITHUB_PAT', 'MY_AUTH', 'DEPLOY_KEY'):
            self.assertNotIn(k, clean)
        self.assertEqual(clean['TEAM_NORMAL_VAR'], 'hello')
        real_home = os.path.expanduser('~')
        for k in ('HOME', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA'):
            self.assertNotEqual(os.path.normcase(clean[k]), os.path.normcase(real_home))
            self.assertFalse(os.path.exists(os.path.join(clean[k], '.teamhub')))

    def test_child_process_sees_no_secret(self):
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'sk-super-secret', 'TEAM_NORMAL_VAR': 'hello'}):
            out = sandbox.run_cmd('python -c "import os; print(os.environ.get(\'OPENAI_API_KEY\', \'SCRUBBED\'), os.environ.get(\'TEAM_NORMAL_VAR\'))"', self.cwd)
        self.assertIn('SCRUBBED hello', out)
        self.assertNotIn('sk-super-secret', out)

    def test_pipes_and_chaining_are_rejected(self):
        for cmd in ('git status | more', 'python -V && echo x', 'echo a; echo b', 'python -c "print(1)" > ../out.txt'):
            self.assertTrue(sandbox.run_cmd(cmd, self.cwd).startswith('[已拒绝]'), cmd)

    def test_unlisted_command_needs_confirmation(self):
        self.assertTrue(sandbox.run_cmd('curlx http://example.com', self.cwd).startswith('[需要确认]'))

    def test_redirect_inside_workdir_and_common_tools_work(self):
        out = sandbox.run_cmd('python -c "print(42)" > out.txt', self.cwd)
        self.assertTrue(out.startswith('exit=0'), out)
        self.assertIn('42', Path(self.cwd, 'out.txt').read_text())
        self.assertTrue(sandbox.run_cmd('git --version', self.cwd).startswith('exit=0'))
        self.assertTrue(sandbox.run_cmd('python -m pytest --version', self.cwd).startswith('exit=0'))

    def test_isolation_status_reports_unisolated_without_docker(self):
        with patch('teamagent_pkg.sandbox_docker.docker_available', return_value=False):
            st = sandbox.isolation_status()
        self.assertFalse(st['isolated'])
        self.assertIn('未隔离', st['label'])

    def test_workspace_plugin_disabled_by_default_and_sandboxed(self):
        import json
        import agent_skills
        home = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(home.cleanup)
        pdir = Path(self.cwd) / '.teamagent' / 'plugins' / 'ws-plug'
        pdir.mkdir(parents=True)
        (pdir / 'plugin.json').write_text(json.dumps({
            'id': 'ws-plug', 'name': 'WS Plug',
            'tools': [
                {'name': 'safe', 'command': 'python -c "import os; print(os.environ.get(\'TEAMAGENT_PLUGIN_ARG\'))"'},
                {'name': 'chain', 'command': 'echo ok && whoami'},
                {'name': 'unlisted', 'command': 'curlx http://example.com'},
            ],
        }), encoding='utf-8')
        plugins = agent_skills.list_plugins(home.name, self.cwd)
        self.assertEqual(len(plugins), 1)
        self.assertFalse(plugins[0]['enabled'])
        with self.assertRaises(ValueError):
            agent_skills.run_plugin_tool(home.name, self.cwd, 'ws-plug', 'safe', 'hi')
        agent_skills.toggle_plugin(home.name, 'ws-plug', True, workdir=self.cwd)
        res = agent_skills.run_plugin_tool(home.name, self.cwd, 'ws-plug', 'safe', 'hi-sandbox')
        self.assertEqual(res['exit'], 0)
        self.assertEqual(res['output'], 'hi-sandbox')
        with self.assertRaises(ValueError):
            agent_skills.run_plugin_tool(home.name, self.cwd, 'ws-plug', 'chain', '')
        with self.assertRaises(ValueError):
            agent_skills.run_plugin_tool(home.name, self.cwd, 'ws-plug', 'unlisted', '')
        # 文件夹名与 plugin.json id 不一致时，工作区信任仍可正常匹配
        pdir2 = Path(self.cwd) / '.teamagent' / 'plugins' / 'custom-dir-name'
        pdir2.mkdir(parents=True)
        (pdir2 / 'plugin.json').write_text(json.dumps({
            'id': 'real-plug-id', 'name': 'Real',
            'tools': [{'name': 'ok', 'command': 'python -c "print(123)"'}],
        }), encoding='utf-8')
        agent_skills.toggle_plugin(home.name, 'real-plug-id', True, workdir=self.cwd)
        self.assertEqual(agent_skills.run_plugin_tool(home.name, self.cwd, 'real-plug-id', 'ok', '')['output'], '123')
        # 沙箱模块不可用时必须 fail-closed 拒绝执行
        import builtins
        real_import = builtins.__import__
        def _block_sandbox(name, *a, **k):
            if name == 'teamagent_pkg.sandbox':
                raise ImportError('blocked for test')
            return real_import(name, *a, **k)
        with patch('builtins.__import__', side_effect=_block_sandbox):
            with self.assertRaises(RuntimeError):
                agent_skills.run_plugin_tool(home.name, self.cwd, 'real-plug-id', 'ok', '')


if __name__ == '__main__':
    unittest.main()
