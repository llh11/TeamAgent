"""自主注销：团队所有者注销团队、账号持有人注销账号。真实注册表 + 团队数据库 + Flask 测试客户端。"""
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT), str(ROOT / 'shared')]
import app, store, accounts


class Closure(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for obj, key, val in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', str(Path(self.tmp.name) / 'hub.sqlite3')),
                              (store, '_ready', False), (store, '_tenant_ready', set())]:
            p = patch.object(obj, key, val); p.start(); self.addCleanup(p.stop)
        p = patch.dict(app.app.config, TESTING=True); p.start(); self.addCleanup(p.stop)

    def user(self, name):
        c = app.app.test_client()
        r = c.post('/api/accounts/register', json={'agree': True, 'username': name, 'name': name, 'password': 'password1234'})
        self.assertEqual(r.status_code, 200, r.get_json())
        return c

    def team(self, c, name):
        r = c.post('/api/accounts/teams', json={'name': name}).get_json()
        return r['team_id'], r['token']

    def join(self, owner_client, owner_token, c):
        code = owner_client.post('/api/team/invitations', json={}, headers={'Authorization': 'Bearer ' + owner_token}).get_json()['code']
        return c.post('/api/accounts/join', json={'code': code}).get_json()['token']

    def call(self, c, path, body=None, token=None, status=200):
        r = c.open(path, method='GET' if body is None else 'POST', json=body, headers={'Authorization': 'Bearer ' + token} if token else {})
        self.assertEqual(r.status_code, status, (path, r.get_json()))
        return r.get_json()

    def test_owner_dissolves_team_and_all_tokens_stop_working(self):
        a, b = self.user('alice'), self.user('bob')
        tid, ta = self.team(a, '研发组')
        tb = self.join(a, ta, b)
        self.call(b, '/api/team/dissolve', {'confirm': '研发组', 'password': 'password1234'}, tb, 403)    # 非所有者
        self.call(a, '/api/team/dissolve', {'confirm': '研发', 'password': 'password1234'}, ta, 400)      # 名称不完整
        self.call(a, '/api/team/dissolve', {'confirm': '研发组', 'password': 'wrong-password'}, ta, 403)  # 密码错误
        self.assertEqual(self.call(a, '/api/team/dissolve', {'confirm': '研发组', 'password': 'password1234'}, ta)['team'], '研发组')
        for c, t in ((a, ta), (b, tb)):
            self.call(c, '/api/overview', token=t, status=401)
        self.assertEqual(self.call(b, '/api/accounts/teams')['teams'], [])
        self.assertFalse(os.path.exists(os.path.dirname(store.database_path(tid))))
        self.assertTrue(any(n.startswith(tid) for n in os.listdir(Path(self.tmp.name) / 'deleted')))
        self.call(a, '/api/accounts/me')                      # 账号本身保留

    def test_legacy_team_cannot_be_dissolved(self):
        a = self.user('carol')
        store.run("INSERT INTO members(name,role,token,created_at) VALUES('carol','admin','tm_legacy',?)", (time.time(),))
        with accounts.registry(True) as c:
            c.execute("INSERT INTO memberships VALUES('legacy',(SELECT id FROM accounts WHERE username='carol'),1)")
        self.call(a, '/api/team/dissolve', {'confirm': '未命名项目', 'password': 'password1234'}, 'tm_legacy', 403)
        self.assertTrue(store.database_exists(store.DB_PATH))
        self.assertIsNotNone(store.row("SELECT id FROM members WHERE token='tm_legacy'"))

    def test_account_deletion_plan_blocks_then_dissolves_solo_and_leaves_others(self):
        a, b = self.user('dave'), self.user('erin')
        _, ta = self.team(a, '多人团队')
        tb_in_a = self.join(a, ta, b)
        solo, tsolo = self.team(b, '个人团队')
        plan = self.call(a, '/api/accounts/closure')
        self.assertEqual([i['name'] for i in plan['blocked']], ['多人团队'])
        self.call(a, '/api/accounts/delete', {'confirm': 'dave', 'password': 'password1234'}, status=409)
        plan = self.call(b, '/api/accounts/closure')
        self.assertEqual(([i['name'] for i in plan['dissolve']], [i['name'] for i in plan['leave']]), (['个人团队'], ['多人团队']))
        self.call(b, '/api/accounts/delete', {'confirm': 'erin', 'password': 'nope-nope-nope'}, status=403)
        self.call(b, '/api/accounts/delete', {'confirm': 'ERIN?', 'password': 'password1234'}, status=400)
        r = b.post('/api/accounts/delete', json={'confirm': 'erin', 'password': 'password1234'})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertIn('hub_account=;', r.headers.get('Set-Cookie', ''))
        self.call(b, '/api/overview', token=tsolo, status=401)
        self.call(b, '/api/overview', token=tb_in_a, status=401)
        members = self.call(a, '/api/team', token=ta)['members']
        self.assertEqual([m['name'] for m in members], ['dave'])           # erin 已被移出，历史保留在库中
        self.call(app.app.test_client(), '/api/accounts/login', {'username': 'erin', 'password': 'password1234'}, status=401)
        self.assertEqual(self.call(a, '/api/accounts/closure')['blocked'], [])   # 其他成员离开后不再阻止

    def test_tokens_fail_even_if_folder_cannot_be_moved_yet(self):
        a = self.user('frank')
        tid, ta = self.team(a, '占用团队')
        with patch.object(accounts.os, 'replace', side_effect=PermissionError('busy')), patch.object(accounts.time, 'sleep'):
            self.call(a, '/api/team/dissolve', {'confirm': '占用团队', 'password': 'password1234'}, ta)
        self.call(a, '/api/overview', token=ta, status=401)
        self.assertTrue(os.path.isdir(os.path.dirname(store.database_path(tid))))
        accounts.purge_deleted()                                    # 之后的清理补做移动
        self.assertFalse(os.path.exists(os.path.dirname(store.database_path(tid))))

    def test_purge_removes_only_expired_archives(self):
        root = Path(self.tmp.name) / 'deleted'
        (root / 'old').mkdir(parents=True); (root / 'new').mkdir()
        old = time.time() - (accounts.RETAIN_DAYS + 1) * 86400
        os.utime(root / 'old', (old, old))
        accounts.purge_deleted()
        self.assertEqual(sorted(os.listdir(root)), ['new'])


if __name__ == '__main__':
    unittest.main()
