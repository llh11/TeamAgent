"""科研 · 论文项目: 项目性质与开发项目分开、章节写作作为原有 Agent 任务调度、Agent 推送初稿写入正文、
人员事项看板、提交时 AI 预审、按批注让 AI 修订。"""
import base64
import io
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


class ResearchProjects(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for obj, key, val in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', str(Path(self.tmp.name) / 'hub.sqlite3')),
                              (store, '_ready', False), (store, '_tenant_ready', set())]:
            p = patch.object(obj, key, val); p.start(); self.addCleanup(p.stop)
        p = patch.dict(app.app.config, TESTING=True); p.start(); self.addCleanup(p.stop)
        p = patch.object(papers.jobs, 'start', side_effect=lambda kind, fn, *a: fn(*a) and 0); p.start(); self.addCleanup(p.stop)
        self.c = app.app.test_client()
        self.admin = self.member('lead', 'admin', 'a', '统稿, 评审')
        self.wang = self.member('wang', 'member', 'b', '方法, 实验, 结果')
        self.li = self.member('li', 'member', 'c', '引言, 文献综述, 背景')
        store.set_cfg('project_name', '主站开发')
        store.set_cfg('brief', '做一个网站')

    def member(self, name, role, token, skills=''):
        return store.run('INSERT INTO members(name,role,token,skills,created_at) VALUES(?,?,?,?,?)', (name, role, token, skills, time.time()))

    def req(self, path, body=None, token='a', status=200, pid=None):
        r = self.c.open(path, method='GET' if body is None else 'POST', json=body,
                        headers={'Authorization': 'Bearer ' + token, 'X-Project-ID': pid or self.pid})
        self.assertEqual(r.status_code, status, (path, r.status_code, r.get_json(silent=True)))
        return r.get_json(silent=True)

    def q(self, sql, args=()):
        with store.project_scope(self.pid):
            return store.row(sql, args)

    def x(self, sql, args=()):
        with store.project_scope(self.pid):
            return store.run(sql, args)

    def research(self):
        self.pid = 'default'
        r = self.req('/api/projects', {'name': '交通流预测论文', 'kind': 'research', 'brief': '提出时空图模型并在 PEMS04 上验证'})
        self.pid = r['project_id']
        return r['paper_id']

    def push(self, token, task, path, text):
        previous = self.q('SELECT rev FROM files WHERE path=?', (path,))
        return self.req('/api/repo/push', {'task_id': task, 'message': '初稿', 'files': [
            {'path': path, 'base_rev': previous['rev'] if previous else 0,
             'content_b64': base64.b64encode(text.encode()).decode()}]}, token=token)

    def test_project_kind_separates_research_from_development(self):
        paper = self.research()
        kinds = {p['id']: p['kind'] for p in self.req('/api/projects')['projects']}
        self.assertEqual((kinds['default'], kinds[self.pid]), ('dev', 'research'))
        self.assertEqual(self.req('/api/overview')['project_state']['kind'], 'research')
        secs = self.req(f'/api/papers/{paper}')['sections']
        self.assertEqual({s['mode'] for s in secs}, {'ai'})   # 默认 AI 起草 · 人核改
        # 论文属于科研项目, 开发项目看不到
        self.assertEqual(self.req('/api/papers', pid='default')['papers'], [])
        # 开发规划不进入科研项目, 论文规划不影响开发项目
        store.set_cfg('relay_url', 'http://relay.example')
        self.assertIn('AI 规划分工', self.req('/api/admin/plan', {}, status=409)['error'])
        self.req('/api/admin/replan', {}, status=409)
        with patch('planner.do_plan') as plan:
            self.req('/api/tasks/ready', token='b')
        plan.assert_not_called()
        # 项目调控可以改变性质; 开发项目改为科研时自动建立论文
        self.req('/api/projects/default', {'kind': 'research'}, pid='default')
        self.assertEqual(len(self.req('/api/papers', pid='default')['papers']), 1)

    def test_paper_gate_blocks_starts_and_contracts_without_blocking_other_papers(self):
        self.research()
        paper = self.req('/api/papers', {'title': '成员负责的论文'}, token='b')['paper_id']
        other = self.req('/api/papers', {'title': '同项目中的另一篇论文'})['paper_id']

        def work_id(pid, executor, title, token):
            link = self.req(f'/api/papers/{pid}/work', {'title': title, 'executor': executor, 'assignee': self.wang}, token=token)['link_id']
            return self.q('SELECT ref_id FROM paper_links WHERE id=?', (link,))['ref_id']

        a = work_id(paper, 'agent', '实现基线', 'b')
        h = work_id(paper, 'human', '现场核对', 'b')
        independent = work_id(other, 'agent', '独立模型', 'a')
        gates = '/api/human/gates'
        self.req(gates, {'paper_id': paper, 'scope': 'all', 'template': 'budget'}, token='b', status=400)
        self.req(gates, {'paper_id': paper, 'scope': 'some', 'template': 'budget', 'blocks': [independent]}, token='b', status=403)
        gate = self.req(gates, {'paper_id': paper, 'title': '预算确认', 'criteria': ['确认预算'], 'assignee': self.wang, 'reviewer': self.admin}, token='b')['task_id']
        new = work_id(paper, 'agent', '计算预测结果', 'b')
        self.req('/api/contracts', {'kind': 'human', 'task_id': gate, 'body': '请按照已经核对的预算表进行资源分配'})
        ready = {t['id'] for t in self.req('/api/tasks/ready', token='b')['tasks']}
        self.assertTrue({a, new}.isdisjoint(ready))
        self.assertIn(independent, ready)
        self.req(f'/api/tasks/{a}/start', {}, token='b', status=409)
        self.req(f'/api/tasks/{a}/progress', {'status': 'done'}, token='b', status=409)
        self.req(f'/api/human/tasks/{h}/start', {}, token='b', status=409)
        self.req(f'/api/human/tasks/{gate}/agent', {}, token='b', status=409)
        submission = self.req(f'/api/human/tasks/{gate}/submit', {'note': '成员确认了预算表和本阶段经费来源', 'checks': [{'done': True}]}, token='b')['submission_id']
        self.req(f'/api/human/submissions/{submission}/review', {'decision': 'approve', 'items': [{'pass': True}]})
        self.req(f'/api/tasks/{a}/start', {}, token='b')
        self.req(f'/api/human/tasks/{h}/start', {}, token='b')

    def test_research_package_retains_files_and_freezes_in_the_current_project(self):
        paper = self.research()
        path = f'/api/papers/{paper}/package'
        headers = {'Authorization': 'Bearer b', 'X-Project-ID': self.pid}

        def upload(name):
            r = self.c.post('/api/assets', headers=headers, data={'scope': 'project', 'file': (io.BytesIO(b'%PDF-1.5\ntest'), name)})
            self.assertEqual(r.status_code, 200, r.json)
            return r.json['assets'][0]['id']

        data = self.req(path, token='b')
        self.assertEqual(sum(not i['checkpoint'] for i in data['items']), 9)
        self.assertEqual(sum(i['checkpoint'] for i in data['items']), 2)
        self.req(path, token='b', status=404, pid='default')
        self.req(path, {'item': 'code', 'url': 'javascript:alert(1)'}, status=400)
        self.req(path, {'item': 'paper', 'asset_id': upload('wrong.txt')}, token='b', status=422)
        first, second = upload('first.pdf'), upload('second.pdf')
        self.assertEqual(self.req(path, {'item': 'paper', 'asset_id': first}, token='b')['version'], 1)
        self.assertEqual(self.req(path, {'item': 'paper', 'asset_id': second}, token='b')['version'], 2)
        self.assertEqual(self.req(path, {'item': 'paper', 'asset_id': second}, token='b')['version'], 2)
        self.req(f'/api/assets/{first}/delete', {}, token='b', status=409)
        self.req(f'/api/assets/{first}', {'scope': 'team'}, token='b', status=409)
        with self.c.get(f'/api/assets/{first}/file', headers=headers) as r:
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.data.startswith(b'%PDF'))
        self.req(path, {'item': 'code', 'url': 'https://example.com/team/repo'}, token='b')
        self.req(path + '/settings', {'freeze': True}, token='b', status=403)
        self.req(path + '/settings', {'topic_due': time.time() + 100, 'checkpoint_due': time.time() + 200})
        # 2.6.4: freeze is gated until all required materials and section reviews are complete
        self.req(path + '/settings', {'freeze': True}, status=409)
        for key, (fname, blob) in {
            'data': ('data.md', b'data'),
            'evidence': ('ev.json', b'{}'),
            'citations': ('cites.csv', b'k,v\n'),
            'agent_log': ('a.log', b'ok\n'),
            'reproduce': ('rep.md', b'ok\n'),
            'division': ('div.md', b'ok\n'),
            'slides': ('slides.pdf', b'%PDF-1.5\nslides'),
        }.items():
            r = self.c.post('/api/assets', headers=headers, data={'scope': 'project', 'file': (io.BytesIO(blob), fname)})
            self.assertEqual(r.status_code, 200, r.json)
            self.req(path, {'item': key, 'asset_id': r.json['assets'][0]['id']}, token='b')
        with store.project_scope(self.pid):
            store.run("UPDATE paper_sections SET status='done', rev=1, approved_rev=1 WHERE paper_id=?", (paper,))
        self.req(path + '/settings', {'freeze': True})
        self.req(path, {'item': 'code', 'url': 'https://example.com/team/new'}, token='b', status=409)
        self.req(path + '/settings', {'freeze_at': None}, status=409)
        data = self.req(path, token='b')
        self.assertFalse(data['writable'])
        self.assertEqual([v['version'] for v in data['items'][0]['versions']], [2, 1])

    def test_section_writing_is_an_agent_task_and_draft_lands_in_section(self):
        paper = self.research()
        secs = {s['title']: s for s in self.req(f'/api/papers/{paper}')['sections']}
        intro, method = secs['引言'], secs['研究方法']
        self.assertEqual(intro['owner'], self.li)
        r = self.req(f'/api/papers/{paper}/dispatch-writing', {})
        self.assertEqual(r['created'], len(secs))
        self.assertEqual(self.req(f'/api/papers/{paper}/dispatch-writing', {})['created'], 0)   # 不重复派发
        wt = self.q("SELECT * FROM tasks WHERE title LIKE '%起草「引言」%'")
        self.assertEqual(wt['assignee'], self.li)
        self.assertIn(f'teamctl paper show {intro["id"]}', wt['detail'])
        self.assertIn('不得编造', wt['detail'])
        # 与编码任务同一套调度: 负责人的执行器通过 /api/tasks/ready 领取
        ready = [t['id'] for t in self.req('/api/tasks/ready', token='c')['tasks']]
        self.assertIn(wt['id'], ready)
        # Agent 推送 draft.md: 章节尚无人工版本, 直接成为正文
        path = json.loads(wt['owns'])[0] + 'draft.md'
        res = self.push('c', wt['id'], path, '交通流预测是智能交通系统的基础问题【待补：本文的应用场景】。')
        self.assertEqual(res['accepted'][0]['paper'], 'content')
        d = self.req(f'/api/papers/sections/{intro["id"]}', token='c')
        self.assertIn('智能交通', d['section']['content'])
        self.assertEqual(d['revisions'][0]['origin'], 'agent')
        # 负责人改写后, Agent 再次推送只作为建议
        self.req(f'/api/papers/sections/{intro["id"]}/save', {'content': d['section']['content'] + '人工补充。', 'base_rev': d['section']['rev']}, token='c')
        res = self.push('c', wt['id'], path, '新的 Agent 稿件。')
        self.assertEqual(res['accepted'][0]['paper'], 'suggestion')
        d = self.req(f'/api/papers/sections/{intro["id"]}', token='c')
        self.assertIn('人工补充', d['section']['content'])
        self.assertEqual(d['suggestions'][0]['kind'], 'agent')
        # 写作任务依赖支撑本章的实验工作: 实验完成前不派给 Agent
        lid = self.req(f'/api/papers/{paper}/work', {'type': 'experiment', 'title': '运行主实验', 'executor': 'agent', 'sections': [secs['结果与讨论']['id']]})['link_id']
        rs = self.q("SELECT * FROM tasks WHERE title LIKE '%起草「结果与讨论」%'")
        exp = self.q("SELECT ref_id FROM paper_links WHERE id=?", (lid,))['ref_id']
        self.assertEqual(json.loads(rs['deps']), [exp])
        self.assertEqual(json.loads(rs['hard_deps']), [exp])
        self.assertEqual(self.req(f'/api/papers/{paper}/dispatch-writing', {})['created'], 0)

    def test_board_lists_what_people_must_do(self):
        paper = self.research()
        secs = {s['title']: s for s in self.req(f'/api/papers/{paper}')['sections']}
        self.req(f'/api/papers/{paper}/dispatch-writing', {})
        items = self.req('/api/papers/board')['items']
        intro = next(i for i in items if i['kind'] == 'section' and i['title'] == '引言')
        self.assertEqual((intro['action'], intro['waiting']), ('AI 起草中', True))
        wt = self.q("SELECT * FROM tasks WHERE title LIKE '%起草「引言」%'")
        self.push('c', wt['id'], json.loads(wt['owns'])[0] + 'draft.md', '交通流预测是智能交通系统的基础问题，本文研究多步预测。' * 2)
        intro = next(i for i in self.req('/api/papers/board')['items'] if i['kind'] == 'section' and i['title'] == '引言')
        self.assertEqual((intro['action'], intro['member']), ('核改 AI 初稿', self.li))
        # 拆出的人员任务也出现在看板上
        self.req(f'/api/papers/{paper}/work', {'type': 'human', 'title': '联系交管部门获取路口数据'})
        self.assertTrue(any(i['kind'] == 'human' and '交管' in i['title'] for i in self.req('/api/papers/board')['items']))

    def test_submit_triggers_ai_prereview_and_ai_revises_by_comments(self):
        store.set_cfg('relay_url', 'http://relay.example')
        paper = self.research()
        sec = next(s for s in self.req(f'/api/papers/{paper}')['sections'] if s['title'] == '引言')
        text = '交通流预测是智能交通系统的基础问题。现有方法难以刻画长时依赖，本文提出时空图模型并验证其有效性。'
        self.req(f'/api/papers/sections/{sec["id"]}/save', {'content': text, 'base_rev': 0}, token='c')
        self.req(f'/api/papers/sections/{sec["id"]}/comments', {'text': '补充一句研究意义', 'quote': '基础问题'}, token='a')
        revised = {'content': text + '准确的预测有助于缓解拥堵。', 'changes': ['补充研究意义'], 'addressed': ['补充研究意义']}
        with patch.object(llm, 'chat', return_value=json.dumps(revised, ensure_ascii=False)) as chat:
            self.req(f'/api/papers/sections/{sec["id"]}/ai', {'action': 'revise'}, token='c')
        self.assertIn('补充一句研究意义', chat.call_args[0][0][1]['content'])
        sug = self.req(f'/api/papers/sections/{sec["id"]}', token='c')['suggestions'][0]
        self.assertEqual((sug['kind'], sug['state']), ('revise', 'ready'))
        self.req(f'/api/papers/suggestions/{sug["id"]}/accept', {}, token='c')
        c = self.req(f'/api/papers/sections/{sec["id"]}', token='c')['comments'][0]
        self.req(f'/api/papers/comments/{c["id"]}/resolve', {}, token='c')
        review = {'items': [{'kind': 'evidence', 'quote': '有效性', 'comment': '给出指标'}], 'summary': '结构完整'}
        with patch.object(llm, 'chat', return_value=json.dumps(review, ensure_ascii=False)):
            self.req(f'/api/papers/sections/{sec["id"]}/submit', {'confirm_ai': True}, token='c')
        sugs = self.req(f'/api/papers/sections/{sec["id"]}', token='a')['suggestions']
        self.assertEqual((sugs[0]['kind'], sugs[0]['state']), ('review', 'ready'))
        self.assertEqual(sugs[0]['instruction'], '提交审核时的 AI 预审')


if __name__ == '__main__':
    unittest.main()
