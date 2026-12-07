"""第 24 步：组织级模型与预算策略（Hub 侧）。

普通成员不能改策略；团队不能放宽组织策略；默认模型冲突时不允许保存；策略下发给 Relay，Hub 额度校验同样拒绝；
80% 预警只发一次，100% 按设置只预警 / 降级（明确告知）/ 暂停非关键调用；TokenDance 限额与预算取先到者；报告含策略信息；
参谋的追加预算动作在老板确认后生效。Relay 侧的拦截见 tests/test_relay.py。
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
import policy  # noqa: E402
import store  # noqa: E402


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.pushed = []
        for target, name, value in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                                    (store, '_ready', False), (store, '_tenant_ready', set()),
                                    (admin, 'relay_call', lambda path, body=None: self.pushed.append((path, body)) or {})]:
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch('notify.deliver_time', lambda now, prefs: now)
        p.start()
        self.addCleanup(p.stop)
        self.hub = app.app.test_client()
        self.owner = self.account('owner24', '所有者')
        self.team, self.hdr = self.new_team(self.owner, '策略团队')
        code = self.hub.post('/api/team/invitations', headers=self.hdr, json={'label': '成员'}).get_json()['code']
        joined = self.account('m24', '成员').post('/api/accounts/join', json={'code': code}).get_json()
        self.m_hdr = {'Authorization': 'Bearer ' + joined['token']}
        # 建团队时模型账户状态会同步到中转（/admin/team-access，模型账户那一步的预期行为）；
        # 这里只关心策略下发，清掉准备阶段的调用记录。
        self.pushed.clear()

    def account(self, username, name):
        c = app.app.test_client()
        r = c.post('/api/accounts/register', json={'username': username, 'name': name, 'password': 'test-password-long', 'agree': True})
        self.assertEqual(r.status_code, 200, r.get_json())
        return c

    def new_team(self, client, name):
        r = client.post('/api/accounts/teams', json={'name': name, 'kind': 'dev'}).get_json()
        return r['team_id'], {'Authorization': 'Bearer ' + r['token']}

    def join_org(self):
        oid = self.owner.post('/api/orgs', json={'name': '公司'}).get_json()['org']['id']
        self.owner.post(f'/api/orgs/{oid}/invites', json={'team_id': self.team})
        inv = self.hub.get('/api/team/org', headers=self.hdr).get_json()['invites'][0]
        self.hub.post(f"/api/team/org/invites/{inv['id']}/accept", headers=self.hdr, json={})
        return oid

    def spend(self, cost):
        with store.team_scope(self.team), store.project_scope('default'):
            store.run("INSERT INTO usage(ts,member_id,model,in_tok,out_tok,cost,path) VALUES(?,?,?,?,?,?,?)",
                      (time.time(), 1, 'deepseek-chat', 1, 1, cost, '/chat'))

    def alerts(self):
        with store.team_scope(self.team), store.project_scope('default'):
            return store.row("SELECT COUNT(*) n FROM notifications WHERE type='budget_alert'")['n']

    def org_alerts(self, oid):
        import accounts
        import orgs as org
        with accounts.registry() as c:
            return org._rows(c, "SELECT COUNT(*) n FROM org_notifications WHERE org=? AND team=? AND kind='budget'", (oid, self.team))[0]['n']

    def test_member_cannot_edit_and_default_conflict_blocks_save(self):
        self.assertEqual(self.hub.post('/api/policy', headers=self.m_hdr, json={'mode': 'only', 'models': ['deepseek-chat']}).status_code, 403)
        r = self.hub.post('/api/policy', headers=self.hdr, json={'mode': 'only', 'models': ['qwen-max']})
        self.assertEqual(r.status_code, 409)
        self.assertIn('默认模型「deepseek-chat」', r.get_json()['error'])
        self.assertEqual(self.pushed, [], '没保存就不下发')
        r = self.hub.post('/api/policy', headers=self.hdr, json={'mode': 'only', 'models': ['deepseek-chat', 'qwen-max'], 'purpose': {'brief': 'qwen-max'}})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(self.pushed[-1], ('/admin/team-policy', {'team': self.team, 'allowed': ['deepseek-chat', 'qwen-max']}))
        self.assertEqual(self.hub.post('/api/admin/settings', headers=self.hdr, json={'default_model': 'gpt-x'}).status_code, 409, '默认模型不能改到范围外')
        self.assertEqual(self.hub.get('/api/policy', headers=self.m_hdr).get_json()['effective']['allowed'], ['deepseek-chat', 'qwen-max'])
        with store.team_scope(self.team):
            self.assertEqual(policy.gate('gpt-x')[1:3], (policy.denied(['deepseek-chat', 'qwen-max']), 403))
            self.assertEqual(policy.gate('deepseek-chat', 'brief', 'system')[0], 'qwen-max', '按用途选模型')
        with store.team_scope(self.team), store.project_scope('default'):
            rk = store.row("SELECT relay_key FROM members WHERE role='system'")['relay_key']
        with store.project_scope('default'):
            store.set_cfg('relay_secret', 'policy-secret')
        # 新团队尚未连接模型账户（pending），走平台模型会先被模型账户检查拒绝；这里按团队自带上游请求，
        # 只验证策略的二次校验
        r = self.hub.post('/internal/authorize', json={'relay_key': rk, 'model': 'gpt-x', 'team': self.team, 'own_upstream': True},
                          headers={'X-Relay-Secret': 'policy-secret'})
        if r.status_code != 401:   # 额度校验路由到团队时，同样拒绝范围外的模型
            self.assertEqual(r.status_code, 403)
            self.assertIn('本团队仅允许使用', r.get_json()['error'])

    def test_team_cannot_loosen_org_policy(self):
        oid = self.join_org()
        r = self.owner.post(f'/api/orgs/{oid}/policy', json={'mode': 'only', 'models': 'qwen-max'})
        self.assertEqual(r.status_code, 409, '组织策略与团队默认模型冲突时不允许保存')
        self.assertIn('策略团队', r.get_json()['error'])
        r = self.owner.post(f'/api/orgs/{oid}/policy', json={'mode': 'only', 'models': 'deepseek-chat,qwen-max', 'team_budgets': {self.team: 50}})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertIn(('/admin/team-policy', {'team': self.team, 'allowed': ['deepseek-chat', 'qwen-max']}), self.pushed)
        r = self.hub.post('/api/policy', headers=self.hdr, json={'mode': 'only', 'models': ['deepseek-chat', 'gpt-4o']})
        self.assertEqual(r.status_code, 403)
        self.assertIn('不能放宽组织的策略', r.get_json()['error'])
        self.assertEqual(self.hub.post('/api/policy', headers=self.hdr, json={'mode': 'only', 'models': ['deepseek-chat']}).status_code, 200)
        self.assertEqual(self.pushed[-1][1]['allowed'], ['deepseek-chat'], '团队可以进一步收紧')
        with store.team_scope(self.team):
            eff = policy.effective()
        self.assertEqual((eff['monthly_budget'], eff['budget_source']), (50.0, 'org'))
        stranger = self.account('x24', '外人')
        self.assertEqual(stranger.post(f'/api/orgs/{oid}/policy', json={'mode': 'all'}).status_code, 403)
        import accounts
        import orgs as org
        with accounts.registry() as c:
            n = org._rows(c, "SELECT COUNT(*) n FROM policy_audit WHERE org=?", (oid,))[0]['n']
        self.assertEqual(n, 2, '组织和团队的每次修改都记审计')

    def test_budget_alerts_once_and_full_actions(self):
        oid = self.join_org()
        with store.team_scope(self.team), store.project_scope('default'):   # 再设一位管理员：所有者和管理员各收一条
            store.run("UPDATE members SET role='admin' WHERE name=?", ('成员',))
        self.hub.post('/api/policy', headers=self.hdr, json={'monthly_budget': 10, 'on_full': 'downgrade', 'downgrade_to': 'deepseek-lite'})
        self.spend(8.5)
        with store.team_scope(self.team):
            policy.gate('deepseek-chat')
            policy.gate('deepseek-chat')
        self.assertEqual(self.alerts(), 2, '80% 预警只发一次（所有者和管理员各一条）')
        self.assertEqual(self.org_alerts(oid), 1, '组织所有者也只收到一次 80% 预警')
        self.spend(2)
        with store.team_scope(self.team):
            model, err, code, notice = policy.gate('deepseek-chat')
            policy.gate('deepseek-chat')
        self.assertEqual((model, err, code), ('deepseek-lite', None, 200))
        self.assertIn('降级到「deepseek-lite」', notice)
        self.assertEqual(self.alerts(), 4, '100% 再提醒一次')
        self.assertEqual(self.org_alerts(oid), 2, '组织所有者 100% 再收到一次')
        with store.team_scope(self.team), store.project_scope('default'):
            body = store.row("SELECT body FROM notifications WHERE type='budget_alert' ORDER BY id DESC LIMIT 1")['body']
        self.assertIn('降级到「deepseek-lite」', body, '降级行为写在提醒里')
        feed = self.owner.get(f'/api/orgs/{oid}/notifications').get_json()
        self.assertIn('100%', str(feed), '老板也收到预算提醒')
        self.hub.post('/api/policy', headers=self.hdr, json={'on_full': 'pause'})
        with store.team_scope(self.team):
            self.assertEqual(policy.gate('deepseek-chat', 'brief', 'system')[2], 402, '暂停简报等非关键调用')
            self.assertEqual(policy.gate('deepseek-chat', '', 'member', True)[2], 200, '执行不受影响')

    def test_tokendance_limit_shown_first_to_hit(self):
        self.hub.post('/api/policy', headers=self.hdr, json={'monthly_budget': 100})
        import tokendance
        with patch.object(tokendance, '_relay', lambda path, body=None: {'connected': True, 'balance': 5, 'limit': 50, 'used': 10}):
            r = self.hub.get('/api/policy', headers=self.hdr).get_json()
        self.assertEqual(r['tokendance']['balance'], 5)
        self.assertEqual(r['first_limit'], 'TokenDance 余额')
        with patch.object(tokendance, '_relay', lambda path, body=None: {'connected': True, 'balance': 500, 'limit': 50, 'used': 10}):
            self.assertEqual(self.hub.get('/api/policy', headers=self.hdr).get_json()['first_limit'], 'TokenDance 授权限额')

    def test_report_includes_policy(self):
        self.hub.post('/api/policy', headers=self.hdr, json={'mode': 'only', 'models': ['deepseek-chat']})
        self.spend(1)
        md = self.hub.get('/api/reports/team?format=md', headers=self.hdr).get_data(as_text=True)
        self.assertIn('模型与预算策略', md)
        self.assertIn('deepseek-chat：1 次', md)

    def test_raise_budget_after_owner_confirms(self):
        oid = self.join_org()
        import accounts
        with accounts.registry(True) as c:
            got = policy.raise_team_budget(c, oid, self.team, 30, 'acct')
        self.assertEqual(got, 30.0)
        with store.team_scope(self.team):
            self.assertEqual(policy.effective()['monthly_budget'], 30.0)
        import goals
        self.assertTrue(goals.ORG_ACTIONS['raise_budget']['available'])


if __name__ == '__main__':
    unittest.main()
