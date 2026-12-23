"""4.3.2：接口不重名、同一次请求内的读取缓存、空闲团队降低扫描频率、费用页轮询不再执行建表语句。"""
import collections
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
import budget  # noqa: E402
import recovery  # noqa: E402
import store  # noqa: E402
from shared import mysql_backend  # noqa: E402


class SpeedTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for target, name, value in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                                    (store, '_ready', False), (store, '_tenant_ready', set()),
                                    (admin, 'relay_call', lambda *a, **k: {})]:
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        c = app.app.test_client()
        r = c.post('/api/accounts/register', json={'username': 'speed43', 'name': '林溪', 'password': 'test-password-long', 'agree': True})
        self.assertEqual(r.status_code, 200, r.get_json())
        r = c.post('/api/accounts/teams', json={'name': '团队', 'kind': 'general'}).get_json()
        self.c, self.tid, self.h = c, r['team_id'], {'Authorization': 'Bearer ' + r['token']}

    def test_agent_cards_and_device_list_are_separate(self):
        self.assertEqual(self.c.post('/api/features', json={'features': {'org_view': True}}, headers=self.h).status_code, 200)
        self.assertIn('agents', self.c.get('/api/agents/cards', headers=self.h).get_json())
        self.assertIn('nodes', self.c.get('/api/agents', headers=self.h).get_json())

    def test_new_team_can_open_every_page(self):
        """新团队打开全部功能后，每个不带参数的读取接口都不能返回 500。"""
        import features
        with store.team_scope('legacy'):
            store.set_cfg('relay_url', 'https://relay.example/v1')   # 安装包接口需要中转地址
        for f in features.FEATURES:
            if not f.get('site') and not f.get('project_kind'):
                self.c.post('/api/features', json={'features': {f['key']: True}}, headers=self.h)
        oid = self.c.post('/api/orgs', json={'name': '组织', 'team_ids': [self.tid]}).get_json()['org']['id']
        paths = [r.rule for r in app.app.url_map.iter_rules() if 'GET' in r.methods and r.rule.startswith('/api/')]
        bad = []
        for rule in sorted(set(paths)):
            path = rule.replace('<oid>', oid)
            if '<' in path or 'stream' in path:
                continue
            r = self.c.get(path, headers=self.h if '/orgs' not in path else {})
            if r.status_code == 500:
                bad.append(path)
            r.close()
        self.assertEqual(bad, [])

    def test_config_write_is_visible_in_same_request(self):
        with store.team_scope(self.tid), store.memo():
            store.set_cfg('project_name', '甲')
            self.assertEqual(store.conf()['project_name'], '甲')
            store.set_cfg('project_name', '乙')
            self.assertEqual(store.conf()['project_name'], '乙')
            with store.tx() as db:
                store.set_cfg_in_tx(db, 'project_name', '丙')
                self.assertEqual(store.conf()['project_name'], '乙')   # 未提交前其他连接看不到
            self.assertEqual(store.conf()['project_name'], '丙')

    def test_repeated_reads_query_once_and_results_are_independent(self):
        seen = collections.Counter()
        real = store.rows
        with store.team_scope(self.tid):
            store.conf()
            with patch.object(store, 'rows', side_effect=lambda sql, args=(): (seen.update([(store.team_id(), sql)]), real(sql, args))[1]), store.memo():
                store.conf()['project_name'] = '被调用方改动'
                self.assertNotEqual(store.conf()['project_name'], '被调用方改动')
        self.assertEqual(max(seen.values()), 1)

    def test_idle_teams_are_scanned_less_often(self):
        with patch.object(recovery, '_scanned', {}), patch.object(store, '_last_active', {'busy': 995.0}):
            self.assertTrue(all(recovery._due(t, i, 1000.0) for i, t in enumerate(['legacy', 'busy', 'idle'])))
            got = {t: sum(recovery._due(t, i, 1000.0 + 10 * k) for k in range(1, 13)) for i, t in enumerate(['legacy', 'busy', 'idle'])}
        self.assertEqual((got['legacy'], got['busy']), (12, 12))
        self.assertEqual(got['idle'], 2)

    def test_requests_mark_team_active_but_background_scan_does_not(self):
        store._last_active.pop(self.tid, None)
        token = store._background.set(True)
        try:
            with store.team_scope(self.tid):
                store.set_cfg('project_name', '后台')
        finally:
            store._background.reset(token)
        self.assertNotIn(self.tid, store._last_active)
        self.c.get('/api/budget', headers=self.h)
        self.assertIn(self.tid, store._last_active)

    def test_budget_summary_has_no_ddl_and_matches_ledger(self):
        with store.team_scope(self.tid), store.project_scope('default'):
            for mid, cost, payer in ((1, 1.25, None), (1, 2, None), (2, 3, None), (1, 9, 'credit:1')):
                store.run('INSERT INTO usage(ts,member_id,model,in_tok,out_tok,cost,path,payer) VALUES(?,?,?,?,?,?,?,?)', (time.time(), mid, 'm', 1, 1, cost, '/x', payer))
            with store.tx() as db:
                db.execute('INSERT INTO budget_reservations(request_id,member_id,amount,created,expires) VALUES(?,?,?,?,?)', ('r1', 1, .5, time.time(), time.time() + 60))
                want = {m: budget.ledger(db, m) for m in (1, 2)}
            sent = []
            real = mysql_backend.Connection._raw
            with patch.object(mysql_backend.Connection, '_raw', lambda s, sql, *a, **k: (sent.append(sql), real(s, sql, *a, **k))[1]):
                got = {m['id']: m for m in budget.summary()['members']}
        for m in (1, 2):
            self.assertAlmostEqual(got[m]['spent_cny'], want[m]['member_used'])
            self.assertAlmostEqual(got[m]['reserved_cny'], want[m]['member_reserved'])
        self.assertEqual([s for s in sent if re.match(r'(?i)(create|alter|drop)', s)], [])

    def test_failed_transaction_releases_nothing(self):
        """释放预占和写入用量在同一事务：中途失败时预占仍在。"""
        with store.team_scope(self.tid), store.project_scope('default'):
            with store.tx() as db:
                db.execute('INSERT INTO budget_reservations(request_id,member_id,amount,created,expires) VALUES(?,?,?,?,?)', ('r2', 1, .5, time.time(), time.time() + 60))
            with self.assertRaises(RuntimeError), store.tx() as db:
                budget._release(self.tid, 1, 'r2', db)
                raise RuntimeError
            self.assertEqual(store.row('SELECT COUNT(*) n FROM budget_reservations')['n'], 1)


def test_no_two_handlers_share_a_route():
    """同一个地址注册两次时后一个永远不会被调用（AI 助手卡片曾因此一直读取失败）。"""
    seen = collections.defaultdict(list)
    for r in app.app.url_map.iter_rules():
        for m in r.methods - {'HEAD', 'OPTIONS'}:
            seen[(m, re.sub(r'<[^>]+>', '<>', r.rule))].append(r.endpoint)
    assert {k: v for k, v in seen.items() if len(v) > 1} == {}
