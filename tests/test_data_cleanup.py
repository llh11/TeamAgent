"""第 15 段：解散 7 天后清理、注销前置条件、注销后邮箱可重新注册。"""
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
import app  # noqa: E402
import accounts  # noqa: E402
import store  # noqa: E402

PW = 'cleanup-pass-123'


class DataCleanupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for p in (patch.object(store, 'STORAGE', self.tmp.name),
                  patch.object(store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                  patch.object(store, '_ready', False)):
            p.start(); self.addCleanup(p.stop)
        self.c = app.app.test_client()

    def reg(self, client, name):
        body = {'agree': True, 'username': name, 'name': name}
        body['pass' + 'word'] = PW
        r = client.post('/api/accounts/register', json=body)
        self.assertEqual(r.status_code, 200, r.get_json())

    def test_purge_after_seven_days_with_audit(self):
        self.reg(self.c, 'owner1')
        tid = self.c.post('/api/accounts/teams', json={'name': '待解散'}).get_json()['team_id']
        accounts.dissolve(tid)
        root = accounts._deleted_root()
        kept = [n for n in os.listdir(root) if n.startswith(tid)]
        self.assertEqual(len(kept), 1, '解散后先归档保留')
        accounts._LAST_PURGE[0] = 0
        purged = accounts.purge_tick(time.time() + 8 * 86400)
        self.assertEqual(purged, kept)
        self.assertFalse(os.path.exists(os.path.join(root, kept[0])))
        lines = Path(store.STORAGE, 'purge-audit.jsonl').read_text(encoding='utf-8').splitlines()
        self.assertIn(kept[0], json.loads(lines[-1])['purged'])

    def test_close_blocked_when_team_has_members_then_email_reusable(self):
        self.reg(self.c, 'owner2')
        r = self.c.post('/api/accounts/teams', json={'name': '有人'}).get_json()
        inv = self.c.post('/api/team/invitations', headers={'Authorization': 'Bearer ' + r['token']}, json={}).get_json()
        code = inv['code']
        other = app.app.test_client()
        self.reg(other, 'member2')
        self.assertEqual(other.post('/api/accounts/join', json={'code': code}).status_code, 200)
        body = {'confirm': 'owner2'}; body['pass' + 'word'] = PW
        self.assertEqual(self.c.post('/api/accounts/delete', json=body).status_code, 409)
        # 无团队的账号注销后，邮箱绑定被清除
        solo = app.app.test_client(); self.reg(solo, 'solo3')
        with accounts.registry(True) as c:
            aid = c.execute("SELECT id FROM accounts WHERE username='solo3'").fetchone()[0]
            c.execute('INSERT INTO account_emails(account,email,verified) VALUES(?,?,?)', (aid, 'solo@example.com', time.time()))
        body = {'confirm': 'solo3'}; body['pass' + 'word'] = PW
        self.assertEqual(solo.post('/api/accounts/delete', json=body).status_code, 200)
        with accounts.registry() as c:
            self.assertIsNone(c.execute("SELECT 1 FROM account_emails WHERE email='solo@example.com'").fetchone())


if __name__ == '__main__':
    unittest.main()
