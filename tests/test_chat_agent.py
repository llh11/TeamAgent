"""团队对话里直接问成员的 Agent：识别、作答依据、兜底摘要与消息结构。真实 SQLite + Flask 测试客户端。"""
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT), str(ROOT / 'shared')]
import app, store, chat, llm


class ChatAgent(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for obj, key, val in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', str(Path(self.tmp.name) / 'hub.sqlite3')),
                              (store, '_ready', False), (store, '_tenant_ready', set())]:
            p = patch.object(obj, key, val); p.start(); self.addCleanup(p.stop)
        p = patch.object(chat.jobs, 'start', side_effect=lambda kind, fn, *a: fn(*a) and 0); p.start(); self.addCleanup(p.stop)
        self.c = app.app.test_client()
        self.lead = store.run("INSERT INTO members(name,role,token,created_at) VALUES('组长','admin','a',?)", (time.time(),))
        self.zhang = store.run("INSERT INTO members(name,role,token,skills,activity,created_at) VALUES('张三','member','b','后端','正在写登录接口',?)", (time.time(),))
        self.tid = store.run("INSERT INTO tasks(title,assignee,status,progress,created_at,owns,last_note) VALUES('登录接口',?,'doing',60,?,'[\"api/\"]','token 校验待联调')",
                             (self.zhang, time.time()))
        store.run("INSERT INTO messages(ts,member_id,kind,text,task_id) VALUES(?,?,'log','已完成 JWT 签发，正在接数据库',?)", (time.time() - 120, self.zhang, self.tid))

    def post(self, body, token='a', status=200):
        r = self.c.post('/api/chat', json=body, headers={'Authorization': 'Bearer ' + token})
        self.assertEqual(r.status_code, status, r.get_json())
        return r.get_json()

    def test_prefix_recognition(self):
        for text, q in (('@张三的Agent 你在做什么', '你在做什么'), ('@张三 agent：进度如何', '进度如何'), ('＠张三的智能体,今天安排?', '今天安排?')):
            m, rest = chat.agent_target(text)
            self.assertEqual((m and m['id'], rest), (self.zhang, q), text)
        for text in ('@张三 你好', '@云端AI 进度', '张三的Agent 在吗', '@张三agentx 测试'):
            self.assertIsNone(chat.agent_target(text)[0], text)

    def test_agent_answer_is_grounded_in_member_records(self):
        store.set_cfg('relay_url', 'http://relay')
        with patch.object(llm, 'chat', return_value='我正在做 **#1 登录接口**，进度 60%。') as model:
            self.post({'text': '@张三的Agent 现在进度如何？'})
        prompt = model.call_args[0][0]
        self.assertIn('张三', prompt[0]['content'])
        for fact in ('登录接口', 'token 校验待联调', '已完成 JWT 签发', '正在写登录接口', '现在进度如何'):
            self.assertIn(fact, prompt[1]['content'])
        msgs = self.c.get('/api/chat', headers={'Authorization': 'Bearer a'}).get_json()['messages']
        self.assertEqual([(m['kind'], m['member_id']) for m in msgs], [('ask_agent', self.lead), ('agent', self.zhang)])
        self.assertEqual((msgs[0]['target'], msgs[0]['target_name'], msgs[0]['text']), (self.zhang, '张三', '现在进度如何？'))

    def test_explicit_target_and_fallback_summary_without_model(self):
        self.post({'text': '今天的安排是什么', 'ask_agent': self.zhang}, token='b')
        reply = store.row("SELECT text FROM messages WHERE kind='agent'")['text']
        self.assertIn('| 1 | 登录接口 | 进行中 | 60% |', reply)
        self.assertIn('已完成 JWT 签发', reply)
        self.post({'text': 'x', 'ask_agent': 999}, status=400)
        self.post({'text': '@张三的Agent'}, status=400)

    def test_regular_chat_and_cloud_ai_unchanged(self):
        self.post({'text': '大家好'})
        with patch.object(llm, 'chat', return_value='好的') as model:
            store.set_cfg('relay_url', 'http://relay')
            self.post({'text': '@云端AI 现在谁在做登录？'})
        self.assertTrue(model.called)
        self.assertEqual([r['kind'] for r in store.rows('SELECT kind FROM messages WHERE kind!=\'log\' ORDER BY id')], ['chat', 'ask', 'ai'])


if __name__ == '__main__':
    unittest.main()
