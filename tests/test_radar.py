"""第 13 步：负责人项目雷达。

每条规则用合成数据构造触发与不触发两种场景；阈值修改后立即生效；普通成员看不到雷达也拿不到团队风险数据；
评估过程不调用模型；雷达与通知共用同一批信号。
"""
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
import proactive  # noqa: E402
import radar  # noqa: E402
import store  # noqa: E402

NOW = 1_800_000_000.0
H = 3600


def task(i, status='todo', est=60, deps=(), assignee=7, **kw):
    return {'id': i, 'title': f'任务{i}', 'assignee': assignee, 'status': status, 'est_min': est, 'progress': kw.get('progress', 0),
            'priority': 5, 'deps': list(deps), 'started_at': kw.get('started'), 'finished_at': kw.get('finished'),
            'blocked_at': kw.get('blocked_at'), 'created_at': kw.get('created', NOW - 10 * H)}


def snap(tasks=(), **kw):
    s = {'team': 't' * 32, 'project': 'default', 'now': NOW, 'settings': {**proactive.DEFAULTS, **kw.pop('conf', {})},
         'tasks': list(tasks), 'project_conf': {'deadline_ts': None, 'timed': False}, 'status_events': [], 'contracts': [],
         'activity': {}, 'online': set(), 'members': [{'id': 7, 'name': '成员甲', 'role': 'member', 'created_at': NOW - 30 * 86400}]}
    s.update(kw)
    return s


def types(out):
    return [(s.type, s.subject['id']) for s in out]


