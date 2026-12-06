"""第 23 步：组织记忆。

退回两次后通过生成带来源的候选；未审核不入库；规划引用相关记忆并注明；新成员有团队速览；
不同团队、不同组织之间不串；退出组织后看不到组织记忆；含假密钥的内容被阻止入库。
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
import llm  # noqa: E402
import memory  # noqa: E402
import planner  # noqa: E402
import store  # noqa: E402

FAKE_KEY = 'sk-' + 'Z' * 24


def down(*a, **k):
    raise RuntimeError('model down')


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for target, name, value in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                                    (store, '_ready', False), (store, '_tenant_ready', set()),
                                    (admin, 'relay_call', lambda *a, **k: {}), (llm, 'chat', down)]:
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        memory._last_tick.clear()
        memory._last_practice.clear()
        self.hub = app.app.test_client()
        self.owner = self.account('owner23', '所有者')
        self.team, self.hdr = self.new_team(self.owner, '记忆团队')
        self.a_hdr, self.a = self.join(self.hdr, 'm23a', '成员甲')

    def account(self, username, name):
        c = app.app.test_client()
        r = c.post('/api/accounts/register', json={'username': username, 'name': name, 'password': 'test-password-long', 'agree': True})
        self.assertEqual(r.status_code, 200, r.get_json())
        return c

    def new_team(self, client, name):
        r = client.post('/api/accounts/teams', json={'name': name, 'kind': 'dev'}).get_json()
        return r['team_id'], {'Authorization': 'Bearer ' + r['token']}

    def join(self, hdr, username, name):
        code = self.hub.post('/api/team/invitations', headers=hdr, json={'label': name}).get_json()['code']
        joined = self.account(username, name).post('/api/accounts/join', json={'code': code}).get_json()
        h = {'Authorization': 'Bearer ' + joined['token']}
        return h, self.hub.get('/api/overview', headers=h).get_json()['me']['id']

    def reworked_task(self, team, title='支付回调签名校验'):
        now = time.time()
        with store.team_scope(team), store.project_scope('default'):
            tid = store.run("INSERT INTO tasks(title,detail,assignee,status,skill,created_at,finished_at,last_note) VALUES(?,?,?,?,?,?,?,?)",
                            (title, '校验支付回调签名', self.a, 'done', 'api', now - 7200, now, '改为按原始报文验签并校验时间戳'))
            for k, msg in [('doing', ''), ('review', ''), ('doing', '签名用了解析后的参数'), ('review', ''), ('doing', '没有校验时间戳'), ('review', ''), ('done', '')]:
                store.run("INSERT INTO events(ts,member_id,task_id,kind,msg) VALUES(?,?,?,?,?)", (now, self.a, tid, k, msg))
        return tid

    def candidates(self, team):
        with store.team_scope(team):
            return memory.tick()

    def approve(self, hdr, mid, **kw):
        return self.hub.post(f'/api/memory/{mid}/review', headers=hdr, json={'action': 'approve', **kw})

    def test_rework_candidate_has_sources_and_needs_review(self):
        tid = self.reworked_task(self.team)
        made = self.candidates(self.team)
        self.assertEqual(len(made), 1)
        c = self.hub.get('/api/memory/candidates', headers=self.hdr).get_json()['items'][0]
        self.assertIn('退回 2 次', c['body'])
        self.assertIn('没有校验时间戳', c['body'])
        self.assertEqual(c['sources'][0]['link'], f'/app?project=default#task-{tid}')
        self.assertEqual(c['source'], 'template', '模型不可用时用模板')
        self.assertEqual(self.hub.get('/api/memory?q=支付回调', headers=self.a_hdr).get_json()['items'], [], '未审核不入库')
        self.assertEqual(self.hub.get('/api/memory/candidates', headers=self.a_hdr).status_code, 403)
        self.assertEqual(self.approve(self.a_hdr, c['id']).status_code, 403, '普通成员不能审核')
        self.assertEqual(self.candidates(self.team), [], '同一来源只生成一次')
        self.assertEqual(self.approve(self.hdr, c['id'], tags='支付、签名').status_code, 200)
        got = self.hub.get('/api/memory?q=支付回调签名', headers=self.a_hdr).get_json()['items']
        self.assertEqual([m['id'] for m in got], [c['id']])
        self.assertEqual(self.hub.get('/api/memory?tag=签名', headers=self.a_hdr).get_json()['items'][0]['id'], c['id'])

    def test_fake_secret_blocked(self):
        self.reworked_task(self.team)
        self.candidates(self.team)
        cid = self.hub.get('/api/memory/candidates', headers=self.hdr).get_json()['items'][0]['id']
        r = self.approve(self.hdr, cid, body=f'调用时带上 {FAKE_KEY}')
        self.assertEqual(r.status_code, 422)
        self.assertIn('密钥', r.get_json()['error'])
        self.assertNotIn(FAKE_KEY, r.get_data(as_text=True))
        self.assertEqual(self.hub.post('/api/memory/notes', headers=self.a_hdr, json={'title': '笔记', 'body': '密码：hunter22x'}).status_code, 422)
        self.assertEqual(self.hub.post('/api/memory/notes', headers=self.a_hdr, json={'title': '联系人', 'body': '电话 13800138000'}).status_code, 422)
        self.assertEqual(self.hub.get('/api/memory', headers=self.a_hdr).get_json()['items'], [])

    def test_personal_note_only_visible_to_owner(self):
        self.assertEqual(self.hub.post('/api/memory/notes', headers=self.a_hdr, json={'title': '我的习惯', 'body': '先写验收脚本'}).status_code, 200)
        self.assertEqual(len(self.hub.get('/api/memory', headers=self.a_hdr).get_json()['items']), 1)
        self.assertEqual(self.hub.get('/api/memory', headers=self.hdr).get_json()['items'], [])

    def test_planning_references_memory(self):
        self.reworked_task(self.team)
        self.candidates(self.team)
        cid = self.hub.get('/api/memory/candidates', headers=self.hdr).get_json()['items'][0]['id']
        self.approve(self.hdr, cid)
        seen = {}

        def fake_plan(msgs):
            seen['msgs'] = msgs
            return {}
        with store.team_scope(self.team), store.project_scope('default'):
            store.set_cfg('brief', '做一个电商小程序，包含下单和支付回调签名校验')
            store.run("DELETE FROM tasks")   # 新项目规划（没有任务时走规划而不是重排）
            with patch.object(planner, 'request_plan', fake_plan), patch.object(planner, 'apply_plan', lambda *a, **k: {'tasks': 0}):
                res = planner.do_plan()
            ev = store.rows("SELECT msg FROM events WHERE kind='memory'")
        self.assertEqual([r['id'] for r in res['memory_refs']], [cid])
        self.assertIn(f'M{cid}', seen['msgs'][1]['content'])
        self.assertTrue(ev and '参考了记忆' in ev[0]['msg'])
        with store.team_scope(self.team), store.project_scope('default'):
            self.assertEqual(store.row("SELECT refs FROM memories WHERE id=?", (cid,))['refs'], 1, '引用次数记录')

    def test_prep_includes_experience(self):
        self.reworked_task(self.team)
        self.candidates(self.team)
        cid = self.hub.get('/api/memory/candidates', headers=self.hdr).get_json()['items'][0]['id']
        self.approve(self.hdr, cid)
        import twin
        with store.team_scope(self.team), store.project_scope('default'):
            tid = store.run("INSERT INTO tasks(title,detail,assignee,status,skill,created_at) VALUES(?,?,?,?,?,?)",
                            ('退款回调签名校验', '校验退款回调签名', self.a, 'todo', 'api', time.time()))
            p = twin.make_prep('default', tid, self.a)
        self.assertEqual([m['id'] for m in p['experience']], [cid])
        self.assertIn('相关经验', p['text'])

    def test_new_member_gets_digest(self):
        self.reworked_task(self.team)
        self.candidates(self.team)
        cid = self.hub.get('/api/memory/candidates', headers=self.hdr).get_json()['items'][0]['id']
        self.approve(self.hdr, cid)
        b_hdr, b = self.join(self.hdr, 'm23b', '新成员')
        with store.team_scope(self.team), store.project_scope('default'):
            d = store.row("SELECT text FROM memory_digests WHERE member_id=?", (b,))
            n = store.row("SELECT COUNT(*) n FROM notifications WHERE member_id=? AND type='team_digest'", (b,))['n']
        self.assertIn('常见坑', d['text'])
        self.assertIn('支付回调签名校验', d['text'])
        self.assertEqual(n, 1)
        self.assertIn('欢迎加入', self.hub.get('/api/memory/digest', headers=b_hdr).get_json()['text'])

    def test_isolation_between_teams_and_orgs_and_after_leaving(self):
        self.reworked_task(self.team)
        self.candidates(self.team)
        cid = self.hub.get('/api/memory/candidates', headers=self.hdr).get_json()['items'][0]['id']
        self.assertEqual(self.approve(self.hdr, cid, level='org').status_code, 400, '没加入组织时不能提议组织记忆')
        team2, hdr2 = self.new_team(self.owner, '兄弟团队')
        boss2 = self.account('boss23', '别的老板')
        team3, hdr3 = self.new_team(boss2, '别的组织团队')
        oid = self.owner.post('/api/orgs', json={'name': '公司'}).get_json()['org']['id']
        oid2 = boss2.post('/api/orgs', json={'name': '别的公司'}).get_json()['org']['id']
        for o, client, t, h in [(oid, self.owner, self.team, self.hdr), (oid, self.owner, team2, hdr2), (oid2, boss2, team3, hdr3)]:
            client.post(f'/api/orgs/{o}/invites', json={'team_id': t})
            inv = self.hub.get('/api/team/org', headers=h).get_json()['invites'][0]
            self.hub.post(f"/api/team/org/invites/{inv['id']}/accept", headers=h, json={})
        r = self.approve(self.hdr, cid, level='org').get_json()
        self.assertTrue(r['proposed_to_org'])
        self.assertEqual(self.hub.get('/api/memory', headers=hdr2).get_json()['items'], [], '团队记忆不跨团队；组织记忆未批准前不可见')
        pend = self.owner.get(f'/api/orgs/{oid}/memories').get_json()['items']
        self.assertEqual(pend[0]['state'], 'pending')
        self.assertEqual(boss2.get(f'/api/orgs/{oid}/memories').status_code, 403)
        self.assertEqual(self.owner.post(f"/api/orgs/{oid}/memories/{pend[0]['id']}/approve", json={}).status_code, 200)
        self.assertEqual([m['level'] for m in self.hub.get('/api/memory', headers=hdr2).get_json()['items']], ['org'])
        self.assertEqual(self.hub.get('/api/memory', headers=hdr3).get_json()['items'], [], '不同组织之间不串')
        self.assertEqual(self.hub.post('/api/team/org/leave', headers=hdr2, json={}).status_code, 200)
        self.assertEqual(self.hub.get('/api/memory', headers=hdr2).get_json()['items'], [], '退出组织后看不到组织记忆')
        self.assertEqual(self.hub.post('/api/team/org/leave', headers=self.hdr, json={}).status_code, 200)
        mine = self.hub.get('/api/memory', headers=self.hdr).get_json()['items']
        self.assertEqual([m['level'] for m in mine], ['team'], '退出的团队带走自己的团队记忆')

    def test_outdated_lowers_weight_and_prompts_review(self):
        self.reworked_task(self.team)
        self.candidates(self.team)
        cid = self.hub.get('/api/memory/candidates', headers=self.hdr).get_json()['items'][0]['id']
        self.approve(self.hdr, cid)
        self.assertEqual(self.hub.post(f'/api/memory/team/{cid}/feedback', headers=self.a_hdr, json={'outdated': True}).status_code, 200)
        m = self.hub.get('/api/memory?q=支付回调签名', headers=self.a_hdr).get_json()['items'][0]
        self.assertEqual(m['state'], 'stale')
        with store.team_scope(self.team):
            self.assertEqual(memory.review_due(time.time()), [cid])
            self.assertEqual(memory.review_due(time.time()), [], '每条只提示一次')
        self.assertIn(cid, [x['id'] for x in self.hub.get('/api/memory/candidates', headers=self.hdr).get_json()['items']])


if __name__ == '__main__':
    unittest.main()
