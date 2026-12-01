"""Calendar import, persistent planning and Agent eligibility regressions."""
from datetime import datetime
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT / 'shared'), str(ROOT)]
import app
import paper_work
import planner
import scheduling
import store


def ts(value):
    return datetime.fromisoformat(value).replace(tzinfo=scheduling.TZ).timestamp()


def rule(day, start, end, kind='free'):
    return dict(day=day, start=start, end=end, kind=kind)


def calendar(*rules, default=False):
    return dict(default_available=default, rules=list(rules))


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, value in [('STORAGE', tmp.name), ('DB_PATH', str(Path(tmp.name)/'hub.sqlite3')),
                            ('_ready', False), ('_tenant_ready', set())]:
            p = patch.object(store, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.client = app.app.test_client()
        self.owner = store.run("INSERT INTO members(name,role,token) VALUES('负责人','admin','owner')")
        self.worker = store.run("INSERT INTO members(name,role,token) VALUES('队员','member','worker')")
        self.admin = {'Authorization':'Bearer owner'}
        self.member = {'Authorization':'Bearer worker'}
        store.set_cfg('brief', '日程排期项目')
        store.set_cfg('relay_url', 'https://example.invalid/v1')

    def test_windows_use_date_override_busy_and_dependencies(self):
        now, end = ts('2026-11-16 08:00'), ts('2026-11-16 14:00')
        monday = calendar(rule('mon','09:00','13:00'), rule('2026-11-16','10:00','14:00'),
                          rule('mon','11:00','12:00','busy'))
        self.assertEqual(scheduling.windows(monday, now, end), [
            (ts('2026-11-16 10:00'),ts('2026-11-16 11:00')),
            (ts('2026-11-16 12:00'),ts('2026-11-16 14:00'))])
        nodes = [dict(key=1, owners=[1], seconds=3600, deps=[]),
                 dict(key=2, owners=[1,2], seconds=7200, deps=[1]),
                 dict(key=3, owners=[1], seconds=7200, deps=[2]),
                 dict(key=4, owners=[2], seconds=300, deps=[3])]
        result = scheduling.allocate(nodes, {1:monday}, now, end, [(1,ts('2026-11-16 13:00'),end)])
        self.assertEqual(result[1]['start'], ts('2026-11-16 10:00'))
        self.assertEqual(result[2]['owner'], 2)
        self.assertEqual(result[2]['start'], ts('2026-11-16 11:00'))
        self.assertEqual(result[3]['issue'], '截止前没有连续可用时段')
        self.assertEqual(result[4]['issue'], '上游任务尚未排进日程')

    def test_import_confirmation_and_member_permissions(self):
        path = f'/api/schedules?member={self.worker}'
        self.assertEqual(self.client.get(f'/api/schedules?member={self.owner}', headers=self.member).status_code, 403)
        payload = calendar(rule('mon','09:00','10:00'))
        response = json.dumps(dict(payload, notes=['请核对']))
        with (
            patch.object(scheduling.jobs, 'start', side_effect=lambda _, fn, *args: fn(*args)),
            patch.object(scheduling.llm, 'chat', return_value=response) as model,
        ):
            r = self.client.post(f'/api/schedules/import?member={self.worker}', headers=self.admin,
                                 data={'text':'每周一九点到十点有空','reference':'2026-11-16'})
            self.assertTrue(r.json['ok'])
            self.assertIn('每周一', model.call_args.args[0][1]['content'])
            self.assertIsNone(self.client.get('/api/schedules', headers=self.member).json['draft'])
            draft = self.client.get(path, headers=self.admin).json['draft']
            self.assertEqual(draft['result']['rules'], payload['rules'])
            self.assertEqual(scheduling.calendars(), {})
            self.assertTrue(self.client.post(path, headers=self.admin, json=payload).json['ok'])
            self.assertEqual(scheduling.calendars()[self.worker], payload)
            self.assertEqual(self.client.post(path, headers=self.admin, json=dict(payload, expected=None)).status_code, 409)
            self.assertTrue(self.client.post('/api/schedules/settings', headers=self.admin, json={'model':'vision-model'}).json['ok'])
            r = self.client.post('/api/schedules/import', headers=self.member,
                                 data={'image':(BytesIO(b'\x89PNG\r\n\x1a\nfixture'), 'schedule.png')})
            self.assertTrue(r.json['ok'])
            self.assertEqual(model.call_args.kwargs['model'], 'vision-model')
            self.assertIn('data:image/png;base64,', model.call_args.args[0][1]['content'][1]['image_url']['url'])

    def test_development_planner_respects_calendar_and_agent_waits(self):
        now = ts('2026-11-16 08:00')
        store.set_cfg('deadline_ts', ts('2026-11-16 14:00'))
        self.client.post('/api/schedules', headers=self.member, json=calendar(rule('mon','10:00','12:00')))
        with patch.object(time, 'time', return_value=now):
            members, messages = planner.build_prompt()
            self.assertIn('已确认成员日程', messages[1]['content'])
            result = planner.apply_plan({'tasks':[
                dict(key='a', title='第一项', assignee='队员', est_min=60),
                dict(key='b', title='第二项', assignee='队员', est_min=60, deps=['a']),
                dict(key='c', title='太长', assignee='队员', est_min=180, deps=['b'])
            ]}, members)
            self.assertEqual((result['scheduled'], result['conflict_count']), (2, 1))
            rows = store.rows('SELECT * FROM tasks ORDER BY id')
            first, second, conflict = rows
            self.assertEqual(first['assignee'], self.worker)
            self.assertEqual(first['planned_start'], ts('2026-11-16 10:00'))
            self.assertEqual(second['planned_start'], first['planned_end'])
            self.assertIn('没有连续可用时段', conflict['schedule_issue'])
            self.assertIsNone(self.client.get('/api/tasks/next', headers=self.member).json['task'])
            self.assertEqual(self.client.post(f"/api/tasks/{first['id']}/start", headers=self.member, json={}).status_code, 409)
        with patch.object(time, 'time', return_value=first['planned_start'] + 60):
            self.assertEqual(self.client.get('/api/tasks/next', headers=self.member).json['task']['id'], first['id'])
            self.assertEqual(self.client.post(f"/api/tasks/{first['id']}/start", headers=self.member, json={}).status_code, 200)

    def test_research_persists_human_and_section_windows(self):
        now = ts('2026-11-16 08:00')
        self.client.post('/api/schedules', headers=self.member, json=calendar(rule('mon','10:00','18:00')))
        pid = store.run("INSERT INTO papers(title,status,deadline_ts) VALUES('科研','active',?)", (ts('2026-11-16 20:00'),))
        sid = store.run("INSERT INTO paper_sections(paper_id,title,owner,target_words) VALUES(?,'章节',?,600)", (pid,self.worker))
        hid = store.run("INSERT INTO human_tasks(title,assignee) VALUES('实验',?)", (self.worker,))
        with store.tx() as db:
            paper_work.insert_link(db, 'human', hid, self.owner, pid, 'human', 1, sections=[sid])
        with patch.object(time, 'time', return_value=now):
            plan = paper_work.reschedule(pid, self.owner)
        self.assertTrue(plan['uses_calendar'])
        self.assertTrue(plan['feasible'])
        h = store.row('SELECT planned_start,planned_end FROM human_tasks WHERE id=?', (hid,))
        self.assertEqual(h['planned_start'], ts('2026-11-16 10:00'))
        s = store.row('SELECT planned_start,planned_end FROM paper_sections WHERE id=?', (sid,))
        self.assertEqual(s['planned_start'], h['planned_end'])

    def test_same_team_projects_reserve_the_same_members_time(self):
        now = ts('2026-11-16 08:00')
        deadline = ts('2026-11-16 15:00')
        store.set_cfg('deadline_ts', deadline)
        self.assertTrue(self.client.post('/api/schedules', headers=self.member, json=calendar(rule('mon','10:00','13:00'))).json['ok'])
        pid = self.client.post('/api/projects', headers=self.admin, json={'name':'并行项目'}).json['project_id']
        store.run("INSERT INTO tasks(title,assignee,est_min) VALUES('第一个项目',?,60)", (self.worker,))
        with store.project_scope(pid):
            store.set_cfg('deadline_ts', deadline)
            store.run("INSERT INTO tasks(title,assignee,est_min) VALUES('第二个项目',?,60)", (self.worker,))
        with patch.object(time, 'time', return_value=now):
            self.assertEqual(self.client.post('/api/schedules/apply', json={}, headers=self.admin).json['scheduled'], 1)
            alt = {**self.admin, 'X-Project-ID':pid}
            self.assertEqual(self.client.post('/api/schedules/apply', json={}, headers=alt).json['scheduled'], 1)
        with store.project_scope(pid):
            self.assertEqual(store.row('SELECT planned_start FROM tasks')['planned_start'], ts('2026-11-16 11:00'))


if __name__ == '__main__':
    unittest.main()
