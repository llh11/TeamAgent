"""第 17 步：成员侧主动提醒。

每条规则有触发与不触发场景；成员 A 收不到成员 B 的提醒；模型失败时仍能看到未通过的验收项；
同一次退回只调用一次模型；Studio 的提醒行能打开对应任务；上游交付后标记 + 巡检在一个周期内送达。
"""
import inspect
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared'), str(ROOT / 'client')]
import admin  # noqa: E402
import app  # noqa: E402
import member_rules  # noqa: E402
import proactive  # noqa: E402
import store  # noqa: E402

NOW = 1_800_000_000.0
H = 3600


def task(i, status='todo', assignee=7, deps=(), **kw):
    t = {'id': i, 'title': f'任务{i}', 'assignee': assignee, 'status': status, 'est_min': 60, 'progress': 0, 'priority': 5,
         'deps': list(deps), 'started_at': None, 'finished_at': kw.pop('finished', None), 'blocked_at': None,
         'created_at': NOW - 10 * H, 'accept': '', 'detail': '', 'last_note': '', 'review_result': {}, 'contract_used': [], 'hard_deps': []}
    t.update(kw)
    return t


def snap(tasks=(), **kw):
    s = {'team': 't' * 32, 'project': 'default', 'now': NOW, 'settings': dict(proactive.DEFAULTS), 'tasks': list(tasks),
         'project_conf': {'deadline_ts': None, 'timed': False}, 'status_events': [], 'contracts': [], 'activity': {},
         'online': set(), 'members': [], 'changed_contracts': [], 'agreed_contracts': {}}
    s.update(kw)
    return s


def contract(**kw):
    c = {'id': 5, 'task_id': 1, 'title': '接口字段', 'body': '新内容', 'assumptions': '[]', 'version': 2, 'state': 'agreed',
         'updated': NOW - H, 'previous': {'title': '接口字段', 'body': '旧内容', 'assumptions': '[]'}}
    c.update(kw)
    return c


class RuleTests(unittest.TestCase):
    def test_contract_changed(self):
        tasks = [task(1, 'doing', assignee=1), task(2, deps=[1], assignee=7), task(3, assignee=8)]
        out = member_rules.contract_changed(snap(tasks, changed_contracts=[contract()]))
        self.assertEqual([(s.type, s.audience) for s in out], [('contract_changed', ['member:7'])])
        self.assertEqual(out[0].evidence['fields'], ['约定内容'])
        self.assertEqual(out[0].suggested_actions[0]['name'], 'open_contract_diff')
        old = contract(updated=NOW - 8 * 86400)
        self.assertEqual(member_rules.contract_changed(snap(tasks, changed_contracts=[old])), [], '超过 7 天不再提醒')
        done = [tasks[0], task(2, 'done', deps=[1])]
        self.assertEqual(member_rules.contract_changed(snap(done, changed_contracts=[contract()])), [], '已完成的任务不提醒')
        used = [task(1, 'doing', assignee=1), task(4, 'doing', assignee=9, contract_used=[{'contract': 5, 'version': 1}])]
        self.assertEqual([s.audience for s in member_rules.contract_changed(snap(used, changed_contracts=[contract()]))], [['member:9']],
                         '按旧版本开工的任务也提醒')

    def test_review_rejected(self):
        rr = {'verdict': 'rework', 'digest': 'abc', 'ts': NOW - 60, 'summary': '缺少错误处理',
              'checks': [{'criterion': '接口返回 400', 'verdict': 'fail', 'evidence': '返回 500'}, {'criterion': '有日志', 'verdict': 'pass'}]}
        out = member_rules.review_rejected(snap([task(1, 'doing', review_result=rr)]))
        self.assertEqual([(s.type, s.audience) for s in out], [('review_rejected', ['member:7'])])
        self.assertEqual([x['criterion'] for x in out[0].evidence['items']], ['接口返回 400'])
        self.assertEqual(out[0].suggested_actions[0]['name'], 'resubmit')
        self.assertEqual(member_rules.review_rejected(snap([task(1, 'done', review_result=rr)])), [], '已通过不提醒')
        self.assertEqual(member_rules.review_rejected(snap([task(1, 'doing')])), [], '没有退回不提醒')
        ev = [{'task_id': 2, 'kind': 'review', 'ts': NOW - 120}, {'task_id': 2, 'kind': 'doing', 'ts': NOW - 60}]
        human = member_rules.review_rejected(snap([task(2, 'doing', accept='能登录\n能退出')], status_events=ev))
        self.assertEqual([x['criterion'] for x in human[0].evidence['items']], ['能登录', '能退出'], '人工退回列出全部验收项')

    def test_my_deadline(self):
        conf = {'deadline_ts': NOW + 5 * H, 'timed': False}
        out = member_rules.my_deadline(snap([task(1, assignee=7), task(2, assignee=8, status='done')], project_conf=conf))
        self.assertEqual([(s.audience, s.severity) for s in out], [(['member:7'], 'high')])
        self.assertEqual(member_rules.my_deadline(snap([task(1)], project_conf={'deadline_ts': NOW + 30 * H})), [], '超过 24 小时不提醒')
        self.assertEqual(member_rules.my_deadline(snap([task(1)])), [], '没有截止日期不提醒')

    def test_device_offline(self):
        out = member_rules.device_offline(snap([task(1, created_at=NOW - H)]))
        self.assertEqual([(s.type, s.audience) for s in out], [('device_offline', ['member:7'])])
        self.assertEqual(out[0].suggested_actions[0]['name'], 'open_desktop_guide')
        self.assertEqual(member_rules.device_offline(snap([task(1, created_at=NOW - H)], online={7})), [], '设备在线不提醒')

    def test_upstream_contract_lets_downstream_start(self):
        tasks = [task(1, 'doing', assignee=1), task(2, deps=[1], assignee=7)]
        out = proactive.upstream_delivered(snap(tasks, agreed_contracts={1: 5}))
        self.assertEqual([(s.type, s.subject['id'], s.evidence['reason']) for s in out], [('upstream_delivered', 2, 'contract')])
        self.assertEqual(proactive.upstream_delivered(snap(tasks)), [], '约定未确认不提醒')
        hard = [tasks[0], task(2, deps=[1], hard_deps=['1'])]
        self.assertEqual(proactive.upstream_delivered(snap(hard, agreed_contracts={1: 5})), [], '硬依赖必须等真实交付')


