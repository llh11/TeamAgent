"""第 10 段：只填标题能建任务；未开始的任务一次就能提交；退回后重新提交成功。"""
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
import store  # noqa: E402


class TaskFormTests(unittest.TestCase):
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
        self.c.post('/api/accounts/register', json={'username': 'form_owner', 'name': '负责人',
                                                    'password': 'test-password-long', 'agree': True})
        r = self.c.post('/api/accounts/teams', json={'name': '表单组'}).get_json()
        self.team, self.h = r['team_id'], {'Authorization': 'Bearer ' + r['token']}
        with store.team_scope(self.team):
            self.me = store.row("SELECT id FROM members WHERE role='admin'")['id']

    def create(self):
        r = self.c.post('/api/human/tasks', headers=self.h, json={'title': '订场地', 'assignee': self.me})
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()['task_id']

    def submit(self, tid):
        return self.c.post(f'/api/human/tasks/{tid}/submit', headers=self.h,
                           json={'note': '场地已确认，周六下午礼堂', 'checks': [{'done': True, 'evidence': '见说明'}]})

    def test_title_only(self):
        tid = self.create()
        with store.team_scope(self.team):
            self.assertIn('订场地', store.row('SELECT criteria FROM human_tasks WHERE id=?', (tid,))['criteria'])

    def test_submit_todo_directly_and_resubmit_after_rework(self):
        tid = self.create()
        r = self.submit(tid)
        self.assertEqual(r.status_code, 200, r.get_json())
        with store.team_scope(self.team):
            store.run("UPDATE human_tasks SET status='rework' WHERE id=?", (tid,))
            store.run("UPDATE human_submissions SET state='rework' WHERE task_id=?", (tid,))
        self.assertEqual(self.submit(tid).status_code, 200)


if __name__ == '__main__':
    unittest.main()
