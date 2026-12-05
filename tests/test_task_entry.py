"""阶段 3：单一新建任务入口、重试不重复创建、排期预览不写入。"""
from datetime import datetime
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT / 'shared'), str(ROOT)]
import app
import scheduling
import store


def ts(value):
    return datetime.fromisoformat(value).replace(tzinfo=scheduling.TZ).timestamp()


class TaskEntryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, value in [('STORAGE', tmp.name), ('DB_PATH', str(Path(tmp.name) / 'hub.sqlite3')),
                            ('_ready', False), ('_tenant_ready', set())]:
            p = patch.object(store, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.c = app.app.test_client()
        self.owner = store.run("INSERT INTO members(name,role,token) VALUES('负责人','admin','owner')")
        self.worker = store.run("INSERT INTO members(name,role,token) VALUES('队员','member','worker')")
        self.admin = {'Authorization': 'Bearer owner'}
        self.member = {'Authorization': 'Bearer worker'}
        store.set_cfg('brief', '任务入口项目')

    def body(self, **kw):
        return {'title': '登录接口', 'accept': '返回 200 与令牌', 'assignee': self.worker,
                'request_id': str(uuid4()), **kw}

    def test_admin_creates_one_task_and_retry_is_idempotent(self):
        b = self.body(detail='说明', est_min=45, priority=3, owns=['src/auth/'])
        r1 = self.c.post('/api/tasks', json=b, headers=self.admin).get_json()
        r2 = self.c.post('/api/tasks', json=b, headers=self.admin).get_json()
        self.assertTrue(r1['ok'], r1)
        self.assertEqual(r1['task_id'], r2['task_id'])
        self.assertEqual(store.row("SELECT COUNT(*) n FROM tasks WHERE title='登录接口'")['n'], 1)
        t = store.row('SELECT * FROM tasks WHERE id=?', (r1['task_id'],))
        self.assertEqual((t['assignee'], t['est_min'], t['priority'], t['status']), (self.worker, 45, 3, 'todo'))
        changed = self.c.post('/api/tasks', json={**b, 'title': '另一个'}, headers=self.admin)
        self.assertEqual(changed.status_code, 409)

    def test_required_fields_permissions_and_dependencies(self):
        self.assertEqual(self.c.post('/api/tasks', json=self.body(accept=''), headers=self.admin).status_code, 400)
        self.assertEqual(self.c.post('/api/tasks', json=self.body(assignee=self.owner), headers=self.member).status_code, 403)
        own = self.c.post('/api/tasks', json=self.body(assignee=self.worker, title='自己的'), headers=self.member).get_json()
        self.assertTrue(own['ok'], own)
        bad = self.c.post('/api/tasks', json=self.body(deps=[9999]), headers=self.admin)
        self.assertEqual(bad.status_code, 400)
        dep = self.c.post('/api/tasks', json=self.body(deps=[own['task_id']], hard_deps=True, title='下游'),
                          headers=self.admin).get_json()
        t = store.row('SELECT deps,hard_deps FROM tasks WHERE id=?', (dep['task_id'],))
        self.assertIn(str(own['task_id']), str(t['deps']))
        self.assertIn(str(own['task_id']), str(t['hard_deps']))
        self.assertEqual(self.c.post('/api/tasks', json={**self.body(), 'request_id': 'x'}, headers=self.admin).status_code, 400)

    def test_human_task_retry_with_request_id_creates_once(self):
        b = {'title': '采集问卷', 'criteria': '回收 30 份', 'assignee': self.worker, 'execution_mode': 'human',
             'request_id': str(uuid4())}
        r1 = self.c.post('/api/human/tasks', json=b, headers=self.admin).get_json()
        r2 = self.c.post('/api/human/tasks', json=b, headers=self.admin).get_json()
        self.assertTrue(r1['ok'], r1)
        self.assertTrue(r2.get('duplicate'), r2)
        self.assertEqual(store.row("SELECT COUNT(*) n FROM human_tasks WHERE title='采集问卷'")['n'], 1)
        self.assertEqual(store.row("SELECT COUNT(*) n FROM tasks")['n'], 0)

    def test_schedule_preview_does_not_write_and_reports_totals(self):
        now = ts('2026-11-16 08:00')
        store.set_cfg('deadline_ts', ts('2026-11-16 18:00'))
        cal = dict(default_available=False, rules=[dict(day='mon', start='10:00', end='13:00', kind='free')])
        self.assertTrue(self.c.post('/api/schedules', headers=self.member, json=cal).get_json()['ok'])
        tid = store.run("INSERT INTO tasks(title,assignee,est_min) VALUES('排期任务',?,60)", (self.worker,))
        store.run("INSERT INTO tasks(title,assignee,est_min,status) VALUES('进行中',?,60,'doing')", (self.worker,))
        with patch.object(time, 'time', return_value=now):
            p = self.c.post('/api/schedules/apply', json={'dry_run': True}, headers=self.admin).get_json()
            self.assertTrue(p['dry_run'])
            self.assertGreaterEqual(p['preview_total'], 1)
            self.assertEqual(p['started_kept'], 1)
            row = next(x for x in p['preview'] if x['id'] == tid)
            self.assertIn('from_owner', row)
            self.assertIsNone(store.row('SELECT planned_start FROM tasks WHERE id=?', (tid,))['planned_start'])
            self.assertEqual(self.c.post('/api/schedules/apply', json={'dry_run': True}, headers=self.member).status_code, 403)
            done = self.c.post('/api/schedules/apply', json={}, headers=self.admin).get_json()
        self.assertEqual(done['scheduled'], 1)
        self.assertEqual(store.row('SELECT planned_start FROM tasks WHERE id=?', (tid,))['planned_start'], ts('2026-11-16 10:00'))


class StudioProxyScopeTests(unittest.TestCase):
    def test_new_entries_are_proxied_and_nothing_wider(self):
        sys.path.insert(0, str(ROOT / 'client'))
        import agent_studio
        post = agent_studio.Studio.HUB_POST
        for path in ['/api/tasks', '/api/schedules/apply', '/api/admin/replan', '/api/admin/dispatch', '/api/admin/recover']:
            self.assertTrue(post.fullmatch(path), path)
        for path in ['/api/tasks/1/assign', '/api/admin/plan', '/api/admin/reset', '/api/schedules']:
            self.assertFalse(post.fullmatch(path), path)


if __name__ == '__main__':
    unittest.main()
