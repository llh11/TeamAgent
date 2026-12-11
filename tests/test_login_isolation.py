"""Token login and account login are independent.

The original token-only team is never discoverable or reachable from accounts. Teams created
by accounts also accept member tokens, and can be joined only with an invitation or a token.
"""
import sys
import time
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import test_accounts_chat as base
import accounts
import store


class LoginIsolation(unittest.TestCase):
    setUp = base.AccountsChatTests.setUp
    member = base.AccountsChatTests.member
    register = base.AccountsChatTests.register
    create = base.AccountsChatTests.create

    def test_token_team_hidden_from_accounts(self):
        self.register(self.a, 'alice', '甲')
        self.assertEqual(self.a.post('/api/team/link-account', json={}, headers=self.oldhdr).status_code, 403)
        # Even a link record created before this rule must not make the token team discoverable.
        with accounts.registry(True) as c:
            aid = c.execute("SELECT id FROM accounts WHERE username='alice'").fetchone()['id']
            c.execute('INSERT INTO memberships VALUES(?,?,?)', ('legacy', aid, self.legacy))
        self.assertEqual(self.a.get('/api/accounts/teams').json['teams'], [])
        self.assertEqual(self.a.post('/api/accounts/enter', json=dict(team_id='legacy')).status_code, 403)
        # The token team cannot hand out account invitations, and old ones no longer work.
        self.assertEqual(self.a.post('/api/team/invitations', json={}, headers=self.oldhdr).status_code, 403)
        self.assertEqual(self.a.get('/api/team/invitations', headers=self.oldhdr).json['invitations'], [])
        with accounts.registry(True) as c:
            c.execute('INSERT INTO invitations(team,hash,label,expires,created) VALUES(?,?,?,?,?)',
                      ('legacy', accounts.digest('old-invite'), 'old', time.time() + 3600, time.time()))
        self.register(self.b, 'bob', '乙')
        self.assertIn(self.b.post('/api/accounts/join', json=dict(code='old-invite')).status_code, (404, 410))   # 第 04 段：找不到 404，已失效 410
        self.assertEqual(self.b.get('/api/accounts/teams').json['teams'], [])
        # Token login itself is unchanged.
        team = self.a.get('/api/team', headers=self.oldhdr).json
        self.assertTrue(team['token_only'])
        self.assertEqual(self.a.get('/api/overview', headers=self.oldhdr).status_code, 200)

    def test_account_team_supports_token_login_and_invite_only_join(self):
        self.register(self.a, 'alice', '甲')
        tid, hdr = self.create(self.a, '公开账号团队')
        token = hdr['Authorization'].split()[1]
        self.assertTrue(token.startswith('tm_' + tid + '_'))
        # A fresh client without any account session enters with the member token alone.
        anonymous = base.app.app.test_client()
        self.assertEqual(anonymous.get('/api/overview', headers=hdr).status_code, 200)
        self.assertFalse(anonymous.get('/api/team', headers=hdr).json['token_only'])
        # Another account cannot discover or enter the team without an invitation or token.
        self.register(self.b, 'bob', '乙')
        self.assertEqual(self.b.get('/api/accounts/teams').json['teams'], [])
        self.assertEqual(self.b.post('/api/accounts/enter', json=dict(team_id=tid)).status_code, 403)
        self.assertIn(self.b.post('/api/accounts/join', json=dict(code='guess')).status_code, (404, 410))   # 第 04 段：找不到 404，已失效 410
        code = self.a.post('/api/team/invitations', json={}, headers=hdr).json['code']
        joined = self.b.post('/api/accounts/join', json=dict(code=code)).json
        self.assertEqual(joined['team_id'], tid)
        self.assertEqual([t['id'] for t in self.b.get('/api/accounts/teams').json['teams']], [tid])
        # The joined member can also log in by token, independently of the account session.
        self.assertEqual(anonymous.get('/api/overview', headers={'Authorization': 'Bearer ' + joined['token']}).status_code, 200)
        # An invitation is single use.
        self.register(self.a, 'carol', '丙')
        self.assertIn(self.a.post('/api/accounts/join', json=dict(code=code)).status_code, (404, 410))   # 第 04 段：找不到 404，已失效 410


if __name__ == '__main__':
    unittest.main()
