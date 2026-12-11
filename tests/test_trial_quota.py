"""第 07 段：pending 团队不用 AI 的功能照常可用；体验额度领取一次、全站上限、每日建团队上限。"""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]
import admin  # noqa: E402
import app  # noqa: E402
import store  # noqa: E402
import platform_admin  # noqa: E402
import model_account  # noqa: E402


class TrialQuotaTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        for target, name, value in [(store, 'STORAGE', tmp.name), (store, 'DB_PATH', os.path.join(tmp.name, 'hub.sqlite3')),
                                    (store, '_ready', False), (store, '_tenant_ready', set()),
                                    (admin, 'relay_call', lambda *a, **k: {}),
                                    (model_account, 'trial_switch', lambda: True)]:
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.c = app.app.test_client()
        r = self.c.post('/api/accounts/register', json={'username': 'trial_owner', 'name': '负责人',
                                                        'password': 'test-password-long', 'agree': True})
        self.assertEqual(r.status_code, 200, r.get_json())

    def team(self, name='活动组'):
        r = self.c.post('/api/accounts/teams', json={'name': name}).get_json()
        self.assertTrue(r.get('ok'), r)
        return {'Authorization': 'Bearer ' + r['token']}

    def test_pending_team_can_do_non_ai_work(self):
        h = self.team()
        r = self.c.post('/api/human/tasks', headers=h, json={'title': '订场地', 'criteria': '场地确认'})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(self.c.post('/api/team/invitations', headers=h, json={}).status_code, 200)
        self.assertTrue(self.c.get('/api/model-account', headers=h).get_json()['blocked'])

    def test_claim_once_per_account(self):
        h = self.team()
        self.assertEqual(self.c.post('/api/model-account/platform-trial', headers=h, json={}).status_code, 200)
        h2 = self.team('第二个团队')
        r = self.c.post('/api/model-account/platform-trial', headers=h2, json={})
        self.assertEqual(r.get_json()['reason_code'], 'trial_claimed')

    def test_site_cap_stops_new_grants(self):
        h = self.team()
        with patch.object(platform_admin, 'trial_stats', lambda now=None: {'capped': True}):
            r = self.c.post('/api/model-account/platform-trial', headers=h, json={})
        self.assertEqual(r.get_json()['reason_code'], 'trial_capped')

    def test_daily_team_limit(self):
        cap = int(platform_admin.policy()['teams_per_account_day'])
        for i in range(cap):
            self.team(f'团队{i}')
        r = self.c.post('/api/accounts/teams', json={'name': '超出'})
        self.assertEqual(r.get_json()['reason_code'], 'team_daily_limit')

    def test_duplicate_team_trial_integrity_error_returns_409(self):
        import sqlite3
        import accounts
        import model_account
        team_id = self.c.post('/api/accounts/teams', json={'name': '并发队'}).get_json()['team_id']
        real_reg = accounts.registry
        def _race_reg(write=False):
            if write:
                raise sqlite3.IntegrityError('UNIQUE constraint failed')
            return real_reg(write)
        with store.team_scope(team_id), app.app.test_request_context('/api/model-account/platform-trial'):
            with patch.object(accounts, 'registry', side_effect=_race_reg):
                resp = model_account.claim_trial()
        self.assertIsNotNone(resp)
        body, status = resp
        self.assertEqual(status, 409)
        self.assertEqual(body.get_json()['reason_code'], 'trial_claimed')


if __name__ == '__main__':
    unittest.main()
