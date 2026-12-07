"""第 18 步：成员的今日计划与日报草稿。

今日计划的排序符合依赖关系和截止时间，生成时不调用模型；日报草稿在模型失败时用模板、不会自动发出、
别人（包括负责人）看不到；没有活动不生成；定时生成不重复；每人每天最多 2 次。
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]
import admin  # noqa: E402
import app  # noqa: E402
import daily  # noqa: E402
import store  # noqa: E402

NOW = 1_800_000_000.0
H = 3600


def cand(key, **kw):
    c = {'key': key, 'title': key, 'project': '项目', 'due': None, 'blocking': 0, 'urgency': 2, 'doing': False, 'priority': 5,
         'ready': True, 'label': '待开始'}
    c.update(kw)
    return c


class RankTests(unittest.TestCase):
    def test_dependencies_and_deadlines(self):
        out = daily.rank_plan([cand('普通'), cand('解锁两个', blocking=2), cand('解锁一个', blocking=1),
                               cand('上游未完成', ready=False, blocking=5)], NOW)
        self.assertEqual([x['key'] for x in out], ['解锁两个', '解锁一个', '普通'], '依赖没完成的不列入；能解锁更多任务的先做')
        self.assertEqual(out[0]['reason'], '完成后 2 个任务可以开工')
        out = daily.rank_plan([cand('解锁', blocking=3), cand('明天截止', due=NOW + 20 * H), cand('逾期', due=NOW - H),
                               cand('下周截止', due=NOW + 100 * H)], NOW)
        self.assertEqual([x['key'] for x in out], ['逾期', '明天截止', '解锁'], '24 小时内截止优先，最多 3 项')
        self.assertEqual(out[0]['reason'], '已经逾期，先把它收尾')
        self.assertTrue(out[1]['reason'].startswith('距截止不到'))
        out = daily.rank_plan([cand('新任务'), cand('进行中', doing=True)], NOW)
        self.assertEqual([x['key'] for x in out], ['进行中', '新任务'], '同等条件下先收尾进行中的任务')
        self.assertEqual(daily.rank_plan([], NOW), [])


class DailyApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for target, name, value in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                                    (store, '_ready', False), (store, '_tenant_ready', set()),
                                    (admin, 'relay_call', lambda *a, **k: {})]:
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch('notify.deliver_time', lambda now, prefs: now)
        p.start()
        self.addCleanup(p.stop)
        self.hub = app.app.test_client()
        owner = self.account('owner18', '所有者')
        r = owner.post('/api/accounts/teams', json={'name': '日报团队', 'kind': 'dev'}).get_json()
        self.team, self.hdr = r['team_id'], {'Authorization': 'Bearer ' + r['token']}
        code = self.hub.post('/api/team/invitations', headers=self.hdr, json={'label': '成员'}).get_json()['code']
        joined = self.account('member18', '成员甲').post('/api/accounts/join', json={'code': code}).get_json()
        self.mhdr = {'Authorization': 'Bearer ' + joined['token']}
        self.mid = self.hub.get('/api/overview', headers=self.mhdr).get_json()['me']['id']

    def account(self, username, name):
        c = app.app.test_client()
        r = c.post('/api/accounts/register', json={'username': username, 'name': name, 'password': 'test-password-long', 'agree': True})
        self.assertEqual(r.status_code, 200, r.get_json())
        return c

    def scoped(self):
        return store.team_scope(self.team)

    def add_task(self, status='todo', deps='[]', finished=None):
        with self.scoped(), store.project_scope('default'):
            return store.run("INSERT INTO tasks(title,assignee,status,est_min,deps,finished_at,created_at) VALUES(?,?,?,?,?,?,?)",
                             ('登录接口', self.mid, status, 30, deps, finished, time.time() - H))

    def member(self):
        return {'id': self.mid, 'name': '成员甲', 'role': 'member'}

    def test_plan_has_no_model_calls_and_runs_once(self):
        up = self.add_task('todo')
        self.add_task('todo', deps=json.dumps([up]))

        def boom(*a, **k):
            raise AssertionError('今日计划不应调用模型')
        import llm
        now = time.time()
        with self.scoped(), patch.object(llm, 'chat', boom), patch.object(daily, '_reached', lambda at, t: True), \
                patch.object(daily, '_local', lambda n, m: __import__('datetime').datetime(2026, 12, 7, 9, 0)):
            daily.tick(now)
            daily.tick(now)
        with self.scoped(), store.project_scope('default'):
            plans = store.rows("SELECT * FROM daily_plans WHERE member_id=?", (self.mid,))
            notes = store.rows("SELECT * FROM notifications WHERE member_id=? AND type='daily_plan'", (self.mid,))
        self.assertEqual((len(plans), len(notes)), (1, 1), '定时生成不重复')
        items = json.loads(plans[0]['items'])
        self.assertEqual(len(items), 1, '依赖未完成的下游任务不列入')
        self.assertEqual(items[0]['reason'], '完成后 1 个任务可以开工')
        with patch.object(daily, '_local', lambda n, m: __import__('datetime').datetime(2026, 12, 7, 9, 0)):   # 与生成时同一天
            todo = self.hub.get('/api/me/todo', headers=self.mhdr).get_json()
        self.assertEqual(len(todo['plan']['items']), 1, '显示在我的待办顶部')

    def test_report_template_private_never_auto_sent(self):
        self.add_task('done', finished=time.time())
        import llm
        with self.scoped(), patch.object(llm, 'chat', side_effect=RuntimeError('down')):
            rid = daily.generate_report(self.mid, time.time())
        self.assertTrue(rid)
        with self.scoped(), store.project_scope('default'):
            r = store.row("SELECT * FROM daily_reports WHERE id=?", (rid,))
            self.assertEqual(store.rows("SELECT * FROM messages WHERE kind='chat'"), [], '草稿绝不自动发出')
        self.assertEqual((r['source'], r['state']), ('template', 'draft'))
        self.assertIn('完成：1 个任务', r['text'])
        self.assertEqual(self.hub.get(f'/api/me/daily/reports/{rid}', headers=self.hdr).status_code, 404, '负责人也看不到别人的草稿')
        self.assertEqual(self.hub.post(f'/api/me/daily/reports/{rid}/send', headers=self.hdr, json={}).status_code, 404)
        mine = self.hub.get(f'/api/me/daily/reports/{rid}', headers=self.mhdr).get_json()
        self.assertTrue(mine['ok'])
        sent = self.hub.post(f'/api/me/daily/reports/{rid}/send', headers=self.mhdr, json={'text': '今天完成登录接口'})
        self.assertEqual(sent.status_code, 200, sent.get_json())
        with self.scoped(), store.project_scope('default'):
            self.assertEqual([m['text'] for m in store.rows("SELECT text FROM messages WHERE kind='chat'")], ['今天完成登录接口'])

    def test_no_activity_no_draft_and_daily_cap(self):
        with self.scoped():
            self.assertIsNone(daily.generate_report(self.mid, time.time()), '没有活动不生成')
        self.assertEqual(self.hub.post('/api/me/daily/reports/generate', headers=self.mhdr, json={}).status_code, 409)
        self.add_task('done', finished=time.time())
        import llm
        calls = []
        with patch.object(llm, 'chat', lambda *a, **k: calls.append(llm.USAGE_TAG.get()) or '今天完成 1 个任务。明天计划：（请补充）'):
            codes = [self.hub.post('/api/me/daily/reports/generate', headers=self.mhdr, json={}).status_code for _ in range(3)]
        self.assertEqual(codes, [200, 200, 429], '每人每天最多生成 2 次')
        self.assertEqual(calls, ['daily', 'daily'], '用量标记为日报')

    def test_settings_are_personal(self):
        r = self.hub.post('/api/me/daily/settings', headers=self.mhdr, json={'plan': {'at': '09:15'}, 'report': {'on': False}}).get_json()
        self.assertEqual((r['settings']['plan']['at'], r['settings']['report']['on']), ('09:15', False))
        self.assertEqual(self.hub.get('/api/me/daily/settings', headers=self.hdr).get_json()['settings']['plan']['at'], '08:30')
        self.assertEqual(self.hub.post('/api/me/daily/settings', headers=self.mhdr, json={'plan': {'at': '25:00'}}).status_code, 400)


if __name__ == '__main__':
    unittest.main()