class RuleTests(unittest.TestCase):
    def test_deadline_risk(self):
        chain = [task(1, est=120), task(2, est=120, deps=[1])]
        late = snap(chain, project_conf={'deadline_ts': NOW + 3 * H, 'timed': False})
        out = radar.deadline_risk(late)
        self.assertEqual(types(out), [('deadline_risk', 'default')])
        self.assertEqual(out[0].audience, ['owner', 'admin', 'org_owner'])   # 第 19 步：项目整体延期属于组织级信号（团队不在组织里时不投递）
        self.assertEqual([a['name'] for a in out[0].suggested_actions], ['reschedule', 'reassign'])
        self.assertEqual(out[0].evidence['chain'], [1, 2])
        self.assertEqual(radar.deadline_risk(snap(chain, project_conf={'deadline_ts': NOW + 5 * H})), [], '来得及不提醒')
        self.assertEqual(radar.deadline_risk(snap(chain)), [], '没有截止日期不评估')
        self.assertEqual(radar.deadline_risk(snap(chain, project_conf={'deadline_ts': NOW + 4 * H})), [], '恰好来得及不提醒')

    def test_blocked_chain(self):
        ups = task(1, 'blocked', blocked_at=NOW - H)
        two = [ups, task(2, deps=[1], created=NOW - H), task(3, deps=[1], created=NOW - H)]
        self.assertEqual(types(radar.blocked_chain(snap(two))), [('blocked_chain', 1)])
        self.assertEqual(radar.blocked_chain(snap(two[:2])), [], '只卡住 1 个且未超时不提醒')
        plan = [task(1, 'todo'), task(2, deps=[1], created=NOW - H), task(3, deps=[1], created=NOW - H)]
        self.assertEqual(radar.blocked_chain(snap(plan)), [], '计划初期正常排队不提醒')
        old = [task(1, 'doing', started=NOW - 30 * H), task(2, deps=[1], created=NOW - 25 * H)]
        self.assertEqual(types(radar.blocked_chain(snap(old))), [('blocked_chain', 1)], '下游等待超过 24 小时')
        other = [task(1, 'doing'), task(4, 'doing'), task(2, deps=[1, 4], created=NOW - 25 * H)]
        self.assertEqual(radar.blocked_chain(snap(other)), [], '还有其他上游未交付时不归咎于这一个')
        self.assertEqual(radar.blocked_chain(snap(old, conf={'blocked_hours': 48})), [], '阈值来自团队设置')

    def test_contract_unconfirmed(self):
        c = {'id': 5, 'task_id': 1, 'title': '接口字段', 'state': 'proposed', 'created': NOW - 13 * H}
        out = radar.contract_unconfirmed(snap([task(1)], contracts=[c]))
        self.assertEqual(types(out), [('contract_unconfirmed', 5)])
        self.assertEqual([a['name'] for a in out[0].suggested_actions], ['remind_owner', 'create_contract_review'])
        self.assertEqual(radar.contract_unconfirmed(snap([task(1)], contracts=[{**c, 'created': NOW - 11 * H}])), [])
        self.assertEqual(radar.contract_unconfirmed(snap([task(1)], contracts=[{**c, 'state': 'agreed'}])), [])

    def test_no_device(self):
        ready = [task(1, created=NOW - H)]
        out = radar.no_device(snap(ready))
        self.assertEqual(types(out), [('no_device', 7)])
        self.assertEqual([a['name'] for a in out[0].suggested_actions], ['remind_owner', 'reassign'])
        self.assertEqual(radar.no_device(snap(ready, online={7})), [], '有在线设备不提醒')
        self.assertEqual(radar.no_device(snap([task(1, created=NOW - 600)])), [], '刚可以执行不提醒')
        self.assertEqual(radar.no_device(snap([task(0, 'doing'), task(1, deps=[0], created=NOW - H)]))[0].evidence['tasks'], [0],
                         '上游未交付的任务不算可执行')

    def test_review_backlog(self):
        waiting = [task(1, 'review', finished=NOW - 25 * H)]
        out = radar.review_backlog(snap(waiting))
        self.assertEqual(types(out), [('review_backlog', 1)])
        self.assertEqual(out[0].suggested_actions, [{'name': 'open_review', 'args': {'task_id': 1}}])
        self.assertEqual(radar.review_backlog(snap([task(1, 'review', finished=NOW - 2 * H)])), [])
        ev = [{'task_id': 2, 'kind': k, 'ts': NOW - 9 * H + i} for i, k in enumerate(['doing', 'review', 'doing', 'review', 'doing'])]
        out = radar.review_backlog(snap([task(2, 'doing')], status_events=ev))
        self.assertEqual((types(out), out[0].evidence['reworks']), ([('review_backlog', 2)], 2), '退回 2 次')
        self.assertEqual(radar.review_backlog(snap([task(2, 'doing')], status_events=ev[:3])), [], '只退回 1 次不提醒')

    def test_member_silent(self):
        doing = [task(1, 'doing', started=NOW - 5 * 86400)]
        out = radar.member_silent(snap(doing, activity={7: NOW - 3 * 86400}))
        self.assertEqual(types(out), [('member_silent', 7)])
        self.assertNotIn('未', out[0].evidence['headline'])
        for word in ('偷懒', '失职', '拖延'):
            self.assertNotIn(word, out[0].evidence['body'] + out[0].evidence['remind'], '文案中性')
        self.assertEqual(radar.member_silent(snap(doing, activity={7: NOW - 86400})), [], '近期有发言不提醒')
        self.assertEqual(radar.member_silent(snap([task(1, 'todo')], activity={})), [], '没有进行中的任务不提醒')

    def test_cost_anomaly(self):
        cost = {'spent': 85, 'total': 100, 'today': 0, 'week': 0, 'members_week': {}, 'tokendance': {}}
        self.assertEqual(types(radar.cost_anomaly(snap(cost=cost))), [('cost_anomaly', 'budget')])
        self.assertEqual(radar.cost_anomaly(snap(cost={**cost, 'spent': 70})), [])
        self.assertEqual(radar.cost_anomaly(snap()), [], '项目快照不评估团队级规则')
        daily = {**cost, 'spent': 0, 'today': 9}
        self.assertEqual(types(radar.cost_anomaly(snap(cost=daily, conf={'daily_budget_cny': 10}))), [('cost_anomaly', 'daily')])
        self.assertEqual(radar.cost_anomaly(snap(cost=daily)), [], '没设每日预算不评估')
        heavy = {**cost, 'spent': 0, 'members_week': {1: 2.0, 2: 2.0, 3: 2.5, 4: 9.0}}
        self.assertEqual(types(radar.cost_anomaly(snap(cost=heavy))), [('cost_anomaly', 'member:4')])
        self.assertEqual(radar.cost_anomaly(snap(cost={**heavy, 'members_week': {1: 2.0, 2: 2.0, 3: 5.0}})), [])
        self.assertEqual(types(radar.cost_anomaly(snap(cost={**cost, 'spent': 0, 'tokendance': {'error': True}}))),
                         [('cost_anomaly', 'tokendance')])
        self.assertEqual(types(radar.cost_anomaly(snap(cost={**cost, 'spent': 0, 'tokendance': {'balance': 3}}))),
                         [('cost_anomaly', 'tokendance')])
        self.assertEqual(radar.cost_anomaly(snap(cost={**cost, 'spent': 0, 'tokendance': {'balance': 30}})), [])
        self.assertTrue(all(a == [{'name': 'open_topup', 'args': {}}] for a in
                            [s.suggested_actions for s in radar.cost_anomaly(snap(cost=heavy))]))

    def test_deadline_near(self):
        chain = [task(1, est=10)]
        timed = lambda left: snap(chain, project_conf={'deadline_ts': NOW + left, 'timed': True})
        self.assertEqual([s.evidence['mark'] for s in radar.deadline_near(timed(70 * H))], [72])
        self.assertEqual([s.evidence['mark'] for s in radar.deadline_near(timed(20 * H))], [24])
        self.assertEqual([s.severity for s in radar.deadline_near(timed(5 * H))], ['high'])
        self.assertEqual(radar.deadline_near(timed(80 * H)), [], '离截止还远')
        self.assertEqual(radar.deadline_near(snap(chain, project_conf={'deadline_ts': NOW + 5 * H, 'timed': False})), [], '非限时项目')
        self.assertEqual(radar.deadline_near(snap([task(1, 'done')], project_conf={'deadline_ts': NOW + 5 * H, 'timed': True})), [],
                         '关键任务都完成了')


