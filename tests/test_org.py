"""第 19 步：组织层与老板驾驶舱。

一个组织包含 3 个团队，老板能看到全部，其他组织的老板看不到；团队退出后立即无法访问；
组织令牌调用所有团队写接口一律 403；组织接口不返回对话原文、代码、文件内容和密钥；驾驶舱数字与团队数据一致。
"""
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]
import admin  # noqa: E402
import app  # noqa: E402
import orgs as org  # noqa: E402
import proactive  # noqa: E402
import store  # noqa: E402

MARK = 'ZZ-SECRET-MARKER-19'


class OrgTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for target, name, value in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                                    (store, '_ready', False), (store, '_tenant_ready', set()),
                                    (admin, 'relay_call', lambda *a, **k: {})]:
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.hub = app.app.test_client()
        self.boss = self.account('boss19', '老板')
        self.other = self.account('boss19b', '别的老板')
        self.teams = []
        for i in range(3):
            c = self.account(f'lead19{i}', f'负责人{i}')
            r = c.post('/api/accounts/teams', json={'name': f'团队{i}', 'kind': 'dev'}).get_json()
            self.teams.append((r['team_id'], {'Authorization': 'Bearer ' + r['token']}))
        self.oid = self.boss.post('/api/orgs', json={'name': '公司'}).get_json()['org']['id']
        self.other_oid = self.other.post('/api/orgs', json={'name': '别的公司'}).get_json()['org']['id']
        for tid, hdr in self.teams:
            self.join(tid, hdr)

    def account(self, username, name):
        c = app.app.test_client()
        r = c.post('/api/accounts/register', json={'username': username, 'name': name, 'password': 'test-password-long', 'agree': True})
        self.assertEqual(r.status_code, 200, r.get_json())
        return c

    def join(self, tid, hdr):
        self.assertEqual(self.boss.post(f'/api/orgs/{self.oid}/invites', json={'team_id': tid}).status_code, 200)
        inv = self.hub.get('/api/team/org', headers=hdr).get_json()['invites']
        self.assertEqual(len(inv), 1)
        self.assertEqual(self.hub.post(f"/api/team/org/invites/{inv[0]['id']}/accept", headers=hdr, json={}).status_code, 200)

    def seed(self, tid, done=2, todo=3):
        with store.team_scope(tid), store.project_scope('default'):
            for i in range(done):
                store.run("INSERT INTO tasks(title,status,finished_at,created_at,detail,last_note) VALUES(?,?,?,?,?,?)",
                          (f'完成{i}', 'done', time.time(), time.time(), MARK, MARK))
            for i in range(todo):
                store.run("INSERT INTO tasks(title,status,created_at) VALUES(?,?,?)", (f'待办{i}', 'todo', time.time()))
            store.run("INSERT INTO messages(ts,member_id,kind,text) VALUES(?,?,?,?)", (time.time(), 1, 'chat', MARK))
            store.run("INSERT INTO usage(ts,member_id,model,in_tok,out_tok,cost,path) VALUES(?,?,?,?,?,?,?)",
                      (time.time(), 1, 'm', 1, 1, 1.5, '/projects/default/tasks/1/model'))
            store.set_cfg('relay_url', 'https://relay.example/' + MARK)

    def test_boss_sees_all_teams_other_boss_sees_none(self):
        for tid, _ in self.teams:
            self.seed(tid)
        c = self.boss.get(f'/api/orgs/{self.oid}/cockpit').get_json()
        self.assertTrue(c['ok'], c)
        self.assertEqual({p['team'] for p in c['projects']}, {t for t, _ in self.teams})
        self.assertEqual((c['status']['tasks'], c['status']['done'], c['status']['progress']), (15, 6, 40), '驾驶舱数字与团队数据一致')
        self.assertEqual([p['week_cost'] for p in c['projects']], [1.5, 1.5, 1.5])
        self.assertEqual(self.other.get(f'/api/orgs/{self.oid}/cockpit').status_code, 403, '其他组织的老板看不到')
        self.assertEqual(self.other.get(f'/api/orgs/{self.other_oid}/cockpit').get_json()['projects'], [])
        tid = self.teams[0][0]
        self.assertEqual(self.other.get(f'/api/orgs/{self.other_oid}/teams/{tid}/projects/default').status_code, 404)

    def test_blocked_chain_signal_does_not_break_overview(self):
        """阻塞链的依据里 downstream 是任务编号列表：总览要能打开，并按数量排序。"""
        tid, _ = self.teams[0]
        with store.team_scope(tid), store.project_scope('default'):
            store.run("INSERT INTO signals(type,project,severity,audience,evidence,dedupe_key,state,created_at) VALUES(?,?,?,?,?,?,?,?)",
                      ('blocked_chain', 'default', 'high', '["leads"]', json.dumps({'headline': '阻塞链', 'downstream': [9, 10, 11]}), 'k1', 'open', time.time()))
        r = self.boss.get(f'/api/orgs/{self.oid}/cockpit')
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.get_json()['attention'][0]['impact'], 3)
        self.assertEqual(r.get_json()['failed_teams'], 0)

    def test_one_broken_team_does_not_hide_the_others(self):
        real, bad = org.team_summary, self.teams[1][0]

        def summary(tid, now=None):
            if tid == bad:
                raise ValueError('数据异常')
            return real(tid, now)
        with patch.object(org, 'team_summary', summary):
            d = self.boss.get(f'/api/orgs/{self.oid}/cockpit').get_json()
        self.assertEqual((d['failed_teams'], len(d['teams'])), (1, 2))

    def test_leave_revokes_access_immediately(self):
        tid, hdr = self.teams[0]
        self.assertEqual(self.boss.get(f'/api/orgs/{self.oid}/teams/{tid}/projects/default').status_code, 200)
        self.assertEqual(self.hub.post('/api/team/org/leave', headers=hdr, json={}).status_code, 200)
        self.assertEqual(self.boss.get(f'/api/orgs/{self.oid}/teams/{tid}/projects/default').status_code, 404)
        self.assertNotIn(tid, {p['team'] for p in self.boss.get(f'/api/orgs/{self.oid}/cockpit').get_json()['projects']})

    def test_org_token_cannot_call_any_team_write_endpoint(self):
        tok = self.boss.post(f'/api/orgs/{self.oid}/enter', json={}).get_json()['token']
        hdr = {'Authorization': 'Bearer ' + tok}
        self.assertEqual(self.hub.get(f'/api/orgs/{self.oid}/cockpit', headers=hdr).status_code, 200)
        self.assertEqual(self.hub.get(f'/api/orgs/{self.other_oid}/cockpit', headers=hdr).status_code, 403)
        checked = []
        for rule in app.app.url_map.iter_rules():
            methods = (rule.methods or set()) & {'POST', 'PUT', 'PATCH', 'DELETE'}
            if not methods or rule.rule.startswith('/api/orgs') or rule.rule.startswith(('/internal/', '/mcp', '/static')):
                continue
            path = re.sub(r'<(?:int:)?(\w+)>', lambda m: '1', rule.rule)
            for method in methods:
                r = self.hub.open(path, method=method, headers=hdr, json={})
                self.assertEqual(r.status_code, 403, f'{method} {rule.rule} -> {r.status_code}')
                checked.append(path)
        self.assertGreater(len(checked), 50)
        self.assertEqual(self.hub.get('/api/tasks', headers=hdr).status_code, 403, '团队读接口同样拒绝')

    def test_no_raw_content_or_secrets_in_org_api(self):
        tid = self.teams[0][0]
        self.seed(tid)
        with store.team_scope(tid), store.project_scope('default'):
            store.run("INSERT INTO signals(type,project,severity,audience,evidence,dedupe_key,actions,created_at) VALUES(?,?,?,?,?,?,?,?)",
                      ('deadline_risk', 'default', 'high', '["owner","admin","org_owner"]', json.dumps({'need_min': 120}), 'k1', '[]', time.time()))
        bodies = [self.boss.get(f'/api/orgs/{self.oid}/cockpit').get_json(),
                  self.boss.get(f'/api/orgs/{self.oid}/teams/{tid}/projects/default').get_json(),
                  self.boss.get(f'/api/orgs/{self.oid}').get_json(), self.boss.get(f'/api/orgs/{self.oid}/notifications').get_json()]
        raw = json.dumps(bodies, ensure_ascii=False)
        self.assertNotIn(MARK, raw, '不含对话原文、任务说明、配置里的地址')
        for word in ('"token"', '"relay_key"', '"webhook"', '"secret"', '"password"', '"content"', '"text"'):
            self.assertNotIn(word, raw)
        self.assertEqual(bodies[0]['status']['high_risk_projects'], 1)
        self.assertEqual(bodies[0]['attention'][0]['type'], 'deadline_risk')

    def test_org_level_signal_reaches_boss_only(self):
        tid = self.teams[0][0]
        s_org = proactive.Signal(type='deadline_risk', team=tid, project='default', subject={'kind': 'project', 'id': 'default'},
                                 severity='high', audience=['owner', 'admin', 'org_owner'], evidence={'need_min': 60},
                                 dedupe_key='deadline_risk:default:x', created_at=time.time())
        s_task = proactive.Signal(type='review_backlog', team=tid, project='default', subject={'kind': 'task', 'id': 1},
                                  severity='warn', audience=['owner', 'admin'], evidence={}, dedupe_key='rb:1', created_at=time.time())
        with store.team_scope(tid):
            self.assertEqual(org.forward_signals('default', [(1, s_org), (2, s_task)]), 1)
            self.assertEqual(org.forward_signals('default', [(1, s_org)]), 0, '同一信号不重复推送')
        items = self.boss.get(f'/api/orgs/{self.oid}/notifications').get_json()['items']
        self.assertEqual([x['kind'] for x in items], ['signal'])

    def test_org_brief_once_per_period(self):
        now = time.time()
        self.assertTrue(org.generate_brief(self.oid, 'daily', now))
        self.assertIsNone(org.generate_brief(self.oid, 'daily', now), '同一期只生成一次')
        feed = self.boss.get(f'/api/orgs/{self.oid}/notifications').get_json()
        self.assertEqual(len(feed['briefs']), 1)
        self.assertIn('组织日报', feed['briefs'][0]['summary'])

    def test_team_without_org_unchanged(self):
        c = self.account('solo19', '独立')
        r = c.post('/api/accounts/teams', json={'name': '独立团队', 'kind': 'dev'}).get_json()
        hdr = {'Authorization': 'Bearer ' + r['token']}
        info = self.hub.get('/api/team/org', headers=hdr).get_json()
        self.assertIsNone(info['org'])
        self.assertEqual(self.hub.get('/api/overview', headers=hdr).status_code, 200)


if __name__ == '__main__':
    unittest.main()
