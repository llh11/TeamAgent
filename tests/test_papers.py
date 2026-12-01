"""协同科研写作: 分工、写作方式、编辑锁与版本冲突、AI 建议与采纳、提交门槛、审核、规划提案、调度和导出。
使用真实 SQLite 与 Flask 测试客户端; 模型调用打桩, 后台作业同步执行。"""
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT / 'shared')]
import app, store, papers, llm


class ModelMetrics(unittest.TestCase):
    def test_output_cap_and_connection_retry_preserve_complete_response(self):
        with patch.object(llm, '_chat_once', side_effect=[llm.OutputLimit('cut'), OSError('disconnect'), '{"sections":[]}']) as request, \
                patch.object(llm.time, 'sleep'):
            retries = []
            self.assertEqual(llm.chat([{'role': 'user', 'content': 'plan'}], max_tokens=8000, validate=llm.extract_json,
                                      on_retry=retries.append), '{"sections":[]}')
        self.assertEqual([c.args[2] for c in request.call_args_list], [8000, 16000, 16000])
        self.assertEqual(len(retries), 2)
        self.assertGreaterEqual(request.call_args.args[4], 179)

    def test_provider_limit_falls_back_and_auth_error_is_not_retried(self):
        with patch.object(llm, '_chat_once', side_effect=[llm.ModelHTTPError('max_tokens exceeds limit', 400), 'ok']) as request:
            self.assertEqual(llm.chat([], max_tokens=16000), 'ok')
            self.assertEqual([c.args[2] for c in request.call_args_list], [16000, 8000])
        with patch.object(llm, '_chat_once', side_effect=llm.ModelHTTPError('unauthorized', 401)) as request:
            with self.assertRaises(llm.ModelHTTPError):
                llm.chat([])
            self.assertEqual(request.call_count, 1)

    def test_unfinished_stream_and_outer_json_cannot_be_used_as_results(self):
        with self.assertRaises(llm.IncompleteResponse):
            llm._read_stream([b'data: {"choices":[{"delta":{"content":"partial"}}]}\n'], time.time() + 10)
        with self.assertRaises(ValueError):
            llm.extract_json('{"sections":[{"title":"nested"}')

    def test_stream_reports_only_observed_counts_and_keeps_reasoning_private(self):
        samples, now = [], [0.0]

        def stream():
            events = [
                {'model': 'observed', 'choices': [{'delta': {'reasoning_content': 'private'}}]},
                {'choices': [{'delta': {'content': '答案'}}], 'usage': {'prompt_tokens': 20, 'completion_tokens': 10}},
                {'choices': [{'delta': {'content': '完'}, 'finish_reason': 'stop'}],
                 'usage': {'prompt_tokens': 20, 'completion_tokens': 18, 'completion_tokens_details': {'reasoning_tokens': 0}}},
            ]
            for i, event in enumerate(events, 1):
                now[0] = i * 1.25
                yield ('data: ' + json.dumps(event) + '\n').encode()
            yield b'data: [DONE]\n'

        with patch.object(llm.time, 'monotonic', side_effect=lambda: now[0]):
            metrics = llm._ModelMetrics(samples.append, 'requested')
            self.assertEqual(llm._read_stream(stream(), time.time() + 10, metrics=metrics), '答案完')
        self.assertEqual(samples[1]['phase'], 'reasoning')
        self.assertNotIn('reasoning_tokens', samples[1])
        self.assertIsNone(samples[2]['tokens_per_second'])
        self.assertEqual(samples[3]['tokens_per_second'], 6.4)
        self.assertEqual(samples[-1]['model'], 'observed')
        self.assertEqual(samples[-1]['reasoning_tokens'], 0)
        self.assertEqual(samples[-1]['output_tokens'], 18)
        self.assertEqual(samples[-1]['average_tokens_per_second'], 4.8)
        self.assertNotIn('private', json.dumps(samples))