class RadarApiTests(unittest.TestCase):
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
        owner = self.account('owner13', '所有者')
        r = owner.post('/api/accounts/teams', json={'name': '雷达团队', 'kind': 'dev'}).get_json()
        self.team, self.hdr = r['team_id'], {'Authorization': 'Bearer ' + r['token']}
        code = self.hub.post('/api/team/invitations', headers=self.hdr, json={'label': '成员'}).get_json()['code']
        joined = self.account('member13', '成员甲').post('/api/accounts/join', json={'code': code}).get_json()
        self.mhdr = {'Authorization': 'Bearer ' + joined['token']}
        self.mid = self.hub.get('/api/overview', headers=self.mhdr).get_json()['me']['id']

    def account(self, username, name):
        c = app.app.test_client()
        r = c.post('/api/accounts/register', json={'username': username, 'name': name, 'password': 'test-password-long', 'agree': True})
        self.assertEqual(r.status_code, 200, r.get_json())
        return c

    def review_task(self, hours):
        with store.team_scope(self.team), store.project_scope('default'):
            return store.run("INSERT INTO tasks(title,assignee,status,est_min,deps,started_at,finished_at,created_at) VALUES(?,?,?,?,?,?,?,?)",
                             ('待审成果', self.mid, 'review', 10, '[]', time.time() - hours * H - 60, time.time() - hours * H, time.time() - 99 * H))

    def test_radar_lists_top_risks_for_owner_only(self):
        self.review_task(30)
        proactive.evaluate_team(self.team)
        r = self.hub.get('/api/radar', headers=self.hdr).get_json()
        self.assertTrue(r['ok'], r)
        mine = [x for x in r['items'] if x['type'] == 'review_backlog']
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]['action']['name'], 'open_review')
        self.assertTrue(mine[0]['notification'], '雷达与通知共用同一条信号')
        with store.team_scope(self.team), store.project_scope('default'):
            sig = store.row("SELECT id FROM signals WHERE type='review_backlog'")['id']
        self.assertEqual(mine[0]['signal'], sig)
        self.assertLessEqual(len(r['items']), 3)
        m = self.hub.get('/api/radar', headers=self.mhdr)
        self.assertEqual(m.status_code, 403, '普通成员拿不到团队风险数据')
        self.assertNotIn('items', m.get_json())
        self.assertEqual(self.hub.get('/api/proactive/settings', headers=self.mhdr).status_code, 403)
        self.assertEqual(self.hub.post('/api/proactive/settings', headers=self.mhdr, json={'review_hours': 1}).status_code, 403)

    def test_threshold_change_takes_effect_immediately(self):
        self.review_task(10)
        proactive.evaluate_team(self.team)
        types_now = lambda: [x['type'] for x in self.hub.get('/api/radar', headers=self.hdr).get_json()['items']]
        self.assertNotIn('review_backlog', types_now())
        r = self.hub.post('/api/proactive/settings', headers=self.hdr, json={'review_hours': 6})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertIn('review_backlog', types_now(), '保存阈值后立即重新评估')
        self.assertEqual(self.hub.post('/api/proactive/settings', headers=self.hdr, json={'review_hours': 0}).status_code, 400)
        self.assertEqual(self.hub.post('/api/proactive/settings', headers=self.hdr, json={'nope': 1}).status_code, 400)
        self.hub.post('/api/proactive/settings', headers=self.hdr, json={'review_hours': 48})
        self.assertNotIn('review_backlog', types_now(), '调高阈值后风险收尾')

    def test_empty_radar_and_no_model_calls(self):
        def boom(*a, **k):
            raise AssertionError('雷达评估不应访问网络或调用模型')
        import llm
        with patch('urllib.request.urlopen', boom), patch.object(admin, 'relay_call', boom), \
             patch.object(llm, 'chat', boom, create=True), patch.object(llm, 'stream', boom, create=True):
            proactive.evaluate_team(self.team)
            r = self.hub.get('/api/radar', headers=self.hdr).get_json()
        self.assertEqual((r['items'], r['total']), ([], 0))


if __name__ == '__main__':
    unittest.main()
