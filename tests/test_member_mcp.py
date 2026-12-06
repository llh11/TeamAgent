"""Exercise actual MCP messages, Flask authorization and SQLite team scopes."""
import base64
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT / 'shared')]
import accounts
import app
import store


class MemberMcp(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.multiple(store, STORAGE=folder, DB_PATH=str(Path(folder) / 'hub.sqlite3'),
                                         _ready=False, _tenant_ready=set()))
        self.enterContext(patch.dict(app.app.config, TESTING=True))
        self.owner = app.app.test_client()
        self.worker = app.app.test_client()
        self.mcp = app.app.test_client(use_cookies=False)
        self.create_account(self.owner, 'owner')
        self.create_account(self.worker, 'worker')
        team = self.api(self.owner, '/api/accounts/teams', {'name': '开发协作'})
        self.team, self.owner_session = team['team_id'], team['token']
        invite = self.api(self.owner, '/api/team/invitations', {'label': 'member'}, self.owner_session)
        self.worker_session = self.api(self.worker, '/api/accounts/join', {'code': invite['code']})['token']
        self.owner_token = self.generate(self.owner, self.owner_session)
        self.worker_token = self.generate(self.worker, self.worker_session)

    def api(self, client, path, body=None, token=None, code=200, project='default'):
        headers = {'X-Project-ID': project}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        response = client.open(path, method='GET' if body is None else 'POST', json=body, headers=headers)
        self.assertEqual(response.status_code, code, response.json)
        return response.json

    def create_account(self, client, name):
        self.api(client, '/api/accounts/register', {'agree': True, 'username': name, 'name': name, 'password': 'verify-long-password'})

    def generate(self, client, session, project='default'):
        return self.api(client, '/api/me/mcp-token', {'action': 'generate'}, session, project=project)['token']

    def rpc(self, token, method, params=None, http=200, headers=None, notify=False, path='/mcp'):
        hdr = {'Accept': 'application/json, text/event-stream', **(headers or {})}
        if token:
            hdr['Authorization'] = 'Bearer ' + token
        body = {'jsonrpc': '2.0', 'method': method, 'params': params or {}}
        if not notify:
            body['id'] = 13
        response = self.mcp.post(path, json=body, headers=hdr)
        self.assertEqual(response.status_code, http, response.json)
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        if notify:
            self.assertEqual(response.data, b'')
        return response

    def tool(self, token, name, code=200, **args):
        response = self.rpc(token, 'tools/call', {'name': name, 'arguments': args}).json
        self.assertEqual(response['id'], 13)
        output = response['result']
        self.assertEqual(output['structuredContent']['status'], code, output)
        self.assertEqual(output['isError'], code >= 400)
        return output['structuredContent']['data']

    def test_protocol_and_token_lifecycle(self):
        self.rpc(None, 'tools/list', http=401)
        self.rpc(self.worker_session, 'tools/list', http=401)
        self.rpc(None, 'tools/list', http=401, headers={'X-Team-Token': self.worker_token},
                 path='/mcp?token=' + self.worker_token)
        self.rpc(self.worker_token, 'tools/list', http=403, headers={'Origin': 'https://some.other.site'})
        r = self.rpc(self.worker_token, 'initialize', {'protocolVersion': '2025-06-18'}).json['result']
        self.assertEqual(r['protocolVersion'], '2025-06-18')
        self.rpc(self.worker_token, 'notifications/initialized', http=202, notify=True)
        listing = self.rpc(self.worker_token, 'tools/list', headers={'MCP-Protocol-Version': r['protocolVersion']})
        names = {t['name'] for t in listing.json['result']['tools']}
        self.assertTrue({'whoami', 'submit_code', 'submit_deliverable', 'submit_section'} <= names)
        self.assertEqual(self.tool(self.worker_token, 'whoami')['member']['name'], 'worker')
        unknown = self.rpc(self.worker_token, 'tools/call', {'name': 'absent'})
        self.assertEqual(unknown.json['error']['code'], -32602)
        self.tool(self.worker_token, 'start_task', code=400, task_id='4')
        denied = self.mcp.get('/mcp', headers={'Authorization': 'Bearer ' + self.worker_token})
        self.assertEqual(denied.status_code, 405)
        self.api(self.mcp, '/api/team', token=self.worker_token, code=401)
        status = self.api(self.worker, '/api/me/mcp-token', token=self.worker_session)
        self.assertEqual(status['scope'], 'account')
        self.assertNotIn('token', status)
        with accounts.registry() as db:
            digests = [r['digest'] for r in db.execute('SELECT digest FROM account_mcp_tokens')]
            self.assertIn(accounts.digest(self.worker_token), digests)
            self.assertNotIn(self.worker_token, digests)
        new = self.generate(self.worker, self.worker_session)
        self.rpc(self.worker_token, 'tools/list', http=401)
        self.assertEqual(self.tool(new, 'whoami')['account']['username'], 'worker')
        self.api(self.worker, '/api/me/mcp-token', {'action': 'revoke'}, self.worker_session)
        self.rpc(new, 'tools/list', http=401)

    def test_account_scope_and_live_permissions(self):
        other = self.api(self.worker, '/api/accounts/teams', {'name': '个人团队'})
        self.assertEqual({team['id'] for team in self.tool(self.worker_token, 'list_teams')['teams']},
                         {self.team, other['team_id']})
        self.assertEqual(self.tool(self.worker_token, 'whoami', team_id=other['team_id'])['member']['role'], 'admin')
        self.tool(self.owner_token, 'whoami', team_id=other['team_id'], code=403)
        self.tool(self.worker_token, 'call_team_api', method='POST', path='/api/team',
                  body={'name': '越权修改'}, code=403)
        self.tool(self.worker_token, 'call_team_api', method='POST', path='/api/team',
                  body={'name': '合法修改'}, team_id=other['team_id'])
        self.tool(self.owner_token, 'call_team_api', method='POST', path='/api/accounts/delete', code=403)
        self.tool(self.owner_token, 'call_team_api', method='GET', path='/api/me/installer', code=403)
        self.tool(self.owner_token, 'call_team_api', method='POST', path='/api/me/mcp-token', code=403)
        self.tool(self.owner_token, 'call_team_api', method='GET', path='/api/../health', code=400)
        member = self.tool(self.worker_token, 'whoami')['member']
        no_cookie = app.app.test_client(use_cookies=False)
        team_token = self.generate(no_cookie, self.worker_session)
        self.tool(team_token, 'whoami', team_id=other['team_id'], code=403)
        self.assertIsNone(self.tool(team_token, 'whoami')['account'])
        self.api(self.owner, f"/api/team/members/{member['id']}", {'name': member['name'], 'role': 'removed'},
                 self.owner_session)
        self.rpc(team_token, 'tools/list', http=401)
        self.tool(self.worker_token, 'whoami', code=403)
        self.assertEqual(len(self.tool(self.worker_token, 'list_teams')['teams']), 1)
        self.tool(self.worker_token, 'whoami', team_id=other['team_id'])

    def test_code_submission_uses_project_and_task_permissions(self):
        project = self.api(self.owner, '/api/projects', {'name': '独立开发区'}, self.owner_session)['project_id']
        member = self.tool(self.worker_token, 'whoami')['member']['id']
        with store.team_scope(self.team), store.project_scope(project):
            tid = store.run('INSERT INTO tasks(title,assignee,status,owns,created_at) VALUES(?,?,?,?,?)',
                            ('提交样例', member, 'todo', json.dumps(['src/']), time.time()))
        self.assertEqual(self.tool(self.worker_token, 'next_task', project_id=project)['task']['id'], tid)
        self.assertIsNone(self.tool(self.worker_token, 'next_task')['task'])
        self.tool(self.owner_token, 'start_task', task_id=tid, project_id=project, code=403)
        self.tool(self.worker_token, 'start_task', task_id=tid, project_id=project)
        self.tool(self.worker_token, 'log_task', task_id=tid, project_id=project, text='本地检查完成')
        data = base64.b64encode(b'print("ok")\n').decode()
        pushed = self.tool(self.worker_token, 'submit_code', task_id=tid, project_id=project, message='提交成果',
                           files=[{'path': 'src/main.py', 'base_rev': 0, 'content_b64': data},
                                  {'path': 'other/illegal.py', 'base_rev': 0, 'content_b64': data}])
        self.assertEqual([f['path'] for f in pushed['accepted']], ['src/main.py'])
        self.assertEqual([f['path'] for f in pushed['rejected']], ['other/illegal.py'])
        self.tool(self.worker_token, 'report_task', task_id=tid, project_id=project, status='done')
        task = self.tool(self.worker_token, 'get_task', task_id=tid, project_id=project)
        self.assertEqual(task['task']['status'], 'done')
        tree = self.tool(self.worker_token, 'list_repo_files', project_id=project)
        self.assertEqual(tree['files'][0]['path'], 'src/main.py')
        read = self.tool(self.worker_token, 'read_repo_file', path='src/main.py', project_id=project)
        self.assertEqual(read['file']['content_b64'], data)

    def test_submission_review_rejects_self_approval(self):
        member = self.tool(self.worker_token, 'whoami')['member']['id']
        created = self.tool(self.owner_token, 'call_team_api', method='POST', path='/api/human/tasks',
                            body={'title': '验收文档', 'assignee': member, 'criteria': ['文件完整'], 'need_files': 1})
        tid = created['task_id']
        self.tool(self.worker_token, 'start_human_task', task_id=tid)
        self.tool(self.worker_token, 'submit_deliverable', task_id=tid, note='待提交', checks=[], code=422)
        uploaded = self.tool(self.worker_token, 'upload_asset', filename='evidence.txt',
                             content_b64=base64.b64encode(b'tested and complete').decode())
        aid = uploaded['assets'][0]['id']
        sent = self.tool(self.worker_token, 'submit_deliverable', task_id=tid, note='验收文档已完成，结果记录在附件中',
                         checks=[{'done': True, 'evidence': '附件'}], assets=[aid])
        sid = sent['submission_id']
        self.tool(self.worker_token, 'review_deliverable', submission_id=sid, decision='approve', code=403)
        self.tool(self.owner_token, 'review_deliverable', submission_id=sid, decision='approve',
                  items=[{'pass': True}])
        detail = self.tool(self.worker_token, 'get_human_task', task_id=tid)
        self.assertEqual(detail['task']['status'], 'approved')

    def test_paper_save_submit_and_review(self):
        member = self.tool(self.worker_token, 'whoami')['member']['id']
        project = self.api(self.owner, '/api/projects', {'name': '研究验收', 'kind': 'research'},
                           self.owner_session)['project_id']
        args = {'project_id': project}
        paper_id = self.tool(self.owner_token, 'list_papers', **args)['papers'][0]['id']
        created = self.tool(self.owner_token, 'call_team_api', method='POST',
                            path=f'/api/papers/{paper_id}/sections',
                            body={'title': '验收章节', 'owner': member, 'mode': 'human'}, **args)
        sid = created['section_id']
        self.tool(self.worker_token, 'submit_section', section_id=sid, code=422, **args)
        self.tool(self.worker_token, 'save_section', section_id=sid, base_rev=0,
                  content='本文记录此次协作提交的流程与结果。系统分别验证会话身份、项目范围和各项操作的审核规则。', **args)
        self.tool(self.worker_token, 'submit_section', section_id=sid, **args)
        self.tool(self.worker_token, 'review_section', section_id=sid, decision='approve', code=403, **args)
        self.tool(self.owner_token, 'review_section', section_id=sid, decision='approve', **args)
        self.assertEqual(self.tool(self.worker_token, 'get_section', section_id=sid, **args)['section']['status'], 'done')
