"""第 10 步：主动式 AI · 信号引擎。

规则是纯函数（触发 / 不触发 / 恰好在阈值边界）；同一问题只保留一条信号；问题消失后标记已解决；
同一槽位并发评估只执行一次；评估不调用模型；团队之间数据不串；关闭的功能模块不产生信号。
"""
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]
import admin  # noqa: E402
import app  # noqa: E402
import proactive  # noqa: E402
import store  # noqa: E402

NOW = 1_800_000_000.0
CONF = dict(proactive.DEFAULTS)


def snap(tasks):
    return {'team': 't' * 32, 'project': 'default', 'now': NOW, 'settings': CONF, 'tasks': tasks}


def task(i, status='doing', est=30, started=None, deps=(), assignee=7):
    return {'id': i, 'title': f'任务{i}', 'assignee': assignee, 'status': status, 'est_min': est, 'deps': list(deps),
            'started_at': started, 'finished_at': NOW - 60 if status in ('done', 'review') else None, 'created_at': NOW - 9999}


class RuleTests(unittest.TestCase):
    def test_task_overdue_trigger_quiet_and_boundary(self):
        limit = 2 * 30 * 60
        out = proactive.task_overdue(snap([task(1, started=NOW - limit - 1)]))
        self.assertEqual(len(out), 1)
        s = out[0]
        self.assertEqual((s.type, s.severity, s.audience, s.subject), ('task_overdue', 'warn', ['owner', 'member:7'], {'kind': 'task', 'id': 1}))
        self.assertEqual([a['name'] for a in s.suggested_actions], ['remind_owner', 'reassign', 'split_task'])
        self.assertEqual(s.dedupe_key, 'task_overdue:default:1')
        self.assertIn('link', s.evidence)
        self.assertTrue(all(set(a) == {'name', 'args'} for a in s.suggested_actions))
        self.assertEqual(proactive.task_overdue(snap([task(1, started=NOW - 60)])), [], '未超时不提醒')
        self.assertEqual(proactive.task_overdue(snap([task(1, started=NOW - limit)])), [], '恰好等于 2 倍不提醒')
        self.assertEqual(proactive.task_overdue(snap([task(1, status='review', started=NOW - 10 * limit)])), [], '已提交不提醒')
        self.assertEqual(proactive.task_overdue(snap([task(1, started=NOW - 3 * limit)]))[0].severity, 'high')
        slow = dict(CONF, task_overdue_factor=3.0)
        self.assertEqual(proactive.task_overdue({**snap([task(1, started=NOW - limit - 1)]), 'settings': slow}), [], '阈值来自团队设置')

    def test_upstream_delivered_trigger_quiet_and_boundary(self):
        out = proactive.upstream_delivered(snap([task(1, 'done'), task(2, 'todo', deps=[1], assignee=9)]))
        self.assertEqual([(s.type, s.audience, s.subject['id']) for s in out], [('upstream_delivered', ['member:9'], 2)])
        self.assertEqual(proactive.upstream_delivered(snap([task(1, 'doing'), task(2, 'todo', deps=[1])])), [], '上游未交付不提醒')
        self.assertEqual(len(proactive.upstream_delivered(snap([task(1, 'review'), task(2, 'todo', deps=[1])]))), 1, '待验收即视为已交付')
        self.assertEqual(proactive.upstream_delivered(snap([task(1, 'done'), task(3, 'doing'), task(2, 'todo', deps=[1, 3])])), [],
                         '多个上游只交付一部分不提醒')
        self.assertEqual(proactive.upstream_delivered(snap([task(1, 'done'), task(2, 'doing', deps=[1])])), [], '下游已开工不提醒')
        self.assertEqual(proactive.upstream_delivered(snap([task(2, 'todo', deps=[99])])), [], '上游不存在不提醒')

    def test_signal_validates_fields(self):
        with self.assertRaises(ValueError):
            proactive.Signal('x', 't', 'p', {}, 'urgent', ['owner'], {}, 'k')
        with self.assertRaises(ValueError):
            proactive.Signal('x', 't', 'p', {}, 'info', ['member:abc'], {}, 'k')


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for target, name, value in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                                    (store, '_ready', False), (store, '_tenant_ready', set()),
                                    (admin, 'relay_call', lambda *a, **k: {})]:
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        # 只保留第 10 步的两条规则，后续步骤新增的规则由各自的测试覆盖
        p = patch.dict(proactive.RULES, {k: proactive.RULES[k] for k in ('task_overdue', 'upstream_delivered')}, clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.hub = app.app.test_client()
        self.team_a = self.team('owner10a', '甲团队')
        self.team_b = self.team('owner10b', '乙团队')

    def team(self, username, name):
        c = app.app.test_client()
        r = c.post('/api/accounts/register', json={'username': username, 'name': name, 'password': 'test-password-long', 'agree': True})
        self.assertEqual(r.status_code, 200, r.get_json())
        r = c.post('/api/accounts/teams', json={'name': name, 'kind': 'dev'}).get_json()
        self.assertTrue(r['ok'], r)
        return r['team_id']

    def add_task(self, team, **kw):
        with store.team_scope(team), store.project_scope('default'):
            owner = store.row("SELECT id FROM members WHERE role='admin' ORDER BY id")['id']
            return store.run("INSERT INTO tasks(title,assignee,status,est_min,deps,started_at,created_at) VALUES(?,?,?,?,?,?,?)",
                             (kw.get('title', '超时任务'), owner, kw.get('status', 'doing'), kw.get('est', 10), kw.get('deps', '[]'),
                              kw.get('started'), NOW - 99999))

    def signals(self, team, state=None):
        with store.team_scope(team), store.project_scope('default'):
            sql = "SELECT * FROM signals" + (" WHERE state=?" if state else "") + " ORDER BY id"
            return store.rows(sql, (state,) if state else ())

    def test_dedupe_resolve_and_cooldown(self):
        tid = self.add_task(self.team_a, started=NOW - 3600)
        r1 = proactive.evaluate_team(self.team_a, now=NOW)
        r2 = proactive.evaluate_team(self.team_a, now=NOW + 600)
        self.assertEqual((r1['projects']['default']['new'], r2['projects']['default']['updated']), (1, 1))
        rows = self.signals(self.team_a)
        self.assertEqual(len(rows), 1, '同一问题评估两次只有一条信号')
        self.assertEqual((rows[0]['state'], rows[0]['seen_count'], rows[0]['dedupe_key']), ('open', 2, f'task_overdue:default:{tid}'))
        later = NOW + 7 * 3600
        proactive.evaluate_team(self.team_a, now=later)
        states = [r['state'] for r in self.signals(self.team_a)]
        self.assertEqual(states, ['superseded', 'open'], '冷却期过后重新提醒')
        with store.team_scope(self.team_a), store.project_scope('default'):
            store.run("UPDATE tasks SET status='review' WHERE id=?", (tid,))
        r = proactive.evaluate_team(self.team_a, now=later + 60)
        self.assertEqual(r['projects']['default']['resolved'], 1)
        self.assertEqual(self.signals(self.team_a, 'open'), [], '问题解决后信号变为已解决')
        self.assertEqual(self.signals(self.team_a)[-1]['state'], 'resolved')

    def test_concurrent_evaluation_runs_once(self):
        self.add_task(self.team_a, started=NOW - 3600)
        calls, results = [], []
        original = proactive.build_snapshot
        def counted(*a, **k):
            calls.append(1)
            time.sleep(0.05)
            return original(*a, **k)
        barrier = threading.Barrier(2)
        def worker():
            barrier.wait()
            results.append(proactive.evaluate_team(self.team_a, slot='p:42', now=NOW))
        with patch.object(proactive, 'build_snapshot', counted):
            threads = [threading.Thread(target=worker) for _ in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(sum(r is not None for r in results), 1, '同一槽位只有一个评估方执行')
        self.assertEqual(len(calls), 1)
        self.assertIsNone(proactive.evaluate_team(self.team_a, slot='p:42', now=NOW), '已评估过的槽位不再执行')
        self.assertEqual(len(self.signals(self.team_a)), 1)

    def test_tick_marks_and_periods(self):
        self.add_task(self.team_a, started=NOW - 3600)
        proactive._dirty.discard(self.team_a)   # 建任务时的标记先清掉，只看周期与新标记
        with store.team_scope(self.team_a):
            self.assertIsNotNone(proactive.tick(now=NOW), '新周期评估一次')
            self.assertIsNone(proactive.tick(now=NOW + 5), '同一周期不重复评估')
            proactive.mark_dirty()
            self.assertIsNotNone(proactive.tick(now=NOW + 10), '被标记后立即评估')
            self.assertIsNotNone(proactive.tick(now=NOW + 15 * 60 + 1), '下一个周期再评估')

    def test_no_model_calls_and_team_isolation(self):
        self.add_task(self.team_a, started=NOW - 3600)
        self.add_task(self.team_b, started=NOW - 60)
        def boom(*a, **k):
            raise AssertionError('信号评估不应访问网络或调用模型')
        import llm
        with patch('urllib.request.urlopen', boom), patch.object(admin, 'relay_call', boom), \
             patch.object(llm, 'chat', boom, create=True), patch.object(llm, 'stream', boom, create=True):
            proactive.evaluate_team(self.team_a, now=NOW)
            proactive.evaluate_team(self.team_b, now=NOW)
        with store.team_scope(self.team_a), store.project_scope('default'):
            self.assertEqual(store.rows("SELECT COUNT(*) AS n FROM usage")[0]['n'], 0, '没有任何模型用量')
        self.assertEqual(len(self.signals(self.team_a)), 1)
        self.assertEqual(self.signals(self.team_b), [], '乙团队看不到甲团队的信号')
        with store.team_scope(self.team_b):
            self.assertEqual(proactive.open_signals(), [])

    def test_disabled_feature_produces_no_signals(self):
        def noisy(s):
            return [proactive.Signal('pilot_probe', s['team'], s['project'], {'kind': 'cost', 'id': 1}, 'info', ['owner'],
                                     {}, 'pilot_probe:' + s['project'], created_at=s['now'])]
        with patch.dict(proactive.RULES, {'pilot_probe': (noisy, 'pilot')}):
            import features
            with patch.object(features, 'FEATURES', [dict(f, default=False) for f in features.FEATURES]):
                proactive.evaluate_team(self.team_a, now=NOW)
                self.assertEqual([r['type'] for r in self.signals(self.team_a)], [], '模块关闭时不产生信号')
            with patch.object(features, 'FEATURES', [dict(f, default=True) for f in features.FEATURES]):
                proactive.evaluate_team(self.team_a, now=NOW + 60)
                self.assertEqual([r['type'] for r in self.signals(self.team_a, 'open')], ['pilot_probe'])
            with patch.object(features, 'FEATURES', [dict(f, default=False) for f in features.FEATURES]):
                proactive.evaluate_team(self.team_a, now=NOW + 120)
                self.assertEqual(self.signals(self.team_a, 'open'), [], '模块关闭后旧信号一并收尾')


if __name__ == '__main__':
    unittest.main()
