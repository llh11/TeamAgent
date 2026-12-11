"""第 04 段：邀请落地页预览、明确错误码、重复使用幂等。"""
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT)]

import store  # noqa: E402
from app import app  # noqa: E402
import accounts  # noqa: E402

PW = 'Invite-test-pass-1'


class InvitationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self._saved = (store.STORAGE, store.DB_PATH)
        store.STORAGE = self.tmp.name
        store.DB_PATH = str(Path(self.tmp.name) / 'hub.sqlite3')
        accounts._initialized_dbs.clear()
        app.testing = True
        self.owner = app.test_client()
        self.guest = app.test_client()
        self._register(self.owner, 'inv_owner')
        self._register(self.guest, 'inv_guest')
        team = self.owner.post('/api/accounts/teams', json={'name': '邀请验收队', 'kind': 'dev'}).get_json()
        self.hdr = {'Authorization': 'Bearer ' + team['token']}

    def tearDown(self):
        store.STORAGE, store.DB_PATH = self._saved
        accounts._initialized_dbs.clear()
        self.tmp.cleanup()

    def _register(self, client, name):
        r = client.post('/api/accounts/register', json={'agree': True, 'username': name + str(time.time_ns())[-6:], 'name': name, 'password': PW})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))

    def _invite(self):
        r = self.owner.post('/api/team/invitations', headers=self.hdr, json={'label': '测试'}).get_json()
        return r['id'], r['code']

    def test_preview_shows_team_inviter_and_count_without_token(self):
        _, code = self._invite()
        p = app.test_client().get('/api/invitations/preview', query_string={'code': code}).get_json()
        self.assertTrue(p['ok'])
        self.assertEqual(p['team_name'], '邀请验收队')
        self.assertEqual(p['inviter'], 'inv_owner')
        self.assertEqual(p['member_count'], 1)
        self.assertNotIn('token', p)

    def test_unknown_code_returns_not_found_code(self):
        r = app.test_client().get('/api/invitations/preview', query_string={'code': 'no-such-code'})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.get_json()['reason_code'], 'invite_not_found')

    def test_revoked_and_expired_have_distinct_codes(self):
        iid, code = self._invite()
        self.owner.post(f'/api/team/invitations/{iid}/revoke', headers=self.hdr, json={})
        r = self.guest.post('/api/accounts/join', json={'code': code})
        self.assertEqual(r.get_json()['reason_code'], 'invite_revoked')
        self.assertIn('请联系邀请你的人', r.get_json()['error'])
        _, code2 = self._invite()
        with accounts.registry(True) as c:
            c.execute('UPDATE invitations SET expires=? WHERE hash=?', (time.time() - 1, accounts.digest(code2)))
        r = self.guest.post('/api/accounts/join', json={'code': code2})
        self.assertEqual(r.get_json()['reason_code'], 'invite_expired')

    def test_used_link_rejected_for_others_but_idempotent_for_member(self):
        _, code = self._invite()
        first = self.guest.post('/api/accounts/join', json={'code': code}).get_json()
        self.assertTrue(first['ok'])
        again = self.guest.post('/api/accounts/join', json={'code': code}).get_json()
        self.assertTrue(again['ok'])
        self.assertTrue(again['already'])
        third = app.test_client()
        self._register(third, 'inv_third')
        r = third.post('/api/accounts/join', json={'code': code})
        self.assertEqual(r.get_json()['reason_code'], 'invite_used')
        p = self.guest.get('/api/invitations/preview', query_string={'code': code}).get_json()
        self.assertTrue(p['ok'] and p['already_member'])


if __name__ == '__main__':
    unittest.main()
