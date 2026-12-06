"""第 21 步：员工的 AI 工作分身。

上游交付后一个评估周期内生成准备包，只含本人有权限的数据；认领建议在确认前不改任务；自审结果不进审核记录；
交接说明确认前不发出；组织接口读不到分身内容；模型不可用时准备包为规则版本；额度上限生效，用量带“分身”标记。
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
import llm  # noqa: E402
import proactive  # noqa: E402
import store  # noqa: E402
import twin  # noqa: E402

MARK = 'ZZ-TWIN-PRIVATE-21'


def down(*a, **k):
    raise RuntimeError('model down')


class TwinTests(unittest.TestCase):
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
        twin._last_tick.clear()
        self.hub = app.app.test_client()
        self.owner = self.account('owner21', '所有者')
        r = self.owner.post('/api/accounts/teams', json={'name': '分身团队', 'kind': 'dev'}).get_json()
        self.team, self.hdr = r['team_id'], {'Authorization': 'Bearer ' + r['token']}
        self.a_hdr, self.a = self.join('m21a', '成员甲')
        self.b_hdr, self.b = self.join('m21b', '成员乙')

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

    def task(self, assignee, status='todo', deps='[]', accept='返回 400\n记录日志', skill='', title='登录接口'):
        with store.team_scope(self.team), store.project_scope('default'):
            return store.run("INSERT INTO tasks(title,detail,assignee,status,deps,accept,skill,created_at,finished_at,last_note) VALUES(?,?,?,?,?,?,?,?,?,?)",
                             (title, '实现登录', assignee, status, deps, accept, skill, time.time() - 3600,
                              time.time() if status == 'done' else None, '已提供 token 接口' if status == 'done' else ''))

    def test_prep_after_upstream_delivery_rules_only_when_model_down(self):
        up = self.task(self.b, 'done')
        down_t = self.task(self.a, 'todo', deps=json.dumps([up]))
        with patch.object(llm, 'chat', down):
            proactive.evaluate_team(self.team)
        with store.team_scope(self.team):
            p = twin.prep_for('default', down_t, self.a)
        self.assertIsNotNone(p, '上游交付后一个评估周期内生成准备包')
        self.assertEqual(p['source'], 'rules')
        self.assertEqual(p['accept'], ['返回 400', '记录日志'])
        self.assertEqual([u['title'] for u in p['upstream']], ['登录接口'])
        self.assertIsNone(p['experience'], '第 23 步之前不含团队经验')
        r = self.hub.get(f'/api/tasks/{down_t}/prep', headers=self.b_hdr)
        self.assertEqual(r.status_code, 404, '别人的准备包看不到')
        ready = self.hub.get('/api/tasks/next', headers=self.a_hdr).get_json()
        if ready.get('task'):
            self.assertIn('验收条件', ready['task']['twin_prep'], '准备包作为本地助手的上下文')

    def test_claim_suggestion_does_not_change_task_until_confirmed(self):
        self.task(self.a, 'done', skill='api')
        free = self.task(None, 'todo', skill='api', title='新接口')
        with store.team_scope(self.team), store.project_scope('default'):
            made = twin.tick()
            self.assertEqual(store.row("SELECT assignee,status FROM tasks WHERE id=?", (free,)), {'assignee': None, 'status': 'todo'})
            sugg = store.rows("SELECT id,member_id,reason FROM twin_suggestions")
        self.assertTrue(made)
        mine = [s for s in sugg if s['member_id'] == self.a]
        self.assertEqual(len(mine), 1)
        self.assertIn('完成过 1 个同类任务', mine[0]['reason'])
        r = self.hub.post(f"/api/me/twin/suggestions/{mine[0]['id']}/accept", headers=self.a_hdr, json={})
        self.assertEqual(r.status_code, 200, r.get_json())
        with store.team_scope(self.team), store.project_scope('default'):
            self.assertEqual(store.row("SELECT assignee FROM tasks WHERE id=?", (free,))['assignee'], self.a)

    def test_claim_suggestions_capped_per_day(self):
        self.task(self.a, 'done', skill='api')
        for i in range(5):
            self.task(None, 'todo', skill='api', title=f'接口{i}')
        with store.team_scope(self.team), store.project_scope('default'):
            twin.suggest_claims(self.a)
            twin.suggest_claims(self.a)
            n = store.row("SELECT COUNT(*) n FROM twin_suggestions WHERE member_id=?", (self.a,))['n']
        self.assertEqual(n, 3, '每人每天最多 3 条')

    def test_precheck_private_and_not_in_review_records(self):
        tid = self.task(self.a, 'doing')
        with store.team_scope(self.team), store.project_scope('default'):
            events_before = store.row("SELECT COUNT(*) n FROM events")['n']
        with patch.object(llm, 'chat', down):
            r = self.hub.post(f'/api/tasks/{tid}/precheck', headers=self.a_hdr, json={'note': '实现了返回 400 的校验'}).get_json()
        self.assertTrue(r['ok'], r)
        self.assertEqual([x['verdict'] for x in r['items']], ['ok', 'risk'])
        with store.team_scope(self.team), store.project_scope('default'):
            self.assertEqual(store.row("SELECT COUNT(*) n FROM events")['n'], events_before, '不写事件和审核记录')
            t = store.row("SELECT review_result,status FROM tasks WHERE id=?", (tid,))
        self.assertIn(t['review_result'] or '', ('', '{}'))
        self.assertEqual(t['status'], 'doing')
        self.assertEqual(self.hub.post(f'/api/tasks/{tid}/precheck', headers=self.hdr, json={}).status_code, 404, '审核人看不到')

    def test_handover_not_sent_until_confirmed(self):
        self.task(self.a, 'doing')
        with patch.object(llm, 'chat', down):
            d = self.hub.post('/api/me/twin/handover', headers=self.a_hdr, json={}).get_json()
        self.assertTrue(d['ok'], d)
        owner_view = self.hub.get(f"/api/twin/handovers/{d['id']}", headers=self.hdr)
        self.assertEqual(owner_view.status_code, 404, '确认前负责人看不到')
        with store.team_scope(self.team), store.project_scope('default'):
            self.assertEqual(store.row("SELECT COUNT(*) n FROM notifications WHERE type='twin_handover'")['n'], 0)
        self.assertEqual(self.hub.post(f"/api/me/twin/handover/{d['id']}/send", headers=self.a_hdr, json={}).status_code, 200)
        self.assertEqual(self.hub.get(f"/api/twin/handovers/{d['id']}", headers=self.hdr).status_code, 200)

    def test_quota_and_usage_tag(self):
        calls = []
        with store.team_scope(self.team):
            with patch.object(llm, 'chat', lambda *a, **k: calls.append(llm.USAGE_TAG.get()) or '{}'):
                self.hub.post('/api/me/twin/settings', headers=self.a_hdr, json={'daily_calls': 2})
                got = [twin.model(self.a, 'prep', 's', {}) for _ in range(3)]
        self.assertEqual(calls, ['twin', 'twin'], '个人上限生效，用量标记为分身')
        self.assertIsNone(got[2])
        self.assertEqual(self.hub.post('/api/twin/team-quota', headers=self.hdr, json={'quota': 0}).status_code, 200)
        with store.team_scope(self.team), patch.object(llm, 'chat', lambda *a, **k: calls.append(1) or 'x'):
            self.assertIsNone(twin.model(self.b, 'prep', 's', {}), '团队总额度为 0 时不调用模型')
        import budget
        self.assertEqual(budget.USAGE_TAGS['twin'], '/twin')

    def test_org_cannot_read_twin_content(self):
        tid = self.task(self.a, 'doing', title=MARK)
        with patch.object(llm, 'chat', down):
            self.hub.get(f'/api/tasks/{tid}/prep', headers=self.a_hdr)
            self.hub.post('/api/me/twin/handover', headers=self.a_hdr, json={})
            self.hub.post(f'/api/tasks/{tid}/precheck', headers=self.a_hdr, json={'note': MARK})
        oid = self.owner.post('/api/orgs', json={'name': '公司'}).get_json()['org']['id']
        self.owner.post(f'/api/orgs/{oid}/invites', json={'team_id': self.team})
        inv = self.hub.get('/api/team/org', headers=self.hdr).get_json()['invites'][0]
        self.hub.post(f"/api/team/org/invites/{inv['id']}/accept", headers=self.hdr, json={})
        bodies = [self.owner.get(f'/api/orgs/{oid}/cockpit').get_json(), self.owner.get(f'/api/orgs/{oid}/teams/{self.team}/projects/default').get_json(),
                  self.owner.get(f'/api/orgs/{oid}/notifications').get_json()]
        raw = json.dumps(bodies, ensure_ascii=False)
        self.assertNotIn('twin', raw)
        self.assertNotIn('准备包', raw)
        self.assertNotIn('交接', raw)
        tok = self.owner.post(f'/api/orgs/{oid}/enter', json={}).get_json()['token']
        self.assertEqual(self.hub.get(f'/api/tasks/{tid}/prep', headers={'Authorization': 'Bearer ' + tok}).status_code, 403)


if __name__ == '__main__':
    unittest.main()
