"""论文科研工作分解: AI 拆分 Agent/人员工作并接入原有任务框架、跨类型依赖、按截止时间排期、结果回流正文、文献检索与核实。"""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT / 'shared')]
import app, store, papers, paper_work, llm


PLAN = {'sections': [
    {'key': 's1', 'title': '实验设置', 'core': True, 'mode': 'human', 'owner': 'wang', 'reviewer': 'lead', 'target_words': 600},
    {'key': 's2', 'title': '结果分析', 'core': True, 'mode': 'assist', 'owner': 'wang', 'reviewer': 'lead', 'deps': ['s1'], 'target_words': 900}],
    'work': [
        {'key': 'w1', 'type': 'data', 'title': '下载并预处理 PEMS04', 'executor': 'agent', 'assignee': 'wang', 'est_hours': 1, 'sections': ['s1']},
        {'key': 'w2', 'type': 'human', 'title': '采集校园路口人工计数数据', 'executor': 'human', 'why_human': '需要实地观测', 'assignee': 'li', 'est_hours': 6,
         'criteria': ['覆盖 3 个路口', '附采集时间表']},
        {'key': 'w3', 'type': 'experiment', 'title': '运行主实验与基线', 'executor': 'agent', 'assignee': 'wang', 'est_hours': 3, 'deps': ['w1', 'w2'], 'sections': ['s2']},
        {'key': 'w4', 'type': 'figure', 'title': '绘制误差对比图', 'executor': 'agent', 'est_hours': 1, 'deps': ['w3'], 'sections': ['s2']},
        {'key': 'w5', 'type': 'analysis', 'title': '发放用户问卷并统计', 'executor': 'agent', 'est_hours': 4, 'sections': ['s2']}],
    'notes': '实验由 Agent 运行'}


