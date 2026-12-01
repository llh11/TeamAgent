"""论文质量机制: 论据-来源检查、查重、引用核验、运行溯源与投稿前检查。真实 SQLite 与 Flask 测试客户端, 模型打桩。"""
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
import app, store, papers, paper_quality, llm  # noqa: E402

ABSTRACT = ('We propose spatio-temporal graph convolutional networks to tackle the time series prediction problem in traffic domain. '
            'Instead of applying regular convolutional and recurrent units, we formulate the problem on graphs and build the model with complete convolutional structures.')


class Quality(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for obj, key, val in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', str(Path(self.tmp.name) / 'hub.sqlite3')),
                              (store, '_ready', False), (store, '_tenant_ready', set())]:
            p = patch.object(obj, key, val); p.start(); self.addCleanup(p.stop)
        p = patch.dict(app.app.config, TESTING=True); p.start(); self.addCleanup(p.stop)
        p = patch.object(papers.jobs, 'start', side_effect=lambda kind, fn, *a: fn(*a) and 0); p.start(); self.addCleanup(p.stop)
        self.c = app.app.test_client()
        self.admin = store.run('INSERT INTO members(name,role,token,skills,created_at) VALUES(?,?,?,?,?)', ('lead', 'admin', 'a', '统稿', time.time()))
        self.li = store.run('INSERT INTO members(name,role,token,skills,created_at) VALUES(?,?,?,?,?)', ('li', 'member', 'c', '引言, 实验', time.time()))
        store.set_cfg('relay_url', 'http://relay.example')
        self.pid = self.req('/api/papers', {'title': 'Traffic forecasting', 'lang': 'en'})['paper_id']
        self.sid = self.req(f'/api/papers/{self.pid}/sections', {'title': 'Related Work', 'owner': self.li, 'reviewer': self.admin, 'mode': 'human'})['section_id']
        self.req(f'/api/papers/{self.pid}/refs', {'title': 'Spatio-Temporal Graph Convolutional Networks', 'authors': 'Yu, Bing', 'year': '2018', 'key': 'yu2018'})
        store.run('UPDATE paper_refs SET abstract=? WHERE key=?', (ABSTRACT, 'yu2018'))

    def req(self, path, body=None, token='a', status=200):
        r = self.c.open(path, method='GET' if body is None else 'POST', json=body, headers={'Authorization': 'Bearer ' + token})
        self.assertEqual(r.status_code, status, (path, r.status_code, r.get_json(silent=True)))
        return r.get_json(silent=True)

    def write(self, text):
        s = papers._section(self.sid)
        self.req(f'/api/papers/sections/{self.sid}/save', {'content': text, 'base_rev': s['rev']}, token='c')
        self.req(f'/api/papers/sections/{self.sid}/lock', {'release': True}, token='c')

    def problems(self):
        return ' '.join(self.req(f'/api/papers/sections/{self.sid}/quality', token='c')['problems'])

    def test_evidence_check_requires_sources_for_numbers_and_strong_claims(self):
        bad = paper_quality.evidence_check('Our model significantly outperforms all baselines. MAE drops by 12.4% on PEMS04.\n\nThe field began in 2015.')
        self.assertEqual(len(bad), 2)   # 年份不算数据
        ok = paper_quality.evidence_check('Our model outperforms STGCN [@yu2018]. MAE is 19.42 (来源：paper/p1/w2/results.json). 【待补：显著性检验 p 值】 drops 3.1%.')
        self.assertEqual(ok, [])
        self.write('Graph models have been widely used. Our method improves accuracy by 23.5% over prior work.')
        self.assertIn('没有来源', self.problems())

    def test_similarity_blocks_copied_abstract_unless_cited_and_internal_duplicates(self):
        self.write(ABSTRACT)
        q = self.req(f'/api/papers/sections/{self.sid}/quality', token='c')
        self.assertGreater(q['similarity']['overall'], 80)
        self.assertTrue(q['similarity']['items'][0]['blocking'])
        self.assertIn('查重', ' '.join(q['problems']))
        self.write(ABSTRACT + ' [@yu2018]')
        q = self.req(f'/api/papers/sections/{self.sid}/quality', token='c')
        self.assertFalse(any(i['blocking'] for i in q['similarity']['items']))   # 注明引用后不阻止(仍显示相似度)
        self.assertTrue(q['similarity']['items'][0]['cited'])
        # 与本论文其他章节大段重复, 即使有引用也阻止
        other = self.req(f'/api/papers/{self.pid}/sections', {'title': 'Introduction', 'owner': self.admin, 'mode': 'human'})['section_id']
        self.req(f'/api/papers/sections/{other}/save', {'content': ABSTRACT + ' [@yu2018]', 'base_rev': 0})
        self.assertTrue(any(i['blocking'] and i['kind'] == 'section' for i in paper_quality.similarity(self.pid, self.sid)['items']))
        rep = self.req(f'/api/papers/{self.pid}/similarity')
        self.assertEqual(len(rep['sections']), 2)
        self.assertIn('不能替代', rep['note'])

    def test_citation_check_marks_unsupported_and_blocks_confirmation(self):
        self.write('STGCN builds traffic models with complete convolutional structures [@yu2018]. '
                   'STGCN was the first model to use large language models for traffic [@yu2018].')
        self.assertIn('尚未核验', self.problems())
        pairs = paper_quality.citing_pairs(papers._section(self.sid)['content'])
        reply = {'items': [{'id': pairs[0]['id'], 'verdict': 'supported', 'reason': '摘要明确提到卷积结构'},
                           {'id': pairs[1]['id'], 'verdict': 'unsupported', 'reason': '摘要未涉及大语言模型'}]}
        with patch.object(llm, 'chat', return_value=json.dumps(reply)) as chat:
            self.req(f'/api/papers/sections/{self.sid}/cite-check', {}, token='c')
        self.assertIn(ABSTRACT[:40], chat.call_args[0][0][1]['content'])   # 以文献摘要为依据
        q = self.req(f'/api/papers/sections/{self.sid}/quality', token='c')
        self.assertEqual([c['verdict'] for c in q['cites']], ['supported', 'unsupported'])
        self.assertIn('不符', ' '.join(q['problems']))
        self.req(f'/api/papers/sections/{self.sid}/cite-confirm', {'id': pairs[1]['id']}, token='c', status=409)   # 不支持的不能确认放行
        # 修改正文后, 未改动的句子沿用核验结论, 只有新句子需要重新核验
        self.write('STGCN builds traffic models with complete convolutional structures [@yu2018]. It formulates the problem on graphs [@yu2018].')
        q = self.req(f'/api/papers/sections/{self.sid}/quality', token='c')
        self.assertEqual([c['verdict'] for c in q['cites']], ['supported', 'pending'])

    def test_result_provenance_must_match_repository_file(self):
        lid = self.req(f'/api/papers/{self.pid}/work', {'type': 'experiment', 'title': 'Run main experiment', 'executor': 'agent', 'assignee': self.li,
                                                        'sections': [self.sid]})['link_id']
        link = store.row('SELECT * FROM paper_links WHERE id=?', (lid,))
        path = link['prefix'] + 'results.json'
        data = b'{"Ours": {"MAE": 19.42}}'
        store.run('INSERT INTO files(path,rev,sha,size,author,task_id,updated_at,deleted,content) VALUES(?,1,?,?,?,?,?,0,?)',
                  (path, hashlib.sha256(data).hexdigest(), len(data), self.li, link['ref_id'], time.time(), data))
        self.assertFalse(paper_quality.provenance_of(path)['trusted'])
        self.req('/api/papers/provenance', {'task_id': link['ref_id'], 'files': {path: {'sha': hashlib.sha256(data).hexdigest(), 'cmd': 'python run.py'}},
                                            'commands': [{'cmd': 'python run.py', 'exit': 0, 'secs': 12}]}, token='a', status=403)   # 只能由执行人上报
        self.req('/api/papers/provenance', {'task_id': link['ref_id'], 'files': {path: {'sha': hashlib.sha256(data).hexdigest(), 'cmd': 'python run.py'},
                                                                                  'hub/app.py': {'sha': '0' * 64}}}, token='c')
        pv = paper_quality.provenance_of(path)
        self.assertTrue(pv['trusted'])
        self.assertEqual(json.loads(store.row('SELECT provenance FROM paper_links WHERE id=?', (lid,))['provenance'])['files'].keys(), {path})
        snip = self.req(f'/api/papers/sections/{self.sid}/result', {'path': path}, token='c')['snippet']
        # 运行之后文件被改动: 溯源失效, 插入的结果不能提交
        store.run('UPDATE files SET sha=?, content=? WHERE path=?', (hashlib.sha256(b'{"Ours": {"MAE": 9.9}}').hexdigest(), b'{"Ours": {"MAE": 9.9}}', path))
        self.assertIn('改动', paper_quality.provenance_of(path)['reason'])
        self.write('Results are shown below.\n\n' + snip)
        self.assertIn('运行溯源', self.problems())

    def test_presubmit_creates_human_tasks_once(self):
        r = self.req(f'/api/papers/{self.pid}/presubmit', {'limit': 10})
        self.assertEqual(r['created'], 3)
        self.assertEqual(self.req(f'/api/papers/{self.pid}/presubmit', {})['created'], 0)
        t = store.row("SELECT * FROM human_tasks WHERE title='官方查重并上传报告'")
        self.assertIn('低于 10%', t['criteria'])
        self.assertEqual(t['need_files'], 1)


if __name__ == '__main__':
    unittest.main()
