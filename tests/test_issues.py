"""团队问题：提出、对话卡片、解决/确认/退回、转交、Agent 分流与本地认领、筛选与审计。真实 SQLite + Flask 测试客户端。"""
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT), str(ROOT / 'shared')]
import app, store, issues, llm, humans


class Issues(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for obj, key, val in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', str(Path(self.tmp.name) / 'hub.sqlite3')),
                              (store, '_ready', False), (store, '_tenant_ready', set())]:
            p = patch.object(obj, key, val); p.start(); self.addCleanup(p.stop)
        p = patch.object(issues.jobs, 'start', side_effect=lambda kind, fn, *a: fn(*a) and 0); p.start(); self.addCleanup(p.stop)
        self.c = app.app.test_client()
        now = time.time()
        self.lead = store.run("INSERT INTO members(name,role,token,created_at) VALUES('组长','admin','a',?)", (now,))
        self.zhang = store.run("INSERT INTO members(name,role,token,created_at) VALUES('张三','member','b',?)", (now,))
        self.li = store.run("INSERT INTO members(name,role,token,created_at) VALUES('李四','member','c',?)", (now,))
        self.tid = store.run("INSERT INTO tasks(title,assignee,status,progress,created_at) VALUES('登录接口',?,'doing',60,?)", (self.zhang, now))

    def api(self, path, body=None, token='a', status=200):
        h = {'Authorization': 'Bearer ' + token}
        r = self.c.post(path, json=body, headers=h) if body is not None else self.c.get(path, headers=h)
        self.assertEqual(r.status_code, status, r.get_json())
        return r.get_json()

    def ask(self, body, token='a', status=200):
        return self.api('/api/issues', body, token, status)

    def test_member_to_member_lifecycle_with_card_and_audit(self):
        r = self.ask({'to': self.zhang, 'body': '登录接口返回 500\n复现：空密码', 'scope_kind': 'task', 'task_id': self.tid})
        i = r['issue']
        self.assertEqual((i['title'], i['status'], i['scope_label'], i['assignee_label']), ('登录接口返回 500', 'open', 'Agent 任务 #1 登录接口', '张三'))
        # 对话里出现卡片, 带有当前状态
        msgs = self.api('/api/chat', token='b')['messages']
        self.assertEqual([m['kind'] for m in msgs], ['issue'])
        self.assertEqual(msgs[0]['issue']['id'], i['id'])
        self.assertTrue(msgs[0]['issue']['can']['resolve'])
        # 只有接收方能标记已解决, 且必须写说明
        self.api(f"/api/issues/{i['id']}/resolve", {'note': '好了'}, token='c', status=403)
        self.api(f"/api/issues/{i['id']}/resolve", {'note': ''}, token='b', status=400)
        self.api(f"/api/issues/{i['id']}/close", {}, token='a', status=400)
        self.api(f"/api/issues/{i['id']}/resolve", {'note': '空密码校验已加，见 api/login.py'}, token='b')
        self.assertEqual(self.api('/api/issues/summary')['counts']['confirm'], 1)
        # 退回必须写原因, 只有提问方能退回
        self.api(f"/api/issues/{i['id']}/reopen", {'note': '还是 500'}, token='b', status=403)
        r = self.api(f"/api/issues/{i['id']}/reopen", {'note': '还是 500'})
        self.assertEqual((r['issue']['status'], r['issue']['rounds']), ('reopened', 1))
        self.api(f"/api/issues/{i['id']}/resolve", {'note': '数据库连接也修了'}, token='b')
        self.api(f"/api/issues/{i['id']}/close", {})
        d = self.api(f"/api/issues/{i['id']}")
        self.assertEqual([e['kind'] for e in d['log']], ['create', 'resolve', 'reopen', 'resolve', 'close'])
        self.assertEqual({e['kind'] for e in d['audit']}, {'issue.create', 'issue.resolve', 'issue.reopen', 'issue.close'})
        self.assertTrue(humans.verify_chain()['ok'])
        kinds = [m['kind'] for m in self.api('/api/chat')['messages']]
        self.assertEqual(kinds, ['issue', 'issue_ev', 'issue_ev', 'issue_ev', 'issue_ev'])

    def test_validation_and_filters(self):
        self.ask({'to': self.lead, 'body': 'x'}, status=400)            # 不能问自己
        self.ask({'to': 999, 'body': 'x'}, status=400)
        self.ask({'to': self.zhang, 'body': ''}, status=400)
        self.ask({'to': self.zhang, 'body': 'x', 'scope_kind': 'task', 'task_id': 99}, status=400)
        self.ask({'to': self.zhang, 'body': 'x', 'assets': [42]}, status=400)
        a = self.ask({'to': self.zhang, 'body': '问题一'})['issue']['id']
        self.assertTrue(self.ask({'to': self.zhang, 'body': '问题一'})['duplicate'])
        self.ask({'to': self.lead, 'body': '问题二'}, token='c')
        self.assertEqual([i['id'] for i in self.api('/api/issues?box=out')['issues']], [a])
        self.assertEqual(len(self.api('/api/issues?box=in')['issues']), 1)
        self.assertEqual(len(self.api('/api/issues?box=open')['issues']), 2)
        self.assertEqual(self.api('/api/issues?box=in', token='b')['counts']['inbox_human'], 1)
        self.api(f'/api/issues/{a}/withdraw', {'note': '提错了'})
        self.assertEqual(len(self.api('/api/issues?box=open')['issues']), 1)

    def test_forward_and_comment(self):
        i = self.ask({'to': self.zhang, 'body': '部署密钥在哪'})['issue']['id']
        self.api(f'/api/issues/{i}/forward', {'to': self.lead}, token='b', status=400)   # 不能转回提问方
        r = self.api(f'/api/issues/{i}/forward', {'to': self.li, 'note': '李四负责部署'}, token='b')
        self.assertEqual(r['issue']['assignee'], self.li)
        self.api(f'/api/issues/{i}/comment', {'note': '在吗'}, token='b', status=403)       # 已经不是接收方
        self.api(f'/api/issues/{i}/comment', {'note': '比较急'})
        self.api(f'/api/issues/{i}/resolve', {'note': '在团队设置里'}, token='c')

    def test_agent_triage_resolves_from_records(self):
        store.set_cfg('relay_url', 'http://relay')
        with patch.object(llm, 'chat', return_value='{"decision":"resolve","reply":"我的 #1 登录接口进度 60%，今晚完成。"}') as model:
            r = self.ask({'to': self.zhang, 'to_agent': True, 'body': '登录接口什么时候好？'})
        self.assertIn('登录接口', model.call_args[0][0][1]['content'])
        i = self.api(f"/api/issues/{r['issue']['id']}")['issue']
        self.assertEqual((i['status'], i['resolver_label']), ('resolved', '张三 的 Agent'))
        ev = [m for m in self.api('/api/chat')['messages'] if m['kind'] == 'issue_ev'][0]
        self.assertEqual((ev['as_agent'], ev['member_id']), (1, self.zhang))
        # 退回两次后转给成员本人
        with patch.object(llm, 'chat', return_value='{"decision":"resolve","reply":"再看一下记录：今晚完成。"}'):
            self.api(f"/api/issues/{i['id']}/reopen", {'note': '具体几点？'})
        self.api(f"/api/issues/{i['id']}/reopen", {'note': '还是没说清'})
        i = self.api(f"/api/issues/{i['id']}")['issue']
        self.assertEqual((i['status'], i['assignee'], i['assignee_agent']), ('reopened', self.zhang, 0))

    def test_agent_offline_without_model_goes_to_owner(self):
        r = self.ask({'to': self.zhang, 'to_agent': True, 'body': '帮我改一下按钮颜色'})
        i = self.api(f"/api/issues/{r['issue']['id']}")
        self.assertEqual((i['issue']['assignee_agent'], i['log'][-1]['kind']), (0, 'forward'))

    def test_local_agent_claims_then_resolves_and_agent_can_ask(self):
        store.run("INSERT INTO agent_runtime(member_id,node,seen,accepting,state) VALUES(?,?,?,1,'idle')", (self.zhang, 'n1', time.time()))
        r = self.ask({'to': self.zhang, 'to_agent': True, 'body': '把按钮改成蓝色'})
        iid = r['issue']['id']
        self.assertEqual(self.api(f'/api/issues/{iid}')['issue']['agent_state'], 'local')
        box = self.api('/api/issues?box=agent', token='b')['issues']
        self.assertEqual([x['id'] for x in box], [iid])
        self.assertTrue(self.api(f'/api/issues/{iid}/claim', {'node': 'n1', 'agent': True}, token='b')['claimed'])
        self.assertFalse(self.api(f'/api/issues/{iid}/claim', {'node': 'n2', 'agent': True}, token='b')['claimed'])
        self.api(f'/api/issues/{iid}/claim', {'node': 'n1'}, token='c', status=200)  # 别人认领不到
        self.api(f'/api/issues/{iid}/resolve', {'note': '已改为 #2f4bff 并推送', 'agent': True}, token='b')
        # Agent 主动向其他成员的 Agent 提问题
        store.run("INSERT INTO agent_runtime(member_id,node,seen,accepting,state) VALUES(?,?,?,1,'idle')", (self.li, 'n3', time.time()))
        r = self.ask({'to': self.li, 'to_agent': True, 'body': '接口文档在哪', 'agent': True}, token='b')
        self.assertEqual(r['issue']['asker_label'], '张三 的 Agent')
        # Agent 处理不了, 转给本人
        self.api(f"/api/issues/{r['issue']['id']}/handoff", {'note': '需要李四确认'}, token='c')
        self.assertEqual(self.api(f"/api/issues/{r['issue']['id']}")['issue']['assignee_label'], '李四')

    def agent_for(self, token):
        """本地 Agent, 对 hub 的请求直接走 Flask 测试客户端。"""
        sys.path.insert(0, str(ROOT / 'client'))
        import teamagent as A
        agent = A.Agent({}, lambda _: None)
        agent.node_id = 'n1'

        def call(cfg, path, body=None):
            h = {'Authorization': 'Bearer ' + token}
            r = self.c.post(path, json=body, headers=h) if body is not None else self.c.get(path, headers=h)
            return r.get_json()
        return A, agent, patch.object(agent, 'call', side_effect=call)

    def test_local_agent_answers_idle_issue_and_hands_off(self):
        store.run("INSERT INTO agent_runtime(member_id,node,seen,accepting,state) VALUES(?,?,?,1,'idle')", (self.zhang, 'n1', time.time()))
        first = self.ask({'to': self.zhang, 'to_agent': True, 'body': '登录接口负责目录是哪个？'})['issue']['id']
        second = self.ask({'to': self.zhang, 'to_agent': True, 'body': '能不能给我开个服务器账号'})['issue']['id']
        A, agent, routed = self.agent_for('b')
        def model(acfg, messages, **kw):
            if '负责目录' in messages[1]['content']:
                return '{"issue":{"resolve":"负责目录是 api/，见任务 #1。"}}', 'stop'
            return '{"issue":{"handoff":"需要张三本人开通账号"}}', 'stop'
        with routed, patch.object(A, 'llm_chat', side_effect=model):
            agent.handle_issues({'hub': 'http://test', 'token': 'b'})
        a, b = self.api(f'/api/issues/{first}')['issue'], self.api(f'/api/issues/{second}')['issue']
        self.assertEqual((a['status'], a['resolver_label'], a['resolution']), ('resolved', '张三 的 Agent', '负责目录是 api/，见任务 #1。'))
        self.assertEqual((b['status'], b['assignee_label']), ('open', '张三'))

    def test_agent_action_asks_and_receives_answer_in_task(self):
        A, agent, routed = self.agent_for('b')
        cfg = {'hub': 'http://test', 'token': 'b'}
        with routed:
            out = agent.issue_action(cfg, {'to': self.li, 'text': '登录页的文案定稿了吗？'}, self.tid)
            iid = self.api('/api/issues?box=out', token='b')['issues'][0]['id']
            self.assertIn(f'#{iid}', out)
            self.api(f'/api/issues/{iid}/resolve', {'note': '定稿了，见资料库'}, token='c')
            note = agent.task_issues(cfg, self.tid)
            self.assertIn('定稿了，见资料库', note)
            self.assertEqual(agent.task_issues(cfg, self.tid), '')        # 同一状态只送一次
            agent.issue_action(cfg, {'id': iid, 'close': True})
        i = self.api(f'/api/issues/{iid}')['issue']
        self.assertEqual((i['status'], i['asker_label'], i['scope_label']), ('closed', '张三 的 Agent', 'Agent 任务 #1 登录接口'))

    def test_projects_are_separate(self):
        self.ask({'to': self.zhang, 'body': '默认项目的问题'})
        pid = self.api('/api/projects', {'name': '第二项目'})['project_id']
        h = {'Authorization': 'Bearer a', 'X-Project-ID': pid}
        self.assertEqual(self.c.get('/api/issues?box=all', headers=h).get_json()['issues'], [])
        self.c.post('/api/issues', json={'to': self.zhang, 'body': '第二项目的问题'}, headers=h)
        self.assertEqual([i['title'] for i in self.c.get('/api/issues?box=all', headers=h).get_json()['issues']], ['第二项目的问题'])
        self.assertEqual([i['title'] for i in self.api('/api/issues?box=all')['issues']], ['默认项目的问题'])


if __name__ == '__main__':
    unittest.main()
