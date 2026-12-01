"""Forge 2.0 evolution pipeline: signals, turning points, quality index, families, gaps, effect and contribution."""
import json
import platform
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import test_forge18 as fixtures
from test_forge18 import STRATEGY, evidence
from shared.forge_engine import Forge, digest, signals_from, strategy, check_evidence, tokens_estimate
import forge_runtime as R
import teamagent as A
import commons
import store


def failing(excerpt, command='python -m unittest'):
    return dict(command=command, exit=1, output_sha256='b' * 64, excerpt=excerpt)


def passing():
    return dict(command='python -m unittest', exit=0, output_sha256='a' * 64, excerpt='exit=0\nOK')


TRACE = [dict(step=1, method='直接运行测试', observed_checks=[failing("exit=1\nModuleNotFoundError: No module named 'requests'")]),
         dict(step=2, method='重新安装依赖后再测', observed_checks=[failing("exit=1\nModuleNotFoundError: No module named 'requests'")]),
         dict(step=3, method='在 requirements.txt 声明 requests 并安装', written=['requirements.txt']),
         dict(step=4, method='运行全部测试', observed_checks=[passing()])]


class Signals(unittest.TestCase):
    def test_deterministic_error_signatures(self):
        found = signals_from("exit=2\nTraceback\nModuleNotFoundError: No module named 'yaml'\nnpm ERR! code ENOENT\nerror TS2304: x\nHTTP/1.1 403 Forbidden\nbash: foo: command not found\n3 failed")
        for s in ['ModuleNotFoundError:yaml', 'ModuleNotFoundError', 'npm:ENOENT', 'tsc:TS2304', 'http:403', 'command-not-found', 'exit:2']:
            self.assertIn(s, found)
        self.assertLessEqual(len(found), 8)
        self.assertEqual(signals_from('exit=0\nall good'), [])

    def test_optional_fields_keep_1x_ids_and_bundles(self):
        self.assertEqual(digest(strategy(STRATEGY)), digest(strategy(dict(STRATEGY, signals=[], guards=None))))
        self.assertNotIn('signals', strategy(STRATEGY))
        e = evidence()
        self.assertEqual(json.dumps(check_evidence(e), sort_keys=True), json.dumps(check_evidence(check_evidence(e)), sort_keys=True))
        rich = dict(e, signals=['ModuleNotFoundError:requests'], turning_point=dict(step=3, resolved=['ModuleNotFoundError:requests'], method='声明依赖'),
                    blast_radius=dict(files=1, dirs=1), model='m')
        self.assertEqual(check_evidence(check_evidence(rich)), check_evidence(rich))
        with tempfile.TemporaryDirectory() as tmp:
            local = Forge(Path(tmp) / 'a.sqlite3', 'a'); aid = local.record(STRATEGY, evidence()); local.record(STRATEGY, evidence('two'))
            team = Forge(Path(tmp) / 'b.sqlite3', 'b', reported=True)
            self.assertEqual(team.ingest(local.bundle(aid)), aid)


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.root = Path(self.tmp.name)
        (self.root / 'requirements.txt').write_text('requests\n')

    def test_turning_point_anti_patterns_and_radius(self):
        signals, turning, attempts, radius = R.evolution(TRACE)
        self.assertIn('ModuleNotFoundError:requests', signals)
        self.assertEqual(turning['step'], 3); self.assertIn('requirements', turning['method'])
        self.assertIn('ModuleNotFoundError:requests', turning['resolved'])
        self.assertEqual(attempts, ['直接运行测试', '重新安装依赖后再测'])
        self.assertEqual(radius, dict(files=1, dirs=1))
        self.assertEqual(R.evolution([dict(observed_checks=[passing()])])[1], None)

    def test_finish_distills_capsule_and_gene(self):
        cfg = {'_personal': True, 'dir': str(self.root)}; agent = A.Agent({}, lambda _: None); agent.acfg = dict(agent.acfg, model='qa-model')
        aid = R.finish(agent, self.root, cfg, {'id': 1, 'title': '修复依赖缺失'}, 'r1', TRACE, 'done')
        a = next(a for a in R.engine(self.root, cfg).assets() if a['id'] == aid)
        e = a['evidence'][0]
        self.assertEqual(e['outcome'], 'checks_passed'); self.assertEqual(e['model'], 'qa-model')
        self.assertEqual(e['turning_point']['step'], 3); self.assertEqual(e['blast_radius']['files'], 1)
        s = a['strategy']
        self.assertEqual(s['steps'][0], '在 requirements.txt 声明 requests 并安装')  # the step that turned failure into success leads
        self.assertIn('ModuleNotFoundError:requests', s['signals'])
        self.assertTrue(any('直接运行测试' in x for x in s['anti_patterns']))
        self.assertTrue(s['guards']); self.assertLessEqual(tokens_estimate(s), 500)
        self.assertTrue(a['stages']['collected'] and a['stages']['located'])

    def test_quality_precise_match_family_dedupe(self):
        f = Forge(self.root / 'q.sqlite3', 'q')
        base = dict(STRATEGY, title='声明依赖', when='依赖缺失', signals=['ModuleNotFoundError:requests'])
        sibling = dict(base, title='补装依赖', steps=['pip install 声明的依赖'])
        other = dict(STRATEGY, title='通用测试方法', when='运行 unittest 测试')
        for s, runs in [(base, ['1', '2']), (sibling, ['3', '4']), (other, ['5', '6'])]:
            for r in runs: f.record(s, dict(evidence(r), signals=['ModuleNotFoundError:requests'] if s is not other else []))
        assets = {a['strategy']['title']: a for a in f.assets()}
        q = assets['声明依赖']['quality']
        self.assertTrue(0 <= q['index'] <= 100); self.assertEqual(set(q['components']), {'completeness', 'observed', 'adoption', 'compactness', 'structure'})
        self.assertEqual(assets['声明依赖']['family'], assets['补装依赖']['family']); self.assertEqual(assets['声明依赖']['family_size'], 2)
        found = f.select("测试失败 ModuleNotFoundError: No module named 'requests'")
        self.assertEqual(sum(a['family'] == assets['声明依赖']['family'] for a in found), 1)  # one representative per family
        self.assertTrue(found[0]['matched']['signals']); self.assertIn('错误信号一致', found[0]['reason'])

    def test_gaps_and_two_sided_effect(self):
        f = Forge(self.root / 'g.sqlite3', 'g')
        f.record(dict(STRATEGY, title='失败尝试'), dict(evidence('f1', exit=1), signals=['PermissionError']))
        self.assertEqual([g['signal'] for g in f.insights()['gaps']], ['PermissionError'])
        fix = dict(STRATEGY, title='修复权限', when='PermissionError 权限')
        for r in ('p1', 'p2'):
            f.record(fix, dict(evidence(r), turning_point=dict(step=2, resolved=['PermissionError'])))
        self.assertEqual(f.insights()['gaps'], [])
        f.select('PermissionError 权限', run_id='reuse1'); f.finish_reuse('reuse1', 'checks_passed')
        effect = f.insights()['effect']
        self.assertEqual(effect['with_reference']['passed'], 1)
        self.assertEqual(effect['without_reference']['failed'], 1); self.assertIn('不能视为因果', effect['note'])
        funnel = f.insights()['funnel']
        self.assertEqual((funnel['runs'], funnel['admitted']), (3, 1))


