"""P1-1：约定并发条件更新、新成员默认额度不超分。"""
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT / 'shared')]
import app, store, orchestration  # noqa: E402


class P1SchedulingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for obj, key, val in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', str(Path(self.tmp.name) / 'hub.sqlite3')),
                              (store, '_ready', False), (store, '_tenant_ready', set())]:
            p = patch.object(obj, key, val); p.start(); self.addCleanup(p.stop)
        p = patch.dict(app.app.config, TESTING=True); p.start(); self.addCleanup(p.stop)
        self.admin_id = store.run("INSERT INTO members(name,role,token,relay_key,budget_cny,created_at) "
                                  "VALUES('管理员','admin','tm_p1admin','rk_p1',90,?)", (time.time(),))

    def test_concurrent_contract_decision_conflicts(self):
        now = time.time()
        cid = store.run("INSERT INTO contracts(kind,task_id,title,state,created_by,created,updated) "
                        "VALUES('agent',1,'接口约定','proposed',?,?,?)", (self.admin_id, now, now))
        stale = dict(store.row('SELECT * FROM contracts WHERE id=?', (cid,)))
        store.run("UPDATE contracts SET state='rejected' WHERE id=?", (cid,))   # 另一人已先拒绝
        real_row = orchestration.store.row

        def row(sql, args=()):
            return dict(stale) if sql.startswith('SELECT * FROM contracts WHERE id=?') else real_row(sql, args)
        with patch.object(orchestration.store, 'row', side_effect=row):
            with self.assertRaises(orchestration.ContractConflict):
                orchestration.decide(cid, 'agree', self.admin_id, admin=True)
        self.assertEqual(store.row('SELECT state FROM contracts WHERE id=?', (cid,))['state'], 'rejected')

    def test_new_member_default_budget_not_overallocated(self):
        store.set_cfg('total_budget', 100)
        store.set_cfg('reserve_pct', 0)
        c = app.app.test_client()
        r = c.post('/api/admin/members', json={'name': '新人'}, headers={'Authorization': 'Bearer tm_p1admin'})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertLessEqual(r.get_json()['member']['budget_cny'], 10.0)


if __name__ == '__main__':
    unittest.main()
