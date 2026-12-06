"""第 11 步：通知中心与提醒偏好。

信号 → 通知 → 铃铛端到端；免打扰延后送达；超过每日上限进入汇总；关闭某类后不再产生；
成员之间互不可见（404）；成员只能调低团队默认值；桌面待办窗读取同一未读数。
"""
import datetime as dt
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared'), str(ROOT / 'client')]
import admin  # noqa: E402
import app  # noqa: E402
import notify  # noqa: E402
import proactive  # noqa: E402
import store  # noqa: E402

SH = ZoneInfo('Asia/Shanghai')


def at(h, m=0, day=1):
    return dt.datetime(2026, 12, day, h, m, tzinfo=SH).timestamp()


class QuietHoursTests(unittest.TestCase):
    def test_deliver_time(self):
        prefs = {'tz': 'Asia/Shanghai', 'quiet': [{'start': '23:00', 'end': '08:00'}]}
        self.assertEqual(notify.deliver_time(at(12), prefs), at(12), '白天立即送达')
        self.assertEqual(notify.deliver_time(at(23, 30), prefs), at(8, 0, 2), '夜间延后到次日 08:00')
        self.assertEqual(notify.deliver_time(at(7, 59), prefs), at(8), '清晨延后到当天 08:00')
        self.assertEqual(notify.deliver_time(at(8), prefs), at(8), '恰好 08:00 不再延后')
        both = {'tz': 'Asia/Shanghai', 'quiet': [{'start': '23:00', 'end': '08:00'}, {'start': '07:30', 'end': '09:00'}]}
        self.assertEqual(notify.deliver_time(at(23, 30), both), at(9, 0, 2), '团队与成员时段取并集')
        self.assertEqual(notify.deliver_time(at(12), {'tz': 'Asia/Shanghai', 'quiet': []}), at(12))


class NotifyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for target, name, value in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                                    (store, '_ready', False), (store, '_tenant_ready', set()),
                                    (admin, 'relay_call', lambda *a, **k: {})]:
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        # 只保留第 10 步的两条规则，后续步骤新增的规则由各自的测试覆盖
        p = patch.dict(proactive.RULES, {k: proactive.RULES[k] for k in ('task_overdue', 'upstream_delivered')}, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.hub = app.app.test_client()
        owner = self.account('owner11', '所有者')
        r = owner.post('/api/accounts/teams', json={'name': '提醒团队', 'kind': 'dev'}).get_json()
        self.team, self.hdr = r['team_id'], {'Authorization': 'Bearer ' + r['token']}
        self.mhdr, self.mid = self.join('member11a', '成员甲')
        self.bhdr, self.bid = self.join('member11b', '成员乙')
        # 白天：不受默认免打扰影响
        self.now = at(14)

    def account(self, username, name):
        c = app.app.test_client()
        r = c.post('/api/accounts/register', json={'username': username, 'name': name, 'password': 'test-password-long', 'agree': True})
        self.assertEqual(r.status_code, 200, r.get_json())
        return c

    def join(self, username, name):
        code = self.hub.post('/api/team/invitations', headers=self.hdr, json={'label': name}).get_json()['code']
        joined = self.account(username, name).post('/api/accounts/join', json={'code': code}).get_json()
        hdr = {'Authorization': 'Bearer ' + joined['token']}
        me = self.hub.get('/api/overview', headers=hdr).get_json()['me']
        return hdr, me['id']

    def tasks(self, member, n=1, kind='upstream'):
        with store.team_scope(self.team), store.project_scope('default'):
            ids = []
            for i in range(n):
                up = store.run("INSERT INTO tasks(title,assignee,status,est_min,deps,created_at,finished_at) VALUES(?,?,?,?,?,?,?)",
                               (f'上游{i}', member, 'done', 10, '[]', self.now - 999, self.now - 60))
                if kind == 'upstream':
                    ids.append(store.run("INSERT INTO tasks(title,assignee,status,est_min,deps,created_at) VALUES(?,?,?,?,?,?)",
                                         (f'下游{i}', member, 'todo', 10, f'[{up}]', self.now - 999)))
                else:
                    ids.append(store.run("INSERT INTO tasks(title,assignee,status,est_min,deps,started_at,created_at) VALUES(?,?,?,?,?,?,?)",
                                         (f'超时{i}', member, 'doing', 10, '[]', self.now - 7200, self.now - 9999)))
            return ids

    def evaluate(self, now=None):
        return proactive.evaluate_team(self.team, now=now or self.now)

    def listing(self, hdr, **q):
        with patch('time.time', return_value=self.now + 1):
            return self.hub.get('/api/notifications', headers=hdr, query_string=q).get_json()

    def test_signal_reaches_bell_end_to_end(self):
        self.tasks(self.mid)
        self.evaluate()
        r = self.listing(self.mhdr)
        self.assertEqual(r['unread'], 1)
        n = r['items'][0]
        self.assertEqual((n['type'], n['title'], n['read']), ('upstream_delivered', '可以开工：下游0', False))
        self.assertIn('#task-', n['link'])
        self.assertEqual(self.listing(self.bhdr)['items'], [], '其他成员看不到')
        # 合并：同类再来两条 → 一条“3 个任务可以开工”
        self.tasks(self.mid, 2)
        self.evaluate(self.now + 60)
        r = self.listing(self.mhdr)
        self.assertEqual(len(r['items']), 1)
        self.assertEqual((r['items'][0]['count'], r['items'][0]['title']), (3, '3 个任务可以开工'))
        # 已读、全部已读、未读数接口
        with patch('time.time', return_value=self.now + 1):
            self.assertEqual(self.hub.post(f"/api/notifications/{n['id']}/read", headers=self.mhdr).get_json()['unread'], 0)
            self.assertEqual(self.hub.get('/api/notifications/unread', headers=self.mhdr).get_json()['unread'], 0)

    def test_other_member_gets_404(self):
        self.tasks(self.mid)
        self.evaluate()
        nid = self.listing(self.mhdr)['items'][0]['id']
        for action in ('read', 'dismiss', 'mute'):
            r = self.hub.post(f'/api/notifications/{nid}/{action}', headers=self.bhdr, json={})
            self.assertEqual(r.status_code, 404, action)
        self.assertEqual(self.listing(self.mhdr)['unread'], 1, '别人的操作没有生效')

    def test_quiet_hours_delay_delivery(self):
        self.now = at(23, 30)
        self.tasks(self.mid)
        self.evaluate()
        self.assertEqual(self.listing(self.mhdr)['items'], [], '免打扰时段内不送达')
        self.now = at(8, 1, 2)
        items = self.listing(self.mhdr)['items']
        self.assertEqual(len(items), 1, '时段结束后送达')
        self.assertEqual(items[0]['deliver_at'], at(8, 0, 2))
        self.assertEqual(items[0]['channel_status']['site'], 'delayed')

    def test_daily_limit_goes_to_digest(self):
        self.assertEqual(self.hub.post('/api/notify/team-prefs', headers=self.hdr, json={'daily_limit': 1}).status_code, 200)
        self.tasks(self.mid, kind='overdue')
        self.evaluate()
        self.tasks(self.mid)
        self.evaluate(self.now + 60)
        with store.team_scope(self.team), store.project_scope('default'):
            rows = store.rows('SELECT type,digest,n_items,deliver_at FROM notifications WHERE member_id=? ORDER BY id', (self.mid,))
        self.assertEqual([(r['type'], r['digest']) for r in rows], [('task_overdue', 0), ('digest', 1)], '超出上限的提醒进入每日汇总')
        self.assertGreater(rows[1]['deliver_at'], self.now, '汇总次日送达')

    def test_mute_type_stops_new_notifications(self):
        self.tasks(self.mid)
        self.evaluate()
        nid = self.listing(self.mhdr)['items'][0]['id']
        with patch('time.time', return_value=self.now + 1):
            self.assertEqual(self.hub.post(f'/api/notifications/{nid}/mute', headers=self.mhdr, json={}).status_code, 200)
        self.tasks(self.mid)
        self.evaluate(self.now + 60)
        self.assertEqual(self.listing(self.mhdr)['items'], [], '关闭的提醒类型不再产生通知')
        prefs = self.hub.get('/api/notify/prefs', headers=self.mhdr).get_json()
        self.assertFalse(prefs['effective']['types']['upstream_delivered'])

    def test_member_can_only_lower_team_defaults(self):
        self.hub.post('/api/notify/team-prefs', headers=self.hdr, json={'daily_limit': 5, 'types': {'task_overdue': False}})
        r = self.hub.post('/api/notify/prefs', headers=self.mhdr, json={'daily_limit': 8})
        self.assertEqual(r.status_code, 400)
        r = self.hub.post('/api/notify/prefs', headers=self.mhdr, json={'types': {'task_overdue': True}})
        self.assertEqual(r.status_code, 400)
        r = self.hub.post('/api/notify/prefs', headers=self.mhdr, json={'daily_limit': 3, 'channels': {'desktop': False}}).get_json()
        self.assertEqual((r['effective']['daily_limit'], r['effective']['channels']['desktop']), (3, False))
        self.assertEqual(self.hub.post('/api/notify/team-prefs', headers=self.mhdr, json={'daily_limit': 50}).status_code, 403)
        self.assertEqual(self.hub.post('/api/notify/prefs', headers=self.mhdr, json={'quiet': {'start': '25:00', 'end': '08:00'}}).status_code, 400)

    def test_snooze(self):
        self.tasks(self.mid)
        self.evaluate()
        nid = self.listing(self.mhdr)['items'][0]['id']
        with patch('time.time', return_value=self.now + 1):
            self.assertEqual(self.hub.post(f'/api/notifications/{nid}/snooze', headers=self.mhdr, json={'for': '1h'}).status_code, 200)
            self.assertEqual(self.hub.post(f'/api/notifications/{nid}/snooze', headers=self.mhdr, json={'for': 'later'}).status_code, 400)
        self.assertEqual(self.listing(self.mhdr)['items'], [])
        self.now += 3700
        self.assertEqual(len(self.listing(self.mhdr)['items']), 1, '1 小时后重新出现')


class StudioReminderTests(unittest.TestCase):
    def test_notice_rows_and_proxy_allowlist(self):
        import agent_studio
        rows = agent_studio.notice_items([{'id': 5, 'title': '任务超时：甲', 'body': '已进行 60 分钟', 'severity': 'high', 'count': 1,
                                           'link': '/app?project=default#task-3', 'deliver_at': 1.0}, {'bad': 1}])
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]['kind'], rows[0]['urgency'], rows[0]['link']), ('notice', 3, '/app?project=default#task-3'))
        self.assertEqual(agent_studio.notice_items([{'id': 1, 'link': 'https://evil.example/x'}])[0]['link'], '', '只打开本站相对链接')
        S = agent_studio.Studio
        self.assertTrue(S.HUB_GET.fullmatch('/api/notifications?unread=1&size=10'))
        self.assertTrue(S.HUB_GET.fullmatch('/api/notifications/unread'))
        self.assertTrue(S.HUB_POST.fullmatch('/api/notifications/5/read'))
        self.assertTrue(S.HUB_POST.fullmatch('/api/notifications/read-all'))
        self.assertFalse(S.HUB_POST.fullmatch('/api/notifications/5/delete'))


if __name__ == '__main__':
    unittest.main()