class PaperWork(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for obj, key, val in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', str(Path(self.tmp.name) / 'hub.sqlite3')),
                              (store, '_ready', False), (store, '_tenant_ready', set())]:
            p = patch.object(obj, key, val); p.start(); self.addCleanup(p.stop)
        p = patch.dict(app.app.config, TESTING=True); p.start(); self.addCleanup(p.stop)
        for mod in (papers.jobs, paper_work.jobs):
            p = patch.object(mod, 'start', side_effect=lambda kind, fn, *a: fn(*a) and 0); p.start(); self.addCleanup(p.stop)
        p = patch.object(papers.jobs, 'run_existing', side_effect=lambda jid, fn, *a: fn(*a) and jid); p.start(); self.addCleanup(p.stop)
        self.c = app.app.test_client()
        self.admin = self.member('lead', 'admin', 'a', '统稿, 评审')
        self.wang = self.member('wang', 'member', 'b', '实验, 深度学习, 数据')
        self.li = self.member('li', 'member', 'c', '调研, 实地, 访谈')
        store.set_cfg('project_name', 'p')
        store.set_cfg('relay_url', 'http://relay.example')

    def member(self, name, role, token, skills=''):
        return store.run('INSERT INTO members(name,role,token,skills,created_at) VALUES(?,?,?,?,?)', (name, role, token, skills, time.time()))

    def req(self, path, body=None, token='a', status=200):
        r = self.c.open(path, method='GET' if body is None else 'POST', json=body, headers={'Authorization': 'Bearer ' + token})
        self.assertEqual(r.status_code, status, (path, r.status_code, r.get_json(silent=True)))
        return r.get_json(silent=True)

    def planned(self, deadline_days=10):
        pid = self.req('/api/papers', {'title': '路口流量预测', 'deadline_ts': time.time() + deadline_days * 86400})['paper_id']
        with patch.object(llm, 'chat', return_value=json.dumps(PLAN, ensure_ascii=False)):
            self.req(f'/api/papers/{pid}/plan', {'mode':'extended'})
        return pid

    def test_auto_plan_dispatches_without_browser_confirmation_and_waits_for_inputs(self):
        pid = self.req('/api/papers', {'title': '研究报告'})['paper_id']
        sid = self.req(f'/api/papers/{pid}/sections', {'title': '背景', 'mode': 'ai', 'owner': self.wang})['section_id']
        plan = {'sections': [], 'human_tasks': [], 'work': [
            {'title': '核对并提供内部数据授权', 'type': 'human', 'executor': 'human', 'sections': [f'e{sid}'],
             'detail': '授权保存在实验室，请负责人提供', 'why_human': '需要作者确认权限',
             'criteria': ['附授权文件'], 'deliverable': '授权文件', 'inputs': ['授权文件']},
            {'title': '分析公开数据', 'type': 'human', 'executor': 'human', 'detail': '按已给出字段汇总',
             'why_human': '需要整理表格', 'criteria': ['汇总表'], 'deliverable': '汇总表'}
        ]}
        with patch.object(llm, 'chat', return_value=json.dumps(plan)):
            self.req(f'/api/papers/{pid}/plan', {'mode': 'draft', 'goal': '使用已有大纲', 'autostart': True})
        self.assertIsNone(self.req(f'/api/papers/{pid}')['paper']['proposal'])
        human = store.row('SELECT * FROM human_tasks')
        self.assertEqual((human['title'], human['execution_mode']), ('核对并提供内部数据授权', 'human'))
        self.assertEqual(len(store.rows('SELECT id FROM human_tasks')), 1)
        self.assertIsNotNone(store.row("SELECT id FROM tasks WHERE title LIKE '%分析公开数据%'"))
        writing = paper_work.writing_link(pid, sid)['ref_id']
        self.assertEqual(json.loads(store.row('SELECT wait_human FROM tasks WHERE id=?', (writing,))['wait_human']), [human['id']])
        self.assertIsNone(paper_work.start_cloud_draft())
        store.run("UPDATE human_tasks SET status='approved' WHERE id=?", (human['id'],))
        store.run("INSERT INTO agent_runtime VALUES(?,?,?,?,?)", (self.wang, 'desktop', time.time(), 1, 'ready'))
        self.assertIsNone(paper_work.start_cloud_draft())
        store.run('DELETE FROM agent_runtime')

        def draft(*_):
            self.req(f'/api/tasks/{writing}/start', {}, token='b', status=409)
            self.assertIsNone(paper_work.start_cloud_draft())
            return {'content': '这里是可以核改的论文初稿。', 'verify': []}

        with patch.object(papers, 'deep_draft', side_effect=draft):
            self.assertIsNotNone(paper_work.start_cloud_draft())
        self.assertEqual(papers._section(sid)['content'], '这里是可以核改的论文初稿。')
        self.assertEqual(store.row('SELECT status FROM tasks WHERE id=?', (writing,))['status'], 'done')

    def test_cloud_draft_failure_releases_the_same_task_to_local_execution(self):
        pid = self.req('/api/papers', {'title': '研究报告'})['paper_id']
        self.req(f'/api/papers/{pid}/sections', {'title': '背景', 'mode': 'ai', 'owner': self.wang})
        with patch.object(llm, 'chat', return_value=json.dumps({'sections': [], 'work': [], 'human_tasks': []})):
            self.req(f'/api/papers/{pid}/plan', {'autostart': True})
        with patch.object(papers, 'deep_draft', side_effect=ValueError('上游暂时不可用')):
            self.assertIsNotNone(paper_work.start_cloud_draft())
            self.assertIsNone(paper_work.start_cloud_draft())
        task = store.row('SELECT id,status,last_note FROM tasks')
        self.assertEqual((task['status'], task['last_note']), ('todo', '上游暂时不可用'))
        self.req(f"/api/tasks/{task['id']}/start", {}, token='b')

    def put_file(self, path, data, task=None):
        data = data.encode() if isinstance(data, str) else data
        sha = hashlib.sha256(data).hexdigest()
        store.run('INSERT INTO files(path,rev,sha,size,author,task_id,updated_at,deleted,content) VALUES(?,?,?,?,?,?,?,0,?) '
                  'ON CONFLICT(path) DO UPDATE SET rev=rev+1, sha=excluded.sha, size=excluded.size, content=excluded.content',
                  (path, 1, sha, len(data), self.wang, task, time.time(), data))

    def report_run(self, tid, path):
        """模拟执行该任务的本地 Agent 上报运行溯源。"""
        t = store.row('SELECT assignee FROM tasks WHERE id=?', (tid,))
        token = {self.admin: 'a', self.wang: 'b', self.li: 'c'}[t['assignee']] if t['assignee'] else 'a'
        if not t['assignee']:
            store.run('UPDATE tasks SET assignee=? WHERE id=?', (self.admin, tid))
        sha = store.row('SELECT sha FROM files WHERE path=?', (path,))['sha']
        self.req('/api/papers/provenance', {'task_id': tid, 'files': {path: {'sha': sha, 'cmd': 'python run.py', 'exit': 0}},
                                            'commands': [{'cmd': 'python run.py', 'exit': 0, 'secs': 3}]}, token=token)

    def test_plan_splits_agent_and_human_work_and_enforces_human_only(self):
        pid = self.planned()
        prop = self.req(f'/api/papers/{pid}')['paper']['proposal']
        work = {w['title']: w for w in prop['work']}
        self.assertEqual(work['运行主实验与基线']['executor'], 'agent')
        self.assertEqual(work['采集校园路口人工计数数据']['executor'], 'human')
        survey = work['发放用户问卷并统计']
        self.assertEqual(survey['executor'], 'human')   # 模型标为 Agent, 命中问卷 -> 必须由人完成
        self.assertIn('问卷', survey['why_human'])
        r = self.req(f'/api/papers/{pid}/proposal', {})
        self.assertEqual(len(r['work']), 5)
        self.assertTrue(r['schedule'])
        tasks = {t['title']: t for t in store.rows('SELECT * FROM tasks')}
        main = tasks['[论文] 运行主实验与基线']
        self.assertEqual(json.loads(main['owns']), [f'paper/p{pid}/w3/'])
        self.assertIn('不得手填或编造', main['detail'])
        self.assertEqual(json.loads(main['deps']), [tasks['[论文] 下载并预处理 PEMS04']['id']])
        human = {t['title']: t for t in store.rows('SELECT * FROM human_tasks')}
        self.assertEqual(json.loads(main['wait_human']), [human['采集校园路口人工计数数据']['id']])
        self.assertEqual(human['采集校园路口人工计数数据']['assignee'], self.li)
        self.assertEqual(human['采集校园路口人工计数数据']['source'], 'paper')
        self.assertTrue(human['采集校园路口人工计数数据']['due_ts'])   # 按截止时间排期
        # owns 互不重叠, 与原有并行开发规则一致
        owns = [json.loads(t['owns'])[0] for t in tasks.values()]
        self.assertEqual(len(owns), len(set(owns)))

    def test_agent_task_waits_for_human_task_then_becomes_ready(self):
        pid = self.planned()
        self.req(f'/api/papers/{pid}/proposal', {})
        main = store.row("SELECT * FROM tasks WHERE title='[论文] 运行主实验与基线'")
        pre = store.row("SELECT * FROM tasks WHERE title='[论文] 下载并预处理 PEMS04'")
        store.run("UPDATE tasks SET status='done', progress=100 WHERE id=?", (pre['id'],))
        store.run("UPDATE tasks SET assignee=? WHERE id=?", (self.wang, main['id']))
        nxt = lambda: [t['id'] for t in self.req('/api/tasks/ready', token='b')['tasks']]
        self.assertNotIn(main['id'], nxt())   # 人工采集还没审核通过
        h = store.row("SELECT id FROM human_tasks WHERE title='采集校园路口人工计数数据'")['id']
        store.run("UPDATE human_tasks SET status='approved' WHERE id=?", (h,))
        self.assertIn(main['id'], nxt())

    def test_results_flow_into_sections_and_gate_tracks_work_and_freshness(self):
        pid = self.planned()
        self.req(f'/api/papers/{pid}/proposal', {})
        work = self.req(f'/api/papers/{pid}/work')
        self.assertTrue(work['schedule']['finish'])
        sec = next(s for s in self.req(f'/api/papers/{pid}')['sections'] if s['title'] == '结果分析')
        self.assertEqual(sec['work_total'], 3)
        path = f'paper/p{pid}/w3/results.json'
        main = store.row("SELECT id FROM tasks WHERE title='[论文] 运行主实验与基线'")['id']
        self.put_file(path, json.dumps({'STGCN': {'MAE': 21.37, 'RMSE': 33.8}, 'Ours': {'MAE': 19.42, 'RMSE': 31.06}}), main)
        # 轻量 AI-Native 流: 未溯源结果也可插入正文，溯源状态保留在质量提示中
        snip_raw = self.req(f'/api/papers/sections/{sec["id"]}/result', {'path': path}, token='b')['snippet']
        self.assertIn('| Ours | 19.42 | 31.06 |', snip_raw)
        self.report_run(main, path)
        snip = self.req(f'/api/papers/sections/{sec["id"]}/result', {'path': path}, token='b')['snippet']
        self.assertIn('| Ours | 19.42 | 31.06 |', snip)
        self.assertIn('结果来源 ' + path, snip)
        self.req(f'/api/papers/sections/{sec["id"]}/result', {'path': 'hub/app.py'}, token='b', status=403)
        content = '本文方法在 PEMS04 上取得最低误差。\n\n' + snip + '\n\n相比 STGCN，MAE 从 21.37 降至 19.42，说明自适应图结构有效。'
        self.req(f'/api/papers/sections/{sec["id"]}/save', {'content': content, 'base_rev': 0}, token='b')
        # AI 上下文包含真实结果, 其中的数字不会被当作自造
        ctx = papers._context(papers._section(sec['id']), papers._paper(pid))
        key = next(k for k in ctx if k.startswith('实验与分析结果'))
        self.assertTrue(any(path == x['文件'] for x in ctx[key]))
        self.assertEqual(papers.check_text('MAE 为 19.42', '', ctx, set()), [])
        g0 = papers.gate(papers._section(sec['id']), papers._paper(pid), True)
        self.assertIn('尚未完成', ' '.join(g0['warnings']))
        for t in store.rows("SELECT id FROM tasks"):
            store.run("UPDATE tasks SET status='done' WHERE id=?", (t['id'],))
        store.run("UPDATE human_tasks SET status='approved'")
        self.put_file(path, json.dumps({'Ours': {'MAE': 19.1}}), main)   # 结果更新
        d = self.req(f'/api/papers/sections/{sec["id"]}', token='b')
        self.assertEqual(d['section']['stale_results'][0]['state'], 'updated')
        g1 = papers.gate(papers._section(sec['id']), papers._paper(pid), True)
        warnings_text = ' '.join(g1['warnings'])
        self.assertIn('已更新', warnings_text)
        self.assertNotIn('尚未完成', warnings_text)
        # 图片产出转为图片引用, 导出 LaTeX 为 figure
        self.put_file(f'paper/p{pid}/w4/figures/err.png', b'\x89PNG\r\n\x1a\nxx')
        self.report_run(store.row("SELECT id FROM tasks WHERE title='[论文] 绘制误差对比图'")['id'], f'paper/p{pid}/w4/figures/err.png')
        img = self.req(f'/api/papers/sections/{sec["id"]}/result', {'path': f'paper/p{pid}/w4/figures/err.png'}, token='b')['snippet']
        self.assertTrue(img.startswith(f'![err.png](repo:paper/p{pid}/w4/figures/err.png)'))
        self.assertTrue(self.req(f'/api/papers/{pid}/output?path=paper/p{pid}/w4/figures/err.png')['image'].startswith('data:image/png;base64,'))
        cur = self.req(f'/api/papers/sections/{sec["id"]}', token='b')['section']
        self.req(f'/api/papers/sections/{sec["id"]}/save', {'content': img, 'base_rev': cur['rev']}, token='b')
        tex = self.req(f'/api/papers/{pid}/export?fmt=tex')['text']
        self.assertIn(f'\\includegraphics[width=0.9\\linewidth]{{paper/p{pid}/w4/figures/err.png}}', tex)
        self.assertNotIn('结果来源', tex)
        st = self.req(f'/api/papers/{pid}/statement')['text']
        self.assertIn('AI 编码 Agent', st)

    def test_literature_search_uses_real_databases_and_agent_refs_need_verification(self):
        pid = self.req('/api/papers', {'title': '交通流预测', 'template': True})['paper_id']
        sec = next(s for s in self.req(f'/api/papers/{pid}')['sections'] if s['title'] == '相关工作')
        crossref = json.dumps({'message': {'items': [{'DOI': '10.1/stgcn', 'title': ['Spatio-Temporal Graph Convolutional Networks'],
                                                       'author': [{'family': 'Yu', 'given': 'Bing'}], 'issued': {'date-parts': [[2018]]},
                                                       'container-title': ['IJCAI'], 'type': 'proceedings-article'}]}}).encode()
        arxiv = b'''<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/1707.01926v3</id><title>Diffusion Convolutional
          Recurrent Neural Network</title><published>2017-07-06</published><summary>Traffic forecasting.</summary><author><name>Yaguang Li</name></author></entry></feed>'''
        calls = []
        fake_get = lambda url, timeout=20: (calls.append(url), crossref if 'crossref' in url else arxiv)[1]
        replies = iter([json.dumps({'queries': ['graph neural network traffic forecasting']}),
                        json.dumps({'items': [{'index': 0, 'score': 90, 'reason': '直接相关'}, {'index': 1, 'score': 70, 'reason': '对比方法'}]})])
        with patch.object(paper_work, '_get', fake_get), patch.object(llm, 'chat', side_effect=lambda *a, **k: next(replies)):
            self.req(f'/api/papers/{pid}/search', {'section_id': sec['id']}, token='c')
        self.assertTrue(any('crossref' in u for u in calls) and any('arxiv' in u for u in calls))
        s = self.req(f'/api/papers/{pid}/work')['search']
        self.assertEqual(s['state'], 'done')
        self.assertEqual([r['source'] for r in s['results']], ['crossref', 'arxiv'])
        self.assertEqual(s['results'][0]['doi'], '10.1/stgcn')
        self.req(f'/api/papers/search/{s["id"]}/add', {'items': [0, 1]}, token='c')
        refs = {r['title']: r for r in self.req(f'/api/papers/{pid}')['refs']}
        self.assertEqual(refs['Spatio-Temporal Graph Convolutional Networks']['source'], 'crossref')
        self.assertEqual(refs['Spatio-Temporal Graph Convolutional Networks']['verified'], 1)
        # Agent 检索任务产出的 bib 导入后待核实, 核实前不能引用
        path = f'paper/p{pid}/lit1/refs.bib'
        self.put_file(path, '@article{wu2019, title={Graph WaveNet for Deep Spatial-Temporal Graph Modeling}, author={Wu, Zonghan}, year={2019}, doi={10.1/gwn}}\n'
                            '@article{dup, title={Spatio-Temporal Graph Convolutional Networks}, author={Yu}, year={2018}}')
        r = self.req(f'/api/papers/{pid}/import-refs', {'path': path}, token='c')
        self.assertEqual((r['added'], r['total']), (['wu2019'], 2))   # 与已有条目重复的不再导入
        wu = next(x for x in self.req(f'/api/papers/{pid}')['refs'] if x['key'] == 'wu2019')
        self.assertEqual((wu['source'], wu['verified']), ('agent', 0))
        owner = 'c' if sec['owner'] == self.li else {self.admin: 'a', self.wang: 'b'}[sec['owner']]
        self.req(f'/api/papers/sections/{sec["id"]}/save', {'content': 'Graph WaveNet [@wu2019] 用自适应邻接矩阵建模空间依赖，并结合扩张卷积刻画长时间依赖关系，是本文的重要对比方法之一。', 'base_rev': 0}, token=owner)
        # 未核实文献现在作为非阻塞提醒返回 warnings，且支持一键批量核实
        g_pre = papers.gate(papers._section(sec['id']), papers._paper(pid), True)
        self.assertIn('尚未核实', ' '.join(g_pre['warnings']))
        self.assertEqual(self.req(f'/api/papers/{pid}/refs/verify-all', {}, token='a')['verified'], 1)
        self.req(f'/api/papers/sections/{sec["id"]}/cite-check', {}, token=owner)
        cite = self.req(f'/api/papers/sections/{sec["id"]}/quality', token=owner)['cites'][0]
        self.req(f'/api/papers/sections/{sec["id"]}/cite-confirm', {'id': cite['id']}, token=owner)
        self.req(f'/api/papers/sections/{sec["id"]}/submit', {}, token=owner)

    def test_placeholders_split_into_human_tasks_once(self):
        pid = self.req('/api/papers', {'title': '交通流预测', 'template': True})['paper_id']
        sec = next(s for s in self.req(f'/api/papers/{pid}')['sections'] if s['title'] == '研究方法')
        tok = {self.admin: 'a', self.wang: 'b', self.li: 'c'}[sec['owner']]
        self.req(f'/api/papers/sections/{sec["id"]}/save', {'content': '数据来自【待补：路口摄像头的采集时段】，样本量为【待补：有效样本数】。', 'base_rev': 0}, token=tok)
        r = self.req(f'/api/papers/sections/{sec["id"]}/split', {}, token=tok)
        self.assertEqual(r['created'], 2)
        self.assertEqual(self.req(f'/api/papers/sections/{sec["id"]}/split', {}, token=tok)['created'], 0)
        ht = store.rows("SELECT * FROM human_tasks WHERE source='paper'")
        self.assertEqual({t['assignee'] for t in ht}, {sec['owner']})
        self.assertTrue(any('有效样本数' in t['title'] for t in ht))
        self.assertEqual(self.req(f'/api/papers/{pid}')['sections'][[s['id'] for s in self.req(f'/api/papers/{pid}')['sections']].index(sec['id'])]['work_total'], 2)

    def test_schedule_flags_infeasible_deadline_and_manual_work_guard(self):
        now = time.time()
        nodes = [{'key': 'a', 'est_hours': 10, 'executor': 'human', 'deps': [], 'owner': 1},
                 {'key': 'b', 'est_hours': 10, 'executor': 'agent', 'deps': ['a']},
                 {'key': 'c', 'est_hours': 2, 'executor': 'human', 'deps': ['b'], 'owner': 1}]
        tight = paper_work.schedule(nodes, now + 2 * 86400, now)
        self.assertFalse(tight['feasible'])
        self.assertIn('a', tight['late'])
        loose = paper_work.schedule(nodes, now + 30 * 86400, now)
        self.assertTrue(loose['feasible'])
        self.assertLess(loose['items']['a']['latest'], loose['items']['b']['latest'])
        self.assertLess(loose['items']['c']['latest'], now + 30 * 86400)   # 截止前预留统稿与审核时间
        pid = self.req('/api/papers', {'title': 'x'})['paper_id']
        r = self.req(f'/api/papers/{pid}/work', {'type': 'experiment', 'title': '招募受试者完成眼动实验', 'executor': 'agent'}, status=409)
        self.assertIn('受试', r['error'])
        lid = self.req(f'/api/papers/{pid}/work', {'type': 'code', 'title': '实现基线模型', 'executor': 'agent', 'est_hours': 2})['link_id']
        h = self.req(f'/api/papers/{pid}/work', {'type': 'human', 'title': '确认研究假设', 'dep_links': [f'L{lid}']})['link_id']
        items = {i['id']: i for i in self.req(f'/api/papers/{pid}/work')['items']}
        self.assertEqual(items[h]['link_deps'], [f'L{lid}'])
        self.assertIn('#', store.row('SELECT detail FROM human_tasks').get('detail'))
        self.req(f'/api/papers/{pid}/work', {'type': 'code', 'title': 'y'}, token='b', status=403)


if __name__ == '__main__':
    unittest.main()
