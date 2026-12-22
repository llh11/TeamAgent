"""第 08 段 B：网页 AI 完成文档任务并进入审核；额度不足退回待开始；无可用模型返回 402。"""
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
import jobs  # noqa: E402
import model_account  # noqa: E402
import store  # noqa: E402
from humans import web_ai  # noqa: E402


class WebAiTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        for target, name, value in [(store, 'STORAGE', tmp.name), (store, 'DB_PATH', os.path.join(tmp.name, 'hub.sqlite3')),
                                    (store, '_ready', False), (store, '_tenant_ready', set()),
                                    (admin, 'relay_call', lambda *a, **k: {}),
                                    (jobs, 'start', lambda kind, fn, *a: (fn(*a), 1)[1])]:
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.c = app.app.test_client()
        self.c.post('/api/accounts/register', json={'username': 'webai_owner', 'name': '负责人',
                                                    'password': 'test-password-long', 'agree': True})
        r = self.c.post('/api/accounts/teams', json={'name': '活动组'}).get_json()
        self.team, self.h = r['team_id'], {'Authorization': 'Bearer ' + r['token']}
        t = self.c.post('/api/human/tasks', headers=self.h, json={'title': '写活动通知', 'criteria': '包含时间地点'}).get_json()
        self.tid = t['task_id']

    def status(self):
        with store.team_scope(self.team):
            return store.row('SELECT status FROM human_tasks WHERE id=?', (self.tid,))['status']

    def test_blocked_member_gets_402(self):
        import accounts
        with accounts.registry(True) as c:
            c.execute('UPDATE trial_claims SET amount=0')
        r = self.c.post(f'/api/human/tasks/{self.tid}/web-ai', headers=self.h, json={})
        self.assertEqual(r.status_code, 402)
        self.assertEqual(self.status(), 'todo')

    def test_output_enters_review(self):
        with patch.object(model_account, 'blocked', lambda *a, **k: False), \
             patch.object(jobs, 'model_chat', lambda *a, **k: '# 活动通知\n时间：周六 地点：礼堂'):
            r = self.c.post(f'/api/human/tasks/{self.tid}/web-ai', headers=self.h, json={})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(self.status(), 'submitted')
        with store.team_scope(self.team):
            s = store.row('SELECT note, origin FROM human_submissions WHERE task_id=?', (self.tid,))
        self.assertTrue(s['note'].startswith('> 由 AI 生成，请审核'))
        self.assertEqual(s['origin'], 'web_ai')

    def test_quota_failure_returns_to_todo(self):
        def boom(*a, **k):
            raise RuntimeError('额度已用尽：quota')
        with patch.object(model_account, 'blocked', lambda *a, **k: False), patch.object(jobs, 'model_chat', boom):
            self.c.post(f'/api/human/tasks/{self.tid}/web-ai', headers=self.h, json={})
        self.assertEqual(self.status(), 'todo')

    def test_empty_output_returns_to_todo(self):
        with patch.object(model_account, 'blocked', lambda *a, **k: False), \
             patch.object(jobs, 'model_chat', lambda *a, **k: '   '):
            r = self.c.post(f'/api/human/tasks/{self.tid}/web-ai', headers=self.h, json={})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.status(), 'todo')

    def test_unassigned_task_uses_triggering_admin_as_submitter(self):
        with store.team_scope(self.team):
            store.run('UPDATE human_tasks SET assignee=NULL WHERE id=?', (self.tid,))
        with patch.object(model_account, 'blocked', lambda *a, **k: False), \
             patch.object(jobs, 'model_chat', lambda *a, **k: '# 活动通知\n时间：周六 地点：礼堂'):
            r = self.c.post(f'/api/human/tasks/{self.tid}/web-ai', headers=self.h, json={})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.status(), 'submitted')
        with store.team_scope(self.team):
            s = store.row('SELECT member_id FROM human_submissions WHERE task_id=?', (self.tid,))
        self.assertIsNotNone(s['member_id'])

    def test_refs_isolated_by_project(self):
        import io
        from humans.assets import store_upload
        with store.team_scope(self.team):
            with store.project_scope('default'):
                store_upload(io.BytesIO(b'DEFAULT_ONLY_SECRET'), 'def.txt', 'project', '', '', '', task_id=self.tid, owner=1)
            with store.project_scope('proj_b'):
                store_upload(io.BytesIO(b'PROJB_ONLY_CONTENT'), 'b.txt', 'project', '', '', '', task_id=self.tid, owner=1)
                refs = web_ai._refs({'id': self.tid})
        names = [r['文件'] for r in refs]
        self.assertIn('b.txt', names)
        self.assertNotIn('def.txt', names)


if __name__ == '__main__':
    unittest.main()
