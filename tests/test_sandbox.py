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


if __name__ == '__main__':
    unittest.main()