class HubForge2(unittest.TestCase):
    setUp = fixtures.ForgeAPI.setUp
    req = fixtures.ForgeAPI.req

    def rich_bundle(self):
        local = Forge(Path(store.STORAGE) / 'rich.sqlite3', 'rich')
        s = dict(STRATEGY, signals=['ModuleNotFoundError:private_pkg'])
        for r in ('one', 'two'):
            aid = local.record(s, dict(evidence(r), signals=['ModuleNotFoundError:private_pkg'],
                                       turning_point=dict(step=2, resolved=['ModuleNotFoundError:private_pkg'], method='secret fix in C:/private'),
                                       blast_radius=dict(files=2, dirs=1), model='m1'))
        return aid, local.bundle(aid)

    def test_contribution_points_and_network_sanitizing(self):
        aid, bundle = self.rich_bundle()
        self.req('/api/engine/bundles', {'bundle': bundle, 'source_task': 1})
        self.req('/api/engine/strategies/' + aid + '/review', {'state': 'active'}, who='owner')
        self.req('/api/engine/feedback', dict(run_id='c' * 32, task_id=1, strategies=[aid], outcome='checks_passed'))  # author's own reuse
        snap = self.req('/api/engine', who='owner')
        self.assertIn('insights', snap); self.assertEqual(snap['insights']['funnel']['admitted'], 1)
        board = {r['name']: r for r in snap['contribution']}
        self.assertEqual(board['member']['admitted'], 1); self.assertEqual(board['member']['reused'], 0)  # self-reuse earns nothing
        self.assertIn('不兑换额度', snap['points_note'])
        capsule = commons.capsule(bundle)
        public = json.dumps(capsule, ensure_ascii=False)
        self.assertNotIn('secret fix', public); self.assertNotIn('C:/private', public)
        self.assertEqual(capsule['evidence'][0]['signals'], ['ModuleNotFoundError'])
        self.assertEqual(capsule['evidence'][0]['turning_point'], dict(step=2, resolved=['ModuleNotFoundError']))

    def test_publish_requires_quality_gate(self):
        aid, bundle = self.rich_bundle()
        self.req('/api/engine/bundles', {'bundle': bundle, 'source_task': 1})
        self.req('/api/engine/strategies/' + aid + '/review', {'state': 'active'}, who='owner')
        preview = self.req('/api/engine/network/preview', {'id': aid}, who='owner')
        self.assertGreaterEqual(preview['quality']['index'], commons.PUBLISH_QUALITY)
        with mock.patch.object(commons, 'PUBLISH_QUALITY', 101):
            self.assertIn('质量指数', self.req('/api/engine/network/publish', {'id': aid, 'confirmed': True}, who='owner', status=409)['error'])
        self.req('/api/engine/network/publish', {'id': aid, 'confirmed': True}, who='owner')
        counts = self.req('/api/engine/network', who='owner')['counts']
        self.assertEqual((counts['listed'], counts['strategies']), (1, 1))


if __name__ == '__main__':
    unittest.main()
