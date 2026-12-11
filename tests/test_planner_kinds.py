"""第 06 段：规划提示词按项目类型分流，清理比赛残留，新团队默认通用项目。"""
import inspect
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]
import admin  # noqa: E402
import app  # noqa: E402
import chat  # noqa: E402
import dispatch  # noqa: E402
import planner  # noqa: E402
import projects  # noqa: E402
import store  # noqa: E402

KW = dict(n=3, mins=600, tail=60, lo=3, hi=9)


class PromptKindTests(unittest.TestCase):
    def test_general_prompt_has_no_code_requirements(self):
        s = planner.render_sys(kind='general', **KW)
        for word in ('owns', '技术栈', '验收命令', 'architecture'):
            self.assertNotIn(word, s.replace('不要输出 owns、代码目录、技术栈或命令', ''), word)
        self.assertIn('accept', s)
        self.assertNotIn('{n}', s)

    def test_dev_prompt_keeps_owns(self):
        s = planner.render_sys(kind='dev', **KW)
        self.assertIn('owns', s)
        self.assertIn('architecture', s)

    def test_general_plan_without_owns_passes_path_check(self):
        planner.validate_plan_paths([{'title': '订场地'}, {'title': '写通知', 'owns': []}])

    def test_no_contest_wording_in_prompts(self):
        for text in (chat.SYS, planner.REPLAN_SYS, dispatch.DISPATCH_SYS, planner.PLAN_SYS, planner.GENERAL_SYS):
            self.assertNotIn('黑客松', text)
        src = inspect.getsource(planner.build_prompt)
        self.assertNotIn('赛题', src)
        self.assertNotIn('"赛道"', src)

    def test_general_is_first_kind(self):
        self.assertEqual(next(iter(projects.KINDS)), 'general')


class NewTeamKindTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        for target, name, value in [(store, 'STORAGE', tmp.name), (store, 'DB_PATH', os.path.join(tmp.name, 'hub.sqlite3')),
                                    (store, '_ready', False), (store, '_tenant_ready', set()),
                                    (admin, 'relay_call', lambda *a, **k: {})]:
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.c = app.app.test_client()
        r = self.c.post('/api/accounts/register', json={'username': 'kind_owner', 'name': '负责人',
                                                        'password': 'test-password-long', 'agree': True})
        self.assertEqual(r.status_code, 200, r.get_json())

    def _kind(self, **body):
        r = self.c.post('/api/accounts/teams', json={'name': '活动组', **body}).get_json()
        self.assertTrue(r['ok'], r)
        with store.team_scope(r['team_id']):
            return store.conf().get('project_kind')

    def test_default_is_general(self):
        self.assertEqual(self._kind(), 'general')

    def test_explicit_dev_kept(self):
        self.assertEqual(self._kind(kind='dev'), 'dev')


if __name__ == '__main__':
    unittest.main()


class GeneralPlanSplitTests(NewTeamKindTests):
    """第 08 段：通用项目规划按 exec 分流，human/web_ai 建成人员任务。"""
    def _apply(self, tasks):
        import planner
        r = self.c.post('/api/accounts/teams', json={'name': '分流组'}).get_json()
        with store.team_scope(r['team_id']):
            ms = [dict(m) for m in store.rows("SELECT * FROM members WHERE role IN ('admin','member')")]
            name = ms[0]['name']
            for t in tasks:
                t['assignee'] = name
            out = planner.apply_plan({'tasks': tasks}, ms)
            n_agent = store.row('SELECT COUNT(*) n FROM tasks')['n']
            n_human = store.row('SELECT COUNT(*) n FROM human_tasks')['n']
        return out, n_agent, n_human

    def test_mixed_plan(self):
        out, a, h = self._apply([{'key': 't1', 'title': '写通知', 'exec': 'web_ai', 'accept': '有时间地点'},
                                 {'key': 't2', 'title': '订场地', 'exec': 'human'},
                                 {'key': 't3', 'title': '做报名页', 'deps': ['t1']}])
        self.assertEqual((a, h, out['tasks']), (1, 2, 3))

    def test_all_human_plan(self):
        out, a, h = self._apply([{'key': 't1', 'title': '订场地', 'exec': 'human'}])
        self.assertEqual((a, h), (0, 1))
