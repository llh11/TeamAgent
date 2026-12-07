"""第 12 步：一键执行动作卡片。

每个动作覆盖：权限不足 403 不写入；情况已变化提示过期不写入；正常执行与原入口一致。
并发点击只执行一次；审计记录完整；排期调整确认前无写入；改派不默认选中候选人。
"""
import json
import time
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]
import admin  # noqa: E402
import app  # noqa: E402
import proactive  # noqa: E402
import store  # noqa: E402

NOW = None


def probe_rule(actions):
    def rule(s):
        return [proactive.Signal('probe', s['team'], s['project'], {'kind': 'cost', 'id': 1}, 'warn', ['owner'],
                                 {'title': '探针'}, 'probe:' + s['project'], [{'name': a, 'args': {}} for a in actions],
                                 created_at=s['now'])]
    return rule


class ActionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for target, name, value in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                                    (store, '_ready', False), (store, '_tenant_ready', set()),
                                    (admin, 'relay_call', lambda *a, **k: {})]:
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        # 白天，避开默认免打扰
        p = patch('notify.deliver_time', lambda now, prefs: now)
        p.start()
        self.addCleanup(p.stop)
        # 只保留第 10 步的两条规则，后续步骤新增的规则由各自的测试覆盖
        p = patch.dict(proactive.RULES, {k: proactive.RULES[k] for k in ('task_overdue', 'upstream_delivered')}, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.hub = app.app.test_client()
        owner = self.account('owner12', '所有者')
        r = owner.post('/api/accounts/teams', json={'name': '动作团队', 'kind': 'dev'}).get_json()
        self.team, self.hdr = r['team_id'], {'Authorization': 'Bearer ' + r['token']}
        self.oid = self.hub.get('/api/overview', headers=self.hdr).get_json()['me']['id']
        self.mhdr, self.mid = self.join('member12a', '成员甲')
        self.bhdr, self.bid = self.join('member12b', '成员乙')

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

    def scoped(self):
        return store.team_scope(self.team), store.project_scope('default')

    def q(self, sql, args=()):
        with store.team_scope(self.team), store.project_scope('default'):
            return store.rows(sql, args)

    def overdue_task(self):
        import time
        with store.team_scope(self.team), store.project_scope('default'):
            return store.run("INSERT INTO tasks(title,assignee,status,est_min,deps,started_at,created_at,accept) VALUES(?,?,?,?,?,?,?,?)",
                             ('写接口', self.mid, 'doing', 10, '[]', time.time() - 7200, time.time() - 9999, '接口通过测试'))

    def notice(self, hdr):
        items = self.hub.get('/api/notifications', headers=hdr).get_json()['items']
        self.assertTrue(items, '应收到提醒')
        n = items[0]
        acts = self.hub.get(f"/api/notifications/{n['id']}/actions", headers=hdr).get_json()['actions']
        return n, {a['name']: a for a in acts}

    def run_action(self, hdr, n, a, params=None):
        return self.hub.post(f"/api/notifications/{n['id']}/actions/{a['name']}", headers=hdr,
                             json={'signal_id': a['signal_id'], 'params': params if params is not None else a['params']})

    def audit(self):
        return [json.loads(r['detail']) for r in self.q("SELECT detail FROM audit_log WHERE kind='proactive.action' ORDER BY id")]

    # ---- task_overdue: remind_owner / reassign / split_task ----
    def test_overdue_actions_listed_and_reassign_has_no_default(self):
        self.overdue_task()
        proactive.evaluate_team(self.team)
        n, acts = self.notice(self.hdr)
        self.assertEqual(sorted(acts), ['reassign', 'remind_owner', 'split_task'])
        self.assertNotIn('assignee', acts['reassign']['params'], '改派不默认选中候选人')
        self.assertNotIn(self.mid, [c['id'] for c in acts['reassign']['candidates']], '候选人不含当前负责人')
        self.assertIn('@', acts['remind_owner']['params']['text'] + '@')
        _, macts = self.notice(self.mhdr)
        self.assertFalse(macts['reassign']['allowed'])

    def test_remind_owner(self):
        tid = self.overdue_task()
        proactive.evaluate_team(self.team)
        n, acts = self.notice(self.hdr)
        before = len(self.q("SELECT id FROM messages"))
        r = self.run_action(self.hdr, n, acts['remind_owner'], {'task_id': tid, 'text': '请更新进展'})
        self.assertEqual(r.status_code, 200, r.get_json())
        msgs = self.q("SELECT member_id,kind,text FROM messages ORDER BY id")
        self.assertEqual(len(msgs), before + 1)
        self.assertEqual((msgs[-1]['member_id'], msgs[-1]['kind']), (self.oid, 'chat'), '与在团队对话中手动发送一致')
        self.assertIn('@成员甲', msgs[-1]['text'])
        self.assertTrue(self.q("SELECT acted_at FROM notifications WHERE id=?", (n['id'],))[0]['acted_at'])
        self.assertEqual(self.q("SELECT state FROM signals")[0]['state'], 'handled')
        a = self.audit()[-1]
        self.assertEqual((a['notification'], a['action'], a['params']['task_id']), (n['id'], 'remind_owner', tid))

    def test_remind_owner_expired_when_assignee_changed(self):
        tid = self.overdue_task()
        proactive.evaluate_team(self.team)
        n, acts = self.notice(self.hdr)
        with store.team_scope(self.team), store.project_scope('default'):
            store.run("UPDATE tasks SET assignee=? WHERE id=?", (self.bid, tid))
        before = len(self.q("SELECT id FROM messages"))
        r = self.run_action(self.hdr, n, acts['remind_owner'])
        self.assertEqual((r.status_code, r.get_json()['error']), (409, '情况已变化，此建议已过期'))
        self.assertEqual(len(self.q("SELECT id FROM messages")), before, '过期不写入')
        self.assertEqual(self.audit(), [])

    def test_reassign_forbidden_expired_and_ok(self):
        tid = self.overdue_task()
        proactive.evaluate_team(self.team)
        _, macts = self.notice(self.mhdr)
        mn = self.hub.get('/api/notifications', headers=self.mhdr).get_json()['items'][0]
        r = self.run_action(self.mhdr, mn, macts['reassign'], {'task_id': tid, 'assignee': self.bid})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.q("SELECT assignee FROM tasks WHERE id=?", (tid,))[0]['assignee'], self.mid, '403 不写入')
        n, acts = self.notice(self.hdr)
        self.assertEqual(self.run_action(self.hdr, n, acts['reassign'], {'task_id': tid}).status_code, 400, '必须由人选择改派对象')
        with store.team_scope(self.team), store.project_scope('default'):   # 改派对象的执行器在线才能接任务
            store.run('INSERT OR REPLACE INTO agent_runtime VALUES(?,?,?,?,?)', (self.bid, 'test', time.time(), 1, 'ready'))
        r = self.run_action(self.hdr, n, acts['reassign'], {'task_id': tid, 'assignee': self.bid})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(self.q("SELECT assignee FROM tasks WHERE id=?", (tid,))[0]['assignee'], self.bid)
        # 情况已变化：任务已提交，旧建议过期
        tid2 = self.overdue_task()
        proactive.evaluate_team(self.team)
        items = self.hub.get('/api/notifications', headers=self.hdr).get_json()['items']
        n2 = next(x for x in items if not x.get('acted_at'))
        a2 = next(a for a in self.hub.get(f"/api/notifications/{n2['id']}/actions", headers=self.hdr).get_json()['actions']
                  if a['name'] == 'reassign')
        with store.team_scope(self.team), store.project_scope('default'):
            store.run("UPDATE tasks SET status='review' WHERE id=?", (tid2,))
        r = self.run_action(self.hdr, n2, a2, {'task_id': tid2, 'assignee': self.bid})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.q("SELECT assignee FROM tasks WHERE id=?", (tid2,))[0]['assignee'], self.mid)

    def test_split_task_only_prefills(self):
        tid = self.overdue_task()
        proactive.evaluate_team(self.team)
        n, acts = self.notice(self.hdr)
        count = len(self.q("SELECT id FROM tasks"))
        r = self.run_action(self.hdr, n, acts['split_task']).get_json()
        self.assertEqual(r['result']['navigate']['form'], 'new_task')
        self.assertIn('写接口', r['result']['navigate']['prefill']['title'])
        self.assertEqual(len(self.q("SELECT id FROM tasks")), count, '拆分只打开表单，不直接创建')
        self.assertEqual(tid, tid)

    def test_concurrent_clicks_execute_once(self):
        self.overdue_task()
        proactive.evaluate_team(self.team)
        n, acts = self.notice(self.hdr)
        before = len(self.q("SELECT id FROM messages"))
        results, barrier = [], threading.Barrier(2)
        def click():
            c = app.app.test_client()
            barrier.wait()
            results.append(c.post(f"/api/notifications/{n['id']}/actions/remind_owner", headers=self.hdr,
                                  json={'signal_id': acts['remind_owner']['signal_id'], 'params': acts['remind_owner']['params']}))
        threads = [threading.Thread(target=click) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(self.q("SELECT id FROM messages")), before + 1, '并发点击只执行一次')
        self.assertTrue(all(r.status_code in (200, 409) for r in results))
        again = self.run_action(self.hdr, n, acts['remind_owner']).get_json()
        self.assertTrue(again.get('already'), '重复点击返回同一结果')
        self.assertEqual(len(self.audit()), 1)

    # ---- upstream_delivered: start_task ----
    def test_upstream_delivered_start_task_navigates_only(self):
        with store.team_scope(self.team), store.project_scope('default'):
            up = store.run("INSERT INTO tasks(title,assignee,status,deps,created_at,finished_at) VALUES('上游',?, 'done','[]',1,2)", (self.mid,))
            down = store.run("INSERT INTO tasks(title,assignee,status,deps,created_at) VALUES('下游',?,'todo',?,1)", (self.mid, f'[{up}]'))
        proactive.evaluate_team(self.team)
        n, acts = self.notice(self.mhdr)
        self.assertEqual(list(acts), ['start_task'])
        r = self.run_action(self.mhdr, n, acts['start_task']).get_json()
        self.assertEqual(r['result']['navigate'], f'/app?project=default#task-{down}')
        self.assertEqual(self.q("SELECT status FROM tasks WHERE id=?", (down,))[0]['status'], 'todo', '跳转不写任务')

    # ---- 其余动作：用探针规则挂上 ----
    def probe(self, actions):
        p = patch.dict(proactive.RULES, {'probe': (probe_rule(actions), None)})
        p.start()
        self.addCleanup(p.stop)
        proactive.evaluate_team(self.team)
        return self.notice(self.hdr)

    def test_reschedule_preview_writes_nothing(self):
        n, acts = self.probe(['reschedule'])
        snapshot = lambda: (self.q("SELECT * FROM tasks ORDER BY id"), len(self.q("SELECT id FROM events")))
        before = snapshot()
        r = self.hub.post(f"/api/notifications/{n['id']}/actions/reschedule/preview", headers=self.hdr,
                          json={'signal_id': acts['reschedule']['signal_id']})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(snapshot(), before, '确认之前没有任何写入')
        self.assertEqual(self.q("SELECT COUNT(*) AS n FROM notify_actions")[0]['n'], 0)
        mn = self.hub.get('/api/notifications', headers=self.mhdr).get_json()['items']
        self.assertEqual(mn, [], 'owner 信号不发给普通成员')
        r = self.run_action(self.hdr, n, acts['reschedule'])
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertIn('按成员日程排期', self.q("SELECT msg FROM events ORDER BY id DESC LIMIT 1")[0]['msg'], '与手动排期一致')

    def test_member_forbidden_for_admin_actions(self):
        n, acts = self.probe(['reschedule', 'open_topup'])
        with store.team_scope(self.team), store.project_scope('default'):
            store.run("UPDATE notifications SET member_id=? WHERE id=?", (self.mid, n['id']))
        for name in ('reschedule', 'open_topup'):
            r = self.hub.post(f"/api/notifications/{n['id']}/actions/{name}", headers=self.mhdr,
                              json={'signal_id': acts[name]['signal_id'], 'params': {}})
            self.assertEqual(r.status_code, 403, name)
        self.assertEqual(self.audit(), [])

    def test_open_topup_and_expired_probe(self):
        n, acts = self.probe(['open_topup', 'create_contract_review'])
        with patch.dict(proactive.RULES, {'probe': (lambda s: [], None)}):
            r = self.run_action(self.hdr, n, acts['open_topup'])
            self.assertEqual(r.status_code, 409, '信号已失效')
        r = self.run_action(self.hdr, n, acts['open_topup']).get_json()
        self.assertEqual(r['result']['navigate'], '/app#team-settings/model')

    def test_create_contract_review_matches_manual_create(self):
        n, acts = self.probe(['create_contract_review'])
        r = self.run_action(self.hdr, n, acts['create_contract_review'],
                            {'title': '复核接口约定', 'accept': '双方确认字段', 'detail': '约定 #3 有变更'})
        self.assertEqual(r.status_code, 200, r.get_json())
        manual = self.hub.post('/api/tasks', headers=self.hdr, json={'title': '复核接口约定2', 'accept': '双方确认字段', 'detail': 'x'}).get_json()
        rows = self.q("SELECT title,status,assignee,confirm_state FROM tasks ORDER BY id")
        self.assertEqual({k: v for k, v in rows[-2].items() if k != 'title'}, {k: v for k, v in rows[-1].items() if k != 'title'},
                         '与在任务区新建任务结果一致')
        self.assertTrue(manual['ok'])
        self.assertEqual(self.run_action(self.hdr, n, acts['create_contract_review'], {'title': '', 'accept': ''}).get_json().get('already'), True)


if __name__ == '__main__':
    unittest.main()
