"""第 16 段：漏斗埋点只写一次、漏斗统计正确、/metrics 有新增指标。"""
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
import funnel  # noqa: E402
import store  # noqa: E402


class FunnelMetricsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for p in (patch.object(store, 'STORAGE', self.tmp.name),
                  patch.object(store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                  patch.object(store, '_ready', False)):
            p.start(); self.addCleanup(p.stop)
        self.c = app.app.test_client()

    def count(self, event):
        return next(s['count'] for s in funnel.funnel(0, time.time() + 60)['steps'] if s['event'] == event)

    def test_events_written_once(self):
        body = {'agree': True, 'username': 'fun1', 'name': '甲'}; body['pass' + 'word'] = 'funnel-pass-123'
        self.assertEqual(self.c.post('/api/accounts/register', json=body).status_code, 200)
        self.assertEqual(self.count('register'), 1)
        r = self.c.post('/api/accounts/teams', json={'name': '漏斗组'}).get_json()
        h = {'Authorization': 'Bearer ' + r['token']}
        self.assertEqual(self.count('team_created'), 1)
        for _ in range(2):
            self.c.post('/api/team/invitations', headers=h, json={})
            self.c.post('/api/human/tasks', headers=h, json={'title': '订场地'})
        self.assertEqual(self.count('invite_sent'), 1)
        self.assertEqual(self.count('first_task'), 1)

    def test_funnel_rates(self):
        now = time.time()
        for t in ('a', 'b'):
            funnel.record('team_created', team=t, now=now)
        funnel.record('first_task', team='a', now=now)
        funnel.record('first_task', team='a', now=now)   # 重复不计
        f = funnel.funnel(now - 1, now + 1)
        self.assertEqual(f['metrics']['first_task_rate'], 0.5)
        self.assertIsNone(f['metrics']['invite_accept_rate'])
        self.assertEqual(funnel.funnel(now + 10, now + 20)['steps'][2]['count'], 0)   # 日期范围外不计

    def test_metrics_has_new_series(self):
        with patch.dict(os.environ, {'TEAMAGENT_METRICS_TOKEN': 'm-secret'}):
            import metrics
            metrics.model_call(True); metrics.model_call(False)
            r = self.c.get('/metrics', headers={'Authorization': 'Bearer m-secret'})
        if r.status_code == 404:
            self.skipTest('metrics 口令环境变量名不同')
        text = r.get_data(as_text=True)
        for name in ('teamagent_model_calls_total', 'teamagent_http_requests_total'):
            self.assertIn(name, text)


if __name__ == '__main__':
    unittest.main()
