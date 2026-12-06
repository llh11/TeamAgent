"""第 27 步：外部 AI 编程工具一条命令接入。

各工具的配置都能解析且带有必需字段；模拟客户端完成 领取 → 提交（含 AI 使用自述）；
没有 Relay 记录又不说明 AI 使用时拒绝并说明怎么填；撤销令牌后立即失效；报告里自述标注“自述”；
完整令牌不出现在日志里。
"""
import io
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
import time
import tomllib
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]
import admin  # noqa: E402
import app  # noqa: E402
import store  # noqa: E402

PLACEHOLDER = '<YOUR_TEAMAGENT_MCP_TOKEN>'


class ExternalToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for target, name, value in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                                    (store, '_ready', False), (store, '_tenant_ready', set()),
                                    (admin, 'relay_call', lambda *a, **k: {})]:
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.hub = app.app.test_client()
        owner = self.account('owner27', '所有者')
        r = owner.post('/api/accounts/teams', json={'name': '接入团队', 'kind': 'dev'}).get_json()
        self.team, self.hdr = r['team_id'], {'Authorization': 'Bearer ' + r['token']}
        code = self.hub.post('/api/team/invitations', headers=self.hdr, json={'label': '成员'}).get_json()['code']
        joined = self.account('m27', '外部工具成员').post('/api/accounts/join', json={'code': code}).get_json()
        self.m_hdr = {'Authorization': 'Bearer ' + joined['token']}
        self.mid = self.hub.get('/api/overview', headers=self.m_hdr).get_json()['me']['id']

    def account(self, username, name):
        c = app.app.test_client()
        r = c.post('/api/accounts/register', json={'username': username, 'name': name, 'password': 'test-password-long', 'agree': True})
        self.assertEqual(r.status_code, 200, r.get_json())
        return c

    def task(self, title):
        with store.team_scope(self.team), store.project_scope('default'):
            return store.run("INSERT INTO tasks(title,detail,assignee,status,priority,est_min,deps,owns,accept,created_at,confirm_state) "
                             "VALUES(?,?,?,'todo',3,20,'[]','[]','交付可回链文档',?,'auto')", (title, '外部工具联调', self.mid, time.time()))

    def mcp(self, token, method, params=None, code=200):
        r = self.hub.post('/mcp', json={'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params or {}},
                          headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/json',
                                   'MCP-Protocol-Version': '2025-11-25', 'X-Project-ID': 'default'})
        self.assertEqual(r.status_code, code, r.get_data(as_text=True))
        return r.get_json()

    def tool(self, token, name, status=200, **args):
        out = self.mcp(token, 'tools/call', {'name': name, 'arguments': {'project_id': 'default', **args}})['result']
        self.assertEqual(out['structuredContent']['status'], status, out)
        return out['structuredContent']['data']

    def test_every_client_config_parses_with_required_fields(self):
        cfg = self.hub.get('/api/me/mcp-config', headers=self.m_hdr).get_json()
        clients = cfg['clients']
        for key in ('claude_code', 'cursor', 'codex', 'windsurf', 'antigravity', 'trae', 'lingma', 'codebuddy'):
            self.assertIn(key, clients)
        for key, c in clients.items():
            self.assertTrue(c.get('docs', '').startswith('https://'), f'{key} 缺少官方文档链接')
            if 'toml' in c:
                parsed = tomllib.loads(c['toml'])['mcp_servers']['teamagent']
                self.assertEqual(parsed['url'], cfg['endpoint'])
                self.assertEqual(parsed['bearer_token_env_var'], 'TEAMAGENT_MCP_TOKEN')
                continue
            entry = json.loads(json.dumps(c['json']).replace(PLACEHOLDER, 'mcp_x'))['mcpServers']['teamagent']
            if 'command' in entry:   # stdio 桥接：地址在参数里，令牌在环境变量里
                self.assertIn(cfg['endpoint'], entry['args'])
                self.assertTrue(any(v.startswith('Bearer ') for v in entry['env'].values()))
            else:
                self.assertEqual(entry.get('url') or entry.get('serverUrl'), cfg['endpoint'])
                self.assertEqual(entry['headers']['Authorization'], 'Bearer mcp_x')
            if c.get('command'):
                self.assertIn(PLACEHOLDER, c['command'])
                self.assertIn(cfg['endpoint'], c['command'])
        add_json = clients['codebuddy']['command'].split("'")[1]
        self.assertEqual(json.loads(add_json)['type'], 'http')

    def test_claim_submit_with_self_report_revoke_and_report(self):
        logs = io.StringIO()
        handler = logging.StreamHandler(logs)
        logging.getLogger().addHandler(handler)
        self.addCleanup(logging.getLogger().removeHandler, handler)
        token = self.hub.post('/api/me/mcp-token/refresh', headers=self.m_hdr, json={'scopes': 'submit', 'ttl_sec': 600}).get_json()['token']
        init = self.mcp(token, 'initialize', {'protocolVersion': '2025-11-25'})['result']
        self.assertEqual(init['protocolVersion'], '2025-11-25')
        tid = self.task('外部工具交付')
        self.assertIn(tid, [t['id'] for t in self.tool(token, 'list_claimable_tasks')['tasks']])
        self.tool(token, 'claim_or_status_task', task_id=tid, action='claim', client_name='trae')

        # 没有 Relay 记录又没说明 AI 使用：拒绝，并说明怎么填
        args = {'task_id': tid, 'summary': '完成接口与测试', 'backlink_url': 'https://git.example/team/repo/pull/27', 'client_name': 'trae'}
        refused = self.tool(token, 'submit_backlink_artifact', 400, **args)
        self.assertEqual(refused['reason_code'], 'ai_usage_required')
        self.assertIn('no_ai', refused['error'])
        bad = self.tool(token, 'submit_backlink_artifact', 400, ai_usage={'tool': 'Trae'}, **args)
        self.assertIn('model', bad['error'])

        done = self.tool(token, 'submit_backlink_artifact', ai_usage={'tool': 'Trae', 'model': 'doubao-pro', 'stage': '编码与单元测试'}, **args)
        self.assertEqual(done['status'], 'review')
        self.assertTrue(done['human_review_preserved'])

        # 自述进报告，标注“自述”；不计入模型调用
        md = self.hub.get('/api/reports/team?format=md', headers=self.hdr).get_data(as_text=True)
        self.assertIn('AI 使用自述（自述）', md)
        self.assertIn('doubao-pro', md)
        self.assertIn('编码与单元测试', md)
        usage = self.hub.get('/api/reports/team?format=md&kind=ai_usage', headers=self.hdr).get_data(as_text=True)
        self.assertIn('外部 AI 编程工具（自述）：Trae（doubao-pro）', usage)
        rep = self.hub.get('/api/reports/team?format=json', headers=self.hdr).get_json()
        me = next(m for m in rep['report']['members'] if m['member_id'] == self.mid) if 'report' in rep else \
            next(m for m in rep['members'] if m['member_id'] == self.mid)
        self.assertEqual(me['ai']['calls'], 0)
        self.assertEqual(me['self_reports'][0]['tool'], 'Trae')

        # 没用 AI 也可以如实说明
        tid2 = self.task('纯手工任务')
        self.tool(token, 'claim_or_status_task', task_id=tid2, action='claim', client_name='trae')
        self.tool(token, 'submit_backlink_artifact', ai_usage={'no_ai': True}, **dict(args, task_id=tid2))

        # Relay 已记录本任务的模型调用时可以不填
        tid3 = self.task('Relay 记录任务')
        with store.team_scope(self.team), store.project_scope('default'):
            store.run("INSERT INTO usage(ts,member_id,model,in_tok,out_tok,cost,path) VALUES(?,?,?,?,?,?,?)",
                      (time.time(), self.mid, 'deepseek-chat', 10, 10, 0.1, f'/projects/default/tasks/{tid3}/model'))
        self.tool(token, 'claim_or_status_task', task_id=tid3, action='claim', client_name='trae')
        self.tool(token, 'submit_backlink_artifact', **dict(args, task_id=tid3))

        # 撤销后立即失效
        self.hub.post('/api/me/mcp-token', headers=self.m_hdr, json={'action': 'revoke'})
        self.mcp(token, 'tools/list', code=401)
        self.assertNotIn(token, logs.getvalue(), '完整令牌不得出现在日志里')


if __name__ == '__main__':
    unittest.main()