class MemberApiTests(unittest.TestCase):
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
        owner = self.account('owner17', '所有者')
        r = owner.post('/api/accounts/teams', json={'name': '成员提醒团队', 'kind': 'dev'}).get_json()
        self.team, self.hdr = r['team_id'], {'Authorization': 'Bearer ' + r['token']}
        self.a_hdr, self.a = self.join('member17a', '成员甲')
        self.b_hdr, self.b = self.join('member17b', '成员乙')

    def account(self, username, name):
        c = app.app.test_client()
        r = c.post('/api/accounts/register', json={'username': username, 'name': name, 'password': 'test-password-long', 'agree': True})
        self.assertEqual(r.status_code, 200, r.get_json())
        return c

    def join(self, username, name):
        code = self.hub.post('/api/team/invitations', headers=self.hdr, json={'label': name}).get_json()['code']
        joined = self.account(username, name).post('/api/accounts/join', json={'code': code}).get_json()
        hdr = {'Authorization': 'Bearer ' + joined['token']}
        return hdr, self.hub.get('/api/overview', headers=hdr).get_json()['me']['id']

    def add_task(self, assignee, status='doing', review=None, deps='[]', finished=None):
        with store.team_scope(self.team), store.project_scope('default'):
            return store.run("INSERT INTO tasks(title,assignee,status,est_min,deps,accept,review_result,finished_at,created_at) "
                             "VALUES(?,?,?,?,?,?,?,?,?)",
                             ('登录接口', assignee, status, 30, deps, '返回 400\n记录日志', json.dumps(review or {}), finished, time.time() - H))

    def notes(self, hdr):
        return self.hub.get('/api/notifications', headers=hdr).get_json()['items']

    def rework(self, assignee):
        rr = {'verdict': 'rework', 'digest': 'd' * 16, 'ts': time.time(), 'summary': '缺少错误处理',
              'checks': [{'criterion': '返回 400', 'verdict': 'fail', 'evidence': '返回 500'}]}
        return self.add_task(assignee, review=rr)

    def test_member_only_gets_own_reminders(self):
        self.rework(self.a)
        proactive.evaluate_team(self.team)
        mine = [n for n in self.notes(self.a_hdr) if n.get('type') == 'review_rejected']
        self.assertEqual(len(mine), 1)
        self.assertIn('#rework-', mine[0]['link'])
        self.assertFalse([n for n in self.notes(self.b_hdr) if n.get('type') == 'review_rejected'], '成员乙收不到成员甲的提醒')
        self.assertEqual(self.hub.get('/api/radar', headers=self.a_hdr).status_code, 403, '成员看不到团队雷达')

    def test_advice_once_per_round_and_items_when_model_fails(self):
        tid = self.rework(self.a)
        import llm
        calls = []

        def broken(*a, **k):
            calls.append(llm.USAGE_TAG.get())
            raise RuntimeError('model down')
        with patch.object(llm, 'chat', broken):
            r = self.hub.get(f'/api/tasks/{tid}/rework-advice', headers=self.a_hdr).get_json()
            again = self.hub.get(f'/api/tasks/{tid}/rework-advice', headers=self.a_hdr).get_json()
        self.assertTrue(r['ok'], r)
        self.assertEqual([x['criterion'] for x in r['items']], ['返回 400'], '模型失败时仍显示未通过的验收项')
        self.assertEqual((r['advice'], r['advice_state']), ('', 'failed'))
        self.assertEqual(again['items'], r['items'])
        self.assertEqual(calls, ['rework'], '同一次退回只调用一次模型，并计入退回修改建议用量')
        self.assertEqual(self.hub.get(f'/api/tasks/{tid}/rework-advice', headers=self.b_hdr).status_code, 404, '别人的任务看不到')
        tid2 = self.rework(self.a)
        with patch.object(llm, 'chat', lambda *a, **k: '1. 补上参数校验'):
            ok1 = self.hub.get(f'/api/tasks/{tid2}/rework-advice', headers=self.a_hdr).get_json()
        with patch.object(llm, 'chat', broken):
            ok2 = self.hub.get(f'/api/tasks/{tid2}/rework-advice', headers=self.a_hdr).get_json()
        self.assertEqual((ok1['advice'], ok2['advice']), ('1. 补上参数校验', '1. 补上参数校验'), '成功的建议被缓存')

    def test_contract_diff_keeps_previous_version(self):
        import orchestration
        up = self.add_task(self.b, 'doing')
        with store.team_scope(self.team), store.project_scope('default'):
            store.run("INSERT INTO contracts(task_id,kind,title,body,assumptions,version,state,created,updated) VALUES(?,?,?,?,?,?,?,?,?)",
                      (up, 'agent', '接口字段', '旧内容', '[]', 1, 'agreed', time.time(), time.time()))
        # _write 是 propose 内部的闭包（不是模块属性）：检查修订路径保留上一版本
        self.assertIn('_write', orchestration.propose.__code__.co_varnames + orchestration.propose.__code__.co_cellvars)
        self.assertIn('contract_versions', inspect.getsource(orchestration.propose))
        with store.team_scope(self.team), store.project_scope('default'):
            cid = store.row("SELECT id FROM contracts")['id']
            store.run("INSERT INTO contract_versions(contract_id,version,title,body,assumptions,ts) VALUES(?,?,?,?,?,?)",
                      (cid, 1, '接口字段', '旧内容', '[]', time.time()))
            store.run("UPDATE contracts SET body='新内容', version=2 WHERE id=?", (cid,))
        r = self.hub.get(f'/api/contracts/{cid}/diff', headers=self.a_hdr).get_json()
        self.assertTrue(r['ok'], r)
        self.assertEqual(r['changed'], ['body'])
        self.assertEqual((r['previous']['body'], r['current']['body']), ('旧内容', '新内容'))

    def test_upstream_delivery_reaches_downstream_in_one_cycle(self):
        up = self.add_task(self.b, 'done', finished=time.time())
        self.add_task(self.a, 'todo', deps=json.dumps([up]))
        with store.team_scope(self.team):
            proactive.mark_dirty(self.team)
            proactive.tick()
        mine = [n for n in self.notes(self.a_hdr) if n.get('type') == 'upstream_delivered']
        self.assertEqual(len(mine), 1, '上游交付后一个巡检周期内送达')

    def test_studio_notice_opens_task(self):
        import agent_studio
        rows = agent_studio.notice_items([{'id': 9, 'title': '验收被退回：登录接口', 'body': '1 项验收没有通过', 'severity': 'warn',
                                           'count': 1, 'link': '/app?project=default#rework-3', 'deliver_at': 1.0}])
        self.assertEqual(rows[0]['link'], '/app?project=default#rework-3')


if __name__ == '__main__':
    unittest.main()
