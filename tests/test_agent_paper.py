"""本地执行器(teamagent.Agent)执行科研 · 论文任务: 取回与云端相同的论文上下文与科研规则, 写出并推送 draft.md,
引用未核实文献时不允许完成, 初稿经推送钩子进入章节正文; 实验任务没有结构化结果时不允许完成。
真实执行循环 + 真实 hub(Flask 测试客户端), 只把模型回复打桩。"""
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'client'), str(ROOT / 'hub'), str(ROOT / 'shared')]
import app, store, papers  # noqa: E402
import teamagent, teamctl  # noqa: E402


class AgentPaper(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        for obj, key, val in [(store, 'STORAGE', str(root / 'hub')), (store, 'DB_PATH', str(root / 'hub' / 'hub.sqlite3')),
                              (store, '_ready', False), (store, '_tenant_ready', set()),
                              (teamctl, 'HOME', str(root / 'home')), (teamctl, 'CFG', str(root / 'home' / 'config.json'))]:
            p = patch.object(obj, key, val); p.start(); self.addCleanup(p.stop)
        (root / 'hub').mkdir(); (root / 'home').mkdir(); (root / 'team').mkdir()
        p = patch.dict(app.app.config, TESTING=True); p.start(); self.addCleanup(p.stop)
        self.c = app.app.test_client()
        self.lead = store.run('INSERT INTO members(name,role,token,skills,created_at) VALUES(?,?,?,?,?)', ('lead', 'admin', 'a', '统稿', time.time()))
        self.li = store.run('INSERT INTO members(name,role,token,skills,created_at) VALUES(?,?,?,?,?)', ('li', 'member', 'c', '引言, 文献综述, 实验', time.time()))
        store.set_cfg('project_kind', 'research')
        self.cfg = {'hub': 'http://hub.test', 'token': 'c', 'dir': str(root / 'team'), 'project_id': 'default'}

        def call(path, body=None, cfg=None, raw=False, **kw):
            r = self.c.open(path, method='GET' if body is None else 'POST', json=body,
                            headers={'Authorization': 'Bearer ' + (cfg or self.cfg)['token'], 'X-Project-ID': 'default'})
            return r.data if raw else r.get_json(silent=True)
        p = patch.object(teamctl, 'call', call); p.start(); self.addCleanup(p.stop)
        H = {'Authorization': 'Bearer a'}
        self.pid = self.c.post('/api/papers', json={'title': '交通流预测', 'goal': '提出时空图模型'}, headers=H).get_json()['paper_id']
        self.sid = self.c.post(f'/api/papers/{self.pid}/sections', json={'title': '引言', 'owner': self.li, 'brief': '说明研究意义与本文贡献'},
                               headers=H).get_json()['section_id']
        self.c.post(f'/api/papers/{self.pid}/refs', json={'bibtex': '@article{yu2018, title={STGCN}, author={Yu, Bing}, year={2018}}'}, headers=H)

    def run_agent(self, task, replies):
        agent = teamagent.Agent({'max_steps': 8}, lambda m: None)
        seen = []

        def chat(acfg, msgs, **kw):
            seen.append(json.loads(json.dumps(msgs, ensure_ascii=False)))
            return json.dumps(replies.pop(0), ensure_ascii=False), 'stop'
        with patch.object(teamagent, 'llm_chat', chat):
            agent.work(self.cfg, task, '')
        return seen

    def task(self, like):
        t = store.row('SELECT * FROM tasks WHERE title LIKE ?', (like,))
        t['owns'], t['deps'] = json.loads(t['owns']), json.loads(t['deps'])
        return t

    def test_local_agent_writes_section_draft_with_shared_context_and_rules(self):
        t = self.task('%起草「引言」%')
        self.assertEqual(t['assignee'], self.li)   # 写作任务由章节负责人的本地 Agent 领取
        draft = t['owns'][0] + 'draft.md'
        evidence = {'path': t['owns'][0] + 'evidence.md', 'content': '| 论点 | 证据 |\n| 交通流预测是基础问题 | [@yu2018] |'}
        bad = '交通流预测是智能交通系统的基础问题，' * 4 + '已有工作 [@yu2018; @fake2020] 取得进展。'
        good = '交通流预测是智能交通系统的基础问题，' * 4 + '时空图卷积网络 [@yu2018] 推动了这一方向。【待补：本文的应用场景】'
        seen = self.run_agent(t, [{'say': '只写草稿', 'write': [{'path': draft, 'content': bad}], 'done': True},
                                  {'say': '补论点-证据表', 'write': [evidence, {'path': draft, 'content': bad + '提升了 37.5% 的精度。'}], 'done': True},
                                  {'say': '修正引用与数字', 'write': [{'path': draft, 'content': good}], 'done': True}])
        system, prompt = seen[0][0]['content'], seen[0][1]['content']
        self.assertIn('科研 · 论文任务', system)
        self.assertIn('说明研究意义与本文贡献', prompt)   # 与云端 AI 起草相同的写作上下文
        self.assertIn('可引用文献（已核实）: yu2018', prompt)
        self.assertIn('不得编造', prompt)
        self.assertIn('evidence.md', json.dumps(seen[1][-1], ensure_ascii=False))   # 先做论证设计
        feedback = json.dumps(seen[2][-1], ensure_ascii=False)
        self.assertIn('fake2020', feedback)            # 库外引用不允许完成
        self.assertNotIn('37.5%', feedback)            # 轻量 AI-Native 流不再用字符串数字减法硬阻断
        self.assertEqual(store.row('SELECT status FROM tasks WHERE id=?', (t['id'],))['status'], 'done')
        sec = papers._section(self.sid)
        self.assertIn('时空图卷积网络', sec['content'])   # 推送钩子把初稿写入章节正文
        self.assertNotIn('fake2020', sec['content'])
        self.assertEqual(store.row('SELECT origin FROM paper_revisions WHERE section_id=?', (self.sid,))['origin'], 'agent')

    def test_local_agent_experiment_requires_structured_results(self):
        lid = self.c.post(f'/api/papers/{self.pid}/work', json={'type': 'experiment', 'title': '运行主实验', 'executor': 'agent',
                                                               'assignee': self.li, 'sections': [self.sid]},
                          headers={'Authorization': 'Bearer a'}).get_json()['link_id']
        t = self.task('[论文] 运行主实验')
        pre = t['owns'][0]
        script = 'import json, pathlib\npathlib.Path(__file__).with_name("results.json").write_text(json.dumps({"Ours": {"MAE": round(19.4, 2)}}))\n'
        import shutil
        run = ('python' if shutil.which('python') else 'py -3') + f' {pre}run.py'
        seen = self.run_agent(t, [{'say': '写说明', 'write': [{'path': pre + 'README.md', 'content': '运行 python run.py'}], 'done': True},
                                  {'say': '直接写结果', 'write': [{'path': pre + 'results.json', 'content': '{"Ours": {"MAE": 19.4}}'}], 'done': True},
                                  {'say': '用脚本生成结果', 'write': [{'path': pre + 'run.py', 'content': script}], 'run': [{'cmd': run, 'timeout': 120}], 'done': True}])
        self.assertIn('results.json', json.dumps(seen[1][-1], ensure_ascii=False))
        self.assertIn('不是由运行的脚本产生', json.dumps(seen[2][-1], ensure_ascii=False))   # 模型直接写的结果被拒收
        pv = json.loads(store.row('SELECT provenance FROM paper_links WHERE id=?', (lid,))['provenance'])
        self.assertIn(pre + 'results.json', pv['files'])   # 运行溯源已上报
        self.assertEqual(pv['commands'][-1]['exit'], 0)
        import paper_quality
        self.assertTrue(paper_quality.provenance_of(pre + 'results.json')['trusted'])
        self.assertIn('研究目标与要求', seen[0][1]['content'])
        self.assertEqual(store.row('SELECT status FROM tasks WHERE id=?', (t['id'],))['status'], 'done')
        self.assertTrue(lid)

    def test_non_paper_tasks_are_unchanged(self):
        tid = store.run("INSERT INTO tasks(title,detail,assignee,est_min,deps,owns,accept,created_at) VALUES('写接口','',?,30,'[]','[\"api/\"]','',?)",
                        (self.li, time.time()))
        t = self.task('写接口')
        seen = self.run_agent(t, [{'say': '完成', 'write': [{'path': 'api/a.py', 'content': 'x = 1\n'}], 'done': True}])
        self.assertNotIn('科研 · 论文任务', seen[0][0]['content'])
        self.assertEqual(store.row('SELECT status FROM tasks WHERE id=?', (tid,))['status'], 'done')


if __name__ == '__main__':
    unittest.main()
