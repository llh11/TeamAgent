"""预算：检查与预占原子化、预占金额按单价估算、authorize 与 summary 口径一致。"""
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT / 'shared')]
import app, store, budget  # noqa: E402

SECRET = 'budget-test-secret'
HDR = {'X-Relay-Secret': SECRET}


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for obj, key, val in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', str(Path(self.tmp.name) / 'hub.sqlite3')),
                              (store, '_ready', False), (store, '_tenant_ready', set())]:
            p = patch.object(obj, key, val); p.start(); self.addCleanup(p.stop)
        p = patch.dict(app.app.config, TESTING=True); p.start(); self.addCleanup(p.stop)
        store.set_cfg('relay_secret', SECRET)
        store.set_cfg('total_budget', 100000)
        store.set_cfg('prices', {'m': {'input': 2, 'output': 4, 'enabled': True}})
        store.run("INSERT INTO members(name,role,token,relay_key,budget_cny,created_at) VALUES('甲','member','tm_a','rk_a',10.05,?)", (time.time(),))
        # 每次预占 = (8000*2 + 1_000_000*4)/1e6 = 4.016 元，额度 10.05 元只够 2 次
        self.body = {'relay_key': 'rk_a', 'model': 'm', 'max_tokens': 1_000_000}

    def test_concurrent_authorize_never_overdraws(self):
        codes, lock = [], threading.Lock()
        start = threading.Barrier(24)

        def call():
            c = app.app.test_client()
            start.wait()
            r = c.post('/internal/authorize', json=self.body, headers=HDR)
            with lock:
                codes.append(r.status_code)
        ts = [threading.Thread(target=call) for _ in range(24)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(codes.count(200), 2, codes)
        self.assertTrue(all(c in (200, 402) for c in codes), codes)

    def test_missing_request_id_still_reserves(self):
        c = app.app.test_client()
        self.assertEqual(c.post('/internal/authorize', json=self.body, headers=HDR).status_code, 200)
        n = store.row('SELECT COUNT(*) n FROM budget_reservations')['n']
        self.assertEqual(n, 1)

    def test_summary_matches_authorize(self):
        c = app.app.test_client()
        r = c.post('/internal/authorize', json=self.body, headers=HDR).get_json()
        m = next(x for x in budget.summary()['members'] if x['name'] == '甲')
        self.assertAlmostEqual(m['remaining'], round(10.05 - 4.016, 2), places=2)
        self.assertAlmostEqual(r['remaining'], 10.05, places=4)  # 授权时返回的是预占前余额
        self.assertAlmostEqual(m['reserved_cny'], 4.016, places=4)

    def test_expired_reservation_is_reclaimed(self):
        with store.tx() as db:
            budget.ledger(db)
            db.execute("INSERT INTO budget_reservations(request_id,member_id,amount,upstream,created,expires) VALUES('old',1,9,'own',0,1)")
        c = app.app.test_client()
        self.assertEqual(c.post('/internal/authorize', json=self.body, headers=HDR).status_code, 200)

    def test_unknown_price_uses_default_cap(self):
        self.assertEqual(budget.estimate_reserve({'enabled': False}), budget._DEFAULT_RESERVE_CNY)
        self.assertEqual(budget.estimate_reserve(None, cfg={'reserve_default_cny': 1.5}), 1.5)


if __name__ == '__main__':
    unittest.main()