class Papers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for obj, key, val in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', str(Path(self.tmp.name) / 'hub.sqlite3')),
                              (store, '_ready', False), (store, '_tenant_ready', set())]:
            p = patch.object(obj, key, val); p.start(); self.addCleanup(p.stop)
        p = patch.dict(app.app.config, TESTING=True); p.start(); self.addCleanup(p.stop)
        p = patch.object(papers.jobs, 'start', side_effect=lambda kind, fn, *a: fn(*a) and 0); p.start(); self.addCleanup(p.stop)
        p = patch.object(papers.jobs, 'run_existing', side_effect=lambda jid, fn, *a: fn(*a) and jid); p.start(); self.addCleanup(p.stop)
        self.c = app.app.test_client()
        self.admin = self.member('lead', 'admin', 'a', '统稿, 评审')
        self.ml = self.member('wang', 'member', 'b', '方法, 实验, 深度学习')
        self.lit = self.member('li', 'member', 'c', '文献综述, 引言, 背景')
        store.set_cfg('project_name', 'p')

    def member(self, name, role, token, skills=''):
        return store.run('INSERT INTO members(name,role,token,skills,created_at) VALUES(?,?,?,?,?)', (name, role, token, skills, time.time()))

    def req(self, path, body=None, token='a', status=200):
        r = self.c.open(path, method='GET' if body is None else 'POST', json=body, headers={'Authorization': 'Bearer ' + token})
        self.assertEqual(r.status_code, status, (path, r.status_code, r.get_json(silent=True)))
        return r.get_json(silent=True)

    def paper(self, **kw):
        body = dict(title='基于图神经网络的交通流预测', kind='paper', template=True, goal='在公开数据集上验证')
        body.update(kw)
        pid = self.req('/api/papers', body)['paper_id']
        return pid, {s['title']: s for s in self.req(f'/api/papers/{pid}')['sections']}

    def token(self, mid):
        return {self.admin: 'a', self.ml: 'b', self.lit: 'c'}[mid]

    def test_template_assigns_by_skill_and_marks_core_sections(self):
        pid, secs = self.paper()
        self.assertEqual(secs['研究方法']['owner'], self.ml)
        self.assertEqual(secs['引言']['owner'], self.lit)
        self.assertTrue(secs['研究方法']['core'])
        self.assertFalse(secs['引言']['core'])
        for s in secs.values():
            self.assertNotEqual(s['owner'], s['reviewer'])
            self.assertEqual(s['mode'], 'ai')   # AI 优先: 默认 AI 起草 · 人核改
        # 同名章节会被拒绝, 避免两人写重复内容
        self.req(f'/api/papers/{pid}/sections', {'title': '引言'}, status=409)
        # 普通成员不能调整他人论文的分工
        self.req(f'/api/papers/{pid}/sections', {'title': '附录'}, token='c', status=403)

    def test_mode_choice_respects_core_sections_and_policy(self):
        pid, secs = self.paper()
        method, intro = secs['研究方法']['id'], secs['引言']['id']
        # 负责人可以改为人写; 核心章节同样可以交给 AI 起草(只标为重点核对)
        self.req(f'/api/papers/sections/{method}', {'mode': 'human'}, token='b')
        self.req(f'/api/papers/sections/{method}', {'mode': 'ai'}, token='b')
        self.req(f'/api/papers/sections/{intro}', {'mode': 'human'}, token='b', status=403)  # 不是负责人
        self.req(f'/api/papers/sections/{intro}', {'mode': 'human'}, token='c')
        # 论文关闭 AI 起草后不能再选 AI 起草
        self.req(f'/api/papers/{pid}', {'ai_policy': {'draft': False}})
        rel = secs['相关工作']
        self.req(f'/api/papers/sections/{intro}', {'mode': 'ai'}, token='c', status=400)
        self.req(f'/api/papers/sections/{rel["id"]}', {'mode': 'assist'}, token=self.token(rel['owner']))

    def test_lock_and_version_prevent_conflicting_edits(self):
        pid, secs = self.paper()
        sid = secs['引言']['id']
        self.req(f'/api/papers/sections/{sid}/lock', {}, token='b', status=403)   # 非负责人不能编辑正文
        self.assertTrue(self.req(f'/api/papers/sections/{sid}/lock', {}, token='c')['lock']['mine'])
        r = self.req(f'/api/papers/sections/{sid}/lock', {}, token='a', status=423)   # 管理员也要等锁
        self.assertEqual(r['holder'], 'li')
        self.req(f'/api/papers/sections/{sid}/save', {'content': '第一版引言内容', 'base_rev': 0}, token='a', status=423)
        self.assertEqual(self.req(f'/api/papers/sections/{sid}/save', {'content': '交通流预测是智能交通的核心问题。', 'base_rev': 0}, token='c')['rev'], 1)
        # 基于旧版本保存会被拒绝并返回最新内容
        r = self.req(f'/api/papers/sections/{sid}/save', {'content': '另一个版本', 'base_rev': 0}, token='c', status=409)
        self.assertEqual(r['conflict']['rev'], 1)
        self.req(f'/api/papers/sections/{sid}/lock', {'release': True}, token='c')
        # 锁释放后管理员可以编辑; 强制解锁写入审计
        self.req(f'/api/papers/sections/{sid}/lock', {}, token='a')
        self.req(f'/api/papers/sections/{sid}/lock', {'force': True}, token='a')
        self.assertTrue(store.row("SELECT 1 x FROM audit_log WHERE kind='paper.unlock'"))
        # 其他成员提修改建议, 负责人采纳后成为新版本
        self.req(f'/api/papers/sections/{sid}/suggestions', {'content': '交通流预测是智能交通系统的核心问题之一。', 'base_rev': 1}, token='b')
        self.req(f'/api/papers/sections/{sid}/suggestions', {'content': 'x'}, token='c', status=400)
        sug = self.req(f'/api/papers/sections/{sid}')['suggestions'][0]
        self.assertEqual(sug['kind'], 'edit')
        self.req(f'/api/papers/suggestions/{sug["id"]}/accept', {}, token='b', status=403)
        self.assertEqual(self.req(f'/api/papers/suggestions/{sug["id"]}/accept', {}, token='c')['rev'], 2)
        rev = store.row('SELECT * FROM paper_revisions WHERE section_id=? AND rev=2', (sid,))
        self.assertEqual(rev['origin'], 'human')
        self.assertIn('建议人 wang', rev['note'])

    def test_ai_draft_is_a_suggestion_with_integrity_checks_and_gated_submit(self):
        store.set_cfg('relay_url', 'http://relay.example')
        pid, secs = self.paper()
        sid = secs['相关工作']['id']
        self.req(f'/api/papers/sections/{sid}', {'owner': self.lit, 'reviewer': self.admin})
        self.req(f'/api/papers/{pid}/refs', {'bibtex': '@article{kipf2017, title={Semi-Supervised Classification with GCN}, author={Kipf, Thomas and Welling, Max}, year={2017}, journal={ICLR}}'})
        # 负责人改为人工撰写后 AI 不起草; 默认 AI 起草
        self.req(f'/api/papers/sections/{sid}', {'mode': 'human'}, token='c')
        self.req(f'/api/papers/sections/{sid}/ai', {'action': 'draft'}, token='c', status=403)
        self.req(f'/api/papers/sections/{sid}', {'mode': 'ai'}, token='c')
        draft = {'purpose': '引言论证', 'content': '图卷积网络 [@kipf2017] 在节点分类上取得 81.5% 的准确率 [@fake2020]。【待补：交通领域的代表工作】', 'verify': ['核实准确率']}
        with patch.object(llm, 'chat', return_value=json.dumps(draft, ensure_ascii=False)) as chat:
            self.req(f'/api/papers/sections/{sid}/ai', {'action': 'draft'}, token='c')
        prompt = chat.call_args[0][0]
        self.assertIn('不得编造', prompt[0]['content'])
        self.assertIn('kipf2017', prompt[1]['content'])
        d = self.req(f'/api/papers/sections/{sid}')
        self.assertIn('81.5%', d['section']['content'])   # 章节尚无人工版本: AI 初稿直接成为正文, 由负责人核改
        sug = d['suggestions'][0]
        self.assertEqual(sug['state'], 'accepted')
        warns = ' '.join(sug['detail']['warnings'])
        self.assertIn('fake2020', warns)
        self.assertIn('81.5%', warns)
        self.assertEqual(store.row('SELECT origin FROM paper_revisions WHERE section_id=?', (sid,))['origin'], 'ai')
        # 人改过之后, 再次起草只作为建议, 不覆盖人工修改
        cur = self.req(f'/api/papers/sections/{sid}')['section']
        self.req(f'/api/papers/sections/{sid}/save', {'content': cur['content'] + '（人工补充）', 'base_rev': cur['rev']}, token='c')
        with patch.object(llm, 'chat', return_value=json.dumps(draft, ensure_ascii=False)):
            self.req(f'/api/papers/sections/{sid}/ai', {'action': 'draft'}, token='c')
        d = self.req(f'/api/papers/sections/{sid}')
        self.assertIn('人工补充', d['section']['content'])
        self.assertEqual(d['suggestions'][0]['state'], 'ready')
        # 轻量 AI-Native 门槛: 硬拦截占位符与库外引用，不再用弹窗声明或自动批注卡死提交
        r = self.req(f'/api/papers/sections/{sid}/submit', {}, token='c', status=422)
        problems = ' '.join(r['gate']['problems'])
        for word in ('待补', 'fake2020'):
            self.assertIn(word, problems)
        sec = self.req(f'/api/papers/sections/{sid}')['section']
        fixed = '图卷积网络 [@kipf2017] 将卷积推广到图结构数据，为交通路网建模提供了基础。后续工作在时空依赖建模方面不断改进，本文在此基础上展开研究。'
        self.req(f'/api/papers/sections/{sid}/save', {'content': fixed, 'base_rev': sec['rev']}, token='c')
        # 质量核验仍可在「质量」页按需查看，但不再硬阻断提交
        self.req(f'/api/papers/sections/{sid}/cite-check', {}, token='c')
        q = self.req(f'/api/papers/sections/{sid}/quality', token='c')
        self.assertEqual(q['cites'][0]['verdict'], 'unclear')
        self.req(f'/api/papers/sections/{sid}/cite-confirm', {'id': q['cites'][0]['id']}, token='c')
        self.req(f'/api/papers/sections/{sid}/submit', {'confirm_ai': True}, token='c')
        self.req(f'/api/papers/sections/{sid}/save', {'content': fixed + '补充', 'base_rev': sec['rev'] + 1}, token='c', status=409)
        self.req(f'/api/papers/sections/{sid}/review', {'decision': 'approve'}, token='c', status=403)   # 不能审核自己的章节
        self.req(f'/api/papers/sections/{sid}/review', {'decision': 'rework'}, token='a', status=400)    # 退回须写原因
        self.assertEqual(self.req(f'/api/papers/sections/{sid}/review', {'decision': 'approve'}, token='a')['status'], 'done')
        self.req(f'/api/papers/sections/{sid}/reopen', {}, token='c', status=400)
        self.req(f'/api/papers/sections/{sid}/reopen', {'reason': '补充新文献'}, token='c')
        # 声明里如实记录 AI 起草
        st = self.req(f'/api/papers/{pid}/statement')
        self.assertIn('相关工作', st['text'])
        self.assertIn('AI 起草', st['text'])

    def test_polish_flags_changed_numbers_and_human_mode_blocks_polish(self):
        store.set_cfg('relay_url', 'http://relay.example')
        pid, secs = self.paper()
        sid = secs['实验设计']['id']
        self.req(f'/api/papers/sections/{sid}', {'mode': 'human'}, token='b')
        self.req(f'/api/papers/sections/{sid}/save', {'content': '我们在 PEMS04 数据集上训练 200 轮，学习率 0.001，批大小 64。', 'base_rev': 0}, token='b')
        self.req(f'/api/papers/sections/{sid}/ai', {'action': 'polish'}, token='b', status=403)
        self.req(f'/api/papers/sections/{sid}', {'mode': 'assist'}, token='b')
        reply = {'content': '我们在 PEMS04 数据集上训练 300 轮，学习率设为 0.001，批大小为 64。', 'changes': ['调整语序']}
        with patch.object(llm, 'chat', return_value=json.dumps(reply, ensure_ascii=False)):
            self.req(f'/api/papers/sections/{sid}/ai', {'action': 'polish'}, token='b')
        sug = self.req(f'/api/papers/sections/{sid}')['suggestions'][0]
        warns = ' '.join(sug['detail']['warnings'])
        self.assertIn('300', warns)
        self.assertIn('200', warns)
        # 采纳前正文变化, 需要确认覆盖
        self.req(f'/api/papers/sections/{sid}/save', {'content': '我们在 PEMS04 数据集上训练 200 轮。', 'base_rev': 1}, token='b')
        self.req(f'/api/papers/suggestions/{sug["id"]}/accept', {}, token='b', status=409)
        self.req(f'/api/papers/suggestions/{sug["id"]}/accept', {'force': True, 'content': '我们在 PEMS04 上训练 200 轮。'}, token='b')
        # 审读不改正文, 任何写作方式都可以请求
        with patch.object(llm, 'chat', return_value=json.dumps({'items': [{'kind': 'evidence', 'quote': '训练 200 轮', 'comment': '说明收敛依据'}], 'summary': '基本清楚'})):
            self.req(f'/api/papers/sections/{sid}/ai', {'action': 'review'}, token='b')
        rv = self.req(f'/api/papers/sections/{sid}')['suggestions'][0]
        self.assertEqual(rv['kind'], 'review')
        self.req(f'/api/papers/suggestions/{rv["id"]}/accept', {}, token='b', status=409)

    def test_plan_proposal_is_normalized_and_confirmed_by_people(self):
        store.set_cfg('relay_url', 'http://relay.example')
        pid = self.req('/api/papers', {'title': '城市热岛效应研究', 'kind': 'proposal'})['paper_id']
        plan = {'sections': [
            {'key': 's1', 'title': '研究背景', 'brief': '热岛现状', 'core': False, 'mode': 'ai', 'owner': 'li', 'reviewer': 'li', 'due_days': 3},
            {'key': 's2', 'title': '研究方法与技术路线', 'brief': '遥感反演', 'core': True, 'mode': 'ai', 'owner': '不存在', 'reviewer': 'lead', 'deps': ['s1', 's3']},
            {'key': 's3', 'title': '预期成果', 'mode': 'human', 'owner': 'lead', 'reviewer': 'wang', 'deps': ['s2']}],
            'human_tasks': [{'title': '采集三个季度的地表温度数据', 'assignee': 'wang', 'criteria': ['覆盖 2024 年三个季度', '附数据来源说明'], 'need_files': 1}],
            'notes': '方法章节由人撰写'}
        with patch.object(llm, 'chat', return_value=json.dumps(plan, ensure_ascii=False)):
            self.req(f'/api/papers/{pid}/plan', {'goal': '申请市级基金', 'mode':'extended'})
        prop = self.req(f'/api/papers/{pid}')['paper']['proposal']
        rows = {r['title']: r for r in prop['sections']}
        self.assertEqual(rows['研究方法与技术路线']['mode'], 'ai')   # AI 优先: 核心章节也由 AI 起草, 标为重点核对
        self.assertTrue(rows['研究方法与技术路线']['core'])
        self.assertEqual(rows['研究方法与技术路线']['owner'], self.ml)    # 无效姓名按技能分配
        self.assertNotEqual(rows['研究背景']['reviewer'], rows['研究背景']['owner'])
        self.assertEqual(rows['研究方法与技术路线']['deps'], ['s1'])       # 只保留指向前面章节的依赖
        # 人在确认时修改: 背景改为人写, 预期成果不采用; 核心章节改为 AI 起草但未确认 -> 该项被拒
        r = self.req(f'/api/papers/{pid}/proposal', {'sections': [{'mode': 'human'}, {'mode': 'ai'}, {'include': False}]}, token='a')
        self.assertEqual(len(r['sections']), 2)
        # AI 起草的章节自动派发为原有任务表中的写作任务, 由负责人的本地 Agent 领取
        wt = store.row("SELECT * FROM tasks WHERE title LIKE '[论文·写作]%'")
        self.assertIn('研究方法与技术路线', wt['title'])
        self.assertEqual(wt['assignee'], self.ml)
        self.assertEqual(json.loads(wt['owns']), [f'paper/p{pid}/sections/s{r["sections"][1]}/'])
        self.assertEqual(len(r['human_tasks']), 1)
        secs = self.req(f'/api/papers/{pid}')['sections']
        self.assertEqual([(s['title'], s['mode']) for s in secs], [('研究背景', 'human'), ('研究方法与技术路线', 'ai')])
        ht = store.row('SELECT * FROM human_tasks')
        self.assertEqual((ht['assignee'], ht['source']), (self.ml, 'paper'))
        self.assertIsNone(self.req(f'/api/papers/{pid}')['paper']['proposal'])
        self.req(f'/api/papers/{pid}/proposal', {}, status=409)

    def test_rule_rebalance_moves_overdue_section_only_after_confirmation(self):
        pid, secs = self.paper()
        sid = secs['研究方法']['id']
        store.run('UPDATE paper_sections SET due_ts=?, updated=? WHERE id=?', (time.time() - 3600, time.time() - 7200, sid))
        locked = secs['实验设计']['id']
        store.run('UPDATE paper_sections SET due_ts=?, lock_by=?, lock_until=? WHERE id=?', (time.time() - 3600, self.ml, time.time() + 100, locked))
        r = self.req(f'/api/papers/{pid}/rebalance', {})
        self.assertEqual(r['result']['source'], 'rule')
        prop = self.req(f'/api/papers/{pid}')['paper']['proposal']
        ids = [m['section_id'] for m in prop['moves']]
        self.assertIn(sid, ids)
        self.assertNotIn(locked, ids)   # 正在编辑的章节不调度
        self.assertEqual(store.row('SELECT owner FROM paper_sections WHERE id=?', (sid,))['owner'], self.ml)   # 提案未确认前不生效
        self.req(f'/api/papers/{pid}/proposal', {})
        self.assertNotEqual(store.row('SELECT owner FROM paper_sections WHERE id=?', (sid,))['owner'], self.ml)

    def test_refs_export_and_cited_refs_cannot_be_deleted(self):
        pid, secs = self.paper()
        bib = """@inproceedings{yu2018, title={Spatio-Temporal Graph Convolutional Networks}, author={Yu, Bing and Yin, Haoteng}, booktitle={IJCAI}, year={2018}}
@article{li2018dcrnn, title = "Diffusion Convolutional Recurrent Neural Network", author = {Li, Yaguang}, journal = {ICLR}, year = 2018, doi={10.1/abc}}"""
        r = self.req(f'/api/papers/{pid}/refs', {'bibtex': bib}, token='c')
        self.assertEqual(r['added'], ['yu2018', 'li2018dcrnn'])
        self.req(f'/api/papers/{pid}/refs', {'bibtex': bib}, token='c', status=400)   # 重复导入不新增
        k = self.req(f'/api/papers/{pid}/refs', {'title': 'Attention Is All You Need', 'authors': 'Vaswani, Ashish', 'year': '2017'})['added'][0]
        self.assertEqual(k, 'vaswani2017')
        sid = secs['引言']['id']
        self.req(f'/api/papers/sections/{sid}/save', {'content': '时空图卷积 [@li2018dcrnn; @yu2018] 被广泛采用，公式 $a_{ij}$ 表示 50% 权重。', 'base_rev': 0}, token='c')
        md = self.req(f'/api/papers/{pid}/export?fmt=md')['text']
        self.assertIn('[1,2]', md)
        self.assertIn('[1] Li, Yaguang. Diffusion Convolutional Recurrent Neural Network[J]. ICLR, 2018. DOI: 10.1/abc.', md)
        self.assertIn('AI 使用声明', md)
        tex = self.req(f'/api/papers/{pid}/export?fmt=tex')['text']
        self.assertIn('\\cite{li2018dcrnn,yu2018}', tex)
        self.assertIn('$a_{ij}$', tex)   # 公式不转义
        self.assertIn('50\\%', tex)
        self.assertIn('@inproceedings{yu2018', self.req(f'/api/papers/{pid}/export?fmt=bib')['text'])
        ref = next(x for x in self.req(f'/api/papers/{pid}')['refs'] if x['key'] == 'yu2018')
        self.assertTrue(ref['used'])
        self.req(f'/api/papers/refs/{ref["id"]}/delete', {}, token='c', status=409)
        saved = self.req(f'/api/papers/{pid}/export', {'fmt': 'md', 'save': True}, token='c')
        self.assertEqual(saved['asset']['folder'], '论文')

    def test_mine_lists_open_sections_and_agent_drafts_follow_mode(self):
        pid, secs = self.paper()
        mine = self.req('/api/papers/mine', token='b')['sections']
        self.assertTrue(all(s['owner'] == self.ml for s in mine) and mine)
        sid = secs['研究方法']['id']
        self.req(f'/api/papers/sections/{sid}', {'mode': 'human'}, token='b')
        self.req(f'/api/papers/sections/{sid}/suggestions', {'content': 'Agent 草稿', 'agent': True}, token='b', status=403)  # 人工撰写
        self.req(f'/api/papers/sections/{sid}', {'mode': 'assist'}, token='b')
        self.req(f'/api/papers/sections/{sid}/suggestions', {'content': 'Agent 草稿', 'agent': True}, token='b', status=403)  # 辅助模式只收润色稿
        self.req(f'/api/papers/sections/{sid}/suggestions', {'content': 'Agent 润色稿', 'agent': True, 'polish': True}, token='b')
        self.req(f'/api/papers/sections/{secs["引言"]["id"]}/suggestions', {'content': 'x', 'agent': True, 'polish': True}, token='b', status=403)

    def test_teamctl_paper_lists_pulls_and_submits_agent_drafts(self):
        import argparse, contextlib, io, os
        sys.path.insert(0, str(ROOT / 'client'))
        import teamctl
        pid, secs = self.paper()
        sid = secs['引言']['id']
        self.req(f'/api/papers/sections/{sid}', {'mode': 'ai'}, token='c')
        call = lambda path, body=None, **kw: self.c.open(
            path, method='GET' if body is None else 'POST', json=body, headers={'Authorization': 'Bearer c'}).get_json()
        ns = lambda action, id=None, file=None, polish=False, note=None: argparse.Namespace(action=action, id=id, file=file, polish=polish, note=note)
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as d, patch.object(teamctl, 'call', call), contextlib.redirect_stdout(out):
            draft = os.path.join(d, 'intro.md')
            Path(draft).write_text('交通流预测研究综述初稿【待补：数据集规模】', encoding='utf-8')
            teamctl.cmd_paper(ns('list'))
            teamctl.cmd_paper(ns('pull', str(sid), os.path.join(d, 'x.md')))
            teamctl.cmd_paper(ns('draft', str(sid), draft, note='由本地 Agent 起草'))
        text = out.getvalue()
        self.assertIn('引言', text)
        self.assertIn('已提交草稿建议', text)
        sug = store.row('SELECT * FROM paper_suggestions WHERE section_id=?', (sid,))
        self.assertEqual((sug['kind'], sug['origin'], sug['state']), ('agent', 'agent', 'ready'))

    def test_studio_proxy_allows_paper_endpoints(self):
        sys.path.insert(0, str(ROOT / 'client'))
        import agent_studio as S
        for path in ('/api/papers', '/api/papers/3', '/api/papers/sections/4', '/api/papers/sections/4/revisions/2',
                     '/api/papers/3/statement', '/api/papers/3/export?fmt=md'):
            self.assertTrue(S.Studio.HUB_GET.fullmatch(path), path)
        for path in ('/api/papers', '/api/papers/3', '/api/papers/3/sections', '/api/papers/3/refs', '/api/papers/3/plan', '/api/papers/3/rebalance',
                     '/api/papers/3/proposal', '/api/papers/3/check', '/api/papers/3/export', '/api/papers/sections/4/lock', '/api/papers/sections/4/save',
                     '/api/papers/sections/4/ai', '/api/papers/sections/4/submit', '/api/papers/sections/4/review', '/api/papers/sections/4/reopen',
                     '/api/papers/sections/4/comments', '/api/papers/sections/4/suggestions', '/api/papers/sections/4/delete',
                     '/api/papers/suggestions/5/accept', '/api/papers/suggestions/5/dismiss', '/api/papers/comments/6/resolve', '/api/papers/refs/7/delete'):
            self.assertTrue(S.Studio.HUB_POST.fullmatch(path), path)
        self.assertFalse(S.Studio.HUB_POST.fullmatch('/api/papers/3/../../admin'))


if __name__ == '__main__':
    unittest.main()
