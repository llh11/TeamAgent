"""第 26 步：以 Git 为主。

本地裸仓库代替远端仓库，本地假服务器模拟 GitHub / GitLab / Gitee 的 PR / MR 接口：
任务分支推送、验收通过后创建 PR/MR、Webhook 与轮询回链、合并后标记、重复投递只处理一次、
令牌不出现在接口和日志里、未开启的项目行为不变、贡献报告里有外部 PR 链接、历史迁移可重复执行。
"""
import hashlib
import hmac
import http.server
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]
import admin  # noqa: E402
import app  # noqa: E402
import git_external  # noqa: E402
import netguard  # noqa: E402
import store  # noqa: E402

TOKEN = 'ghp_FAKE' + 'Q' * 28


class FakeForge(http.server.BaseHTTPRequestHandler):
    """三种平台的最小 PR / MR 接口。记录请求，检查认证，绝不回显令牌。"""
    prs, seen, merged = {}, [], set()

    def log_message(self, *a):
        pass

    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _auth(self, body):
        prov = self.path.split('/')[1]
        got = {'github': self.headers.get('Authorization') == f'Bearer {TOKEN}', 'gitlab': self.headers.get('PRIVATE-TOKEN') == TOKEN,
               'gitee': (body or {}).get('access_token') == TOKEN or f'access_token={TOKEN}' in self.path}[prov]
        return prov, got

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
        prov, authed = self._auth(body)
        FakeForge.seen.append((prov, 'POST', self.path.split('?')[0]))
        if not authed:
            return self._send(401, {'message': 'bad credentials'})
        n = len(FakeForge.prs) + 1
        head = body.get('head') or body.get('source_branch')
        FakeForge.prs[(prov, n)] = head
        url = f'https://forge.test/{prov}/acme/app/{"merge_requests" if prov == "gitlab" else "pull"}/{n}'
        if prov == 'gitlab':
            return self._send(201, {'iid': n, 'web_url': url, 'state': 'opened', 'sha': 'a' * 40})
        return self._send(201, {'number': n, 'html_url': url, 'state': 'open', 'head': {'sha': 'a' * 40, 'ref': head}})

    def do_GET(self):
        prov, authed = self._auth(None)
        FakeForge.seen.append((prov, 'GET', self.path.split('?')[0]))
        if not authed:
            return self._send(401, {'message': 'bad credentials'})
        n = int(self.path.split('?')[0].rstrip('/').split('/')[-1]) if self.path.split('?')[0].rstrip('/').split('/')[-1].isdigit() else 0
        done = (prov, n) in FakeForge.merged
        url = f'https://forge.test/{prov}/acme/app/{"merge_requests" if prov == "gitlab" else "pull"}/{n}'
        if '/status' in self.path:
            return self._send(200, {'state': 'success'})
        if prov == 'gitlab':
            return self._send(200, {'iid': n, 'web_url': url, 'state': 'merged' if done else 'opened', 'sha': 'b' * 40,
                                    'head_pipeline': {'status': 'success'}})
        return self._send(200, {'number': n, 'html_url': url, 'state': 'closed' if done else 'open', 'merged': done, 'head': {'sha': 'b' * 40}})


@unittest.skipUnless(shutil.which('git'), '需要本机安装 git')
class ExternalGitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), FakeForge)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f'http://127.0.0.1:{cls.server.server_address[1]}'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.remote = os.path.join(self.tmp.name, 'remote.git')
        subprocess.run(['git', 'init', '--bare', '-q', '-b', 'main', self.remote], check=True)
        FakeForge.prs.clear(), FakeForge.seen.clear(), FakeForge.merged.clear()
        git_external._last.clear()
        for target, name, value in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                                    (store, '_ready', False), (store, '_tenant_ready', set()),
                                    (admin, 'relay_call', lambda *a, **k: {}),
                                    (netguard, 'check', lambda url: url),   # 本地假服务器与本地裸仓库
                                    (git_external, '_check_url', lambda url: url),
                                    (git_external, '_open', lambda req, timeout: urllib.request.urlopen(req, timeout=timeout)),
                                    (git_external, '_remote', lambda c: self.remote)]:
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.hub = app.app.test_client()
        c = app.app.test_client()
        c.post('/api/accounts/register', json={'username': 'owner26', 'name': '所有者', 'password': 'test-password-long', 'agree': True})
        r = c.post('/api/accounts/teams', json={'name': 'Git 团队', 'kind': 'dev'}).get_json()
        self.team, self.hdr = r['team_id'], {'Authorization': 'Bearer ' + r['token']}
        self.me = self.hub.get('/api/overview', headers=self.hdr).get_json()['me']['id']

    def bind(self, provider):
        r = self.hub.post('/api/git/config', headers=self.hdr, json={
            'provider': provider, 'repo_url': 'https://forge.test/acme/app.git', 'enabled': True, 'external_mode': True,
            'external_token': TOKEN, 'external_api_base': f'{self.base}/{provider}', 'rotate_secret': True})
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()['config']['webhook_secret']

    def task_with_file(self, title='登录接口', content=b'def login():\n    return 200\n'):
        now = time.time()
        with store.team_scope(self.team), store.project_scope('default'):
            tid = store.run("INSERT INTO tasks(title,assignee,status,accept,created_at) VALUES(?,?,?,?,?)", (title, self.me, 'doing', '返回 200', now))
            store.run("INSERT INTO file_history(path,rev,sha,author,task_id,ts,deleted,content) VALUES(?,?,?,?,?,?,0,?)",
                      ('src/login.py', 1, hashlib.sha256(content).hexdigest(), self.me, tid, 1790000000, content))
        return tid

    def tick(self):
        git_external._last.clear()
        with store.team_scope(self.team), store.project_scope('default'):
            return git_external.tick()

    def git(self, *args):
        return subprocess.run(['git', '--git-dir', self.remote, *args], check=True, capture_output=True).stdout.decode()

    def finish(self, tid):
        with store.team_scope(self.team), store.project_scope('default'):
            store.run("UPDATE tasks SET status='done',finished_at=? WHERE id=?", (time.time(), tid))

    def test_branch_pr_and_backlink_for_three_platforms(self):
        for prov in ('github', 'gitlab', 'gitee'):
            with self.subTest(provider=prov):
                self.bind(prov)
                tid = self.task_with_file(title=f'{prov} 任务')
                self.assertEqual(self.tick()['pushed'], 1)
                branch = f'task/{tid}-{prov}'
                self.assertIn('return 200', self.git('show', f'{branch}:src/login.py'))
                self.assertEqual(self.tick()['pushed'], 0, '没有新改动不重复推送')
                self.finish(tid)
                self.assertEqual(self.tick()['prs'], 1, '验收通过后创建 PR/MR')
                self.assertIn((prov, 'POST', f'/{prov}/projects/acme%2Fapp/merge_requests' if prov == 'gitlab' else f'/{prov}/repos/acme/app/pulls'),
                              FakeForge.seen)
                n = max(k[1] for k in FakeForge.prs if k[0] == prov)
                FakeForge.merged.add((prov, n))
                with store.team_scope(self.team), store.project_scope('default'):
                    store.run("UPDATE git_task_links SET updated=0 WHERE task_id=?", (tid,))   # 模拟 Webhook 没收到，轮询兜底
                self.tick()
                with store.team_scope(self.team), store.project_scope('default'):
                    t = store.row("SELECT merged_at FROM tasks WHERE id=?", (tid,))
                    link = store.row("SELECT state,url FROM git_task_links WHERE kind='pr' AND task_id=?", (tid,))
                self.assertIsNotNone(t['merged_at'], '合并后任务标记为已合并')
                self.assertEqual(link['state'], 'merged')
                self.assertTrue(link['url'].startswith(f'https://forge.test/{prov}/'))

    def test_webhook_duplicate_processed_once_and_marks_merged(self):
        secret = self.bind('github')
        tid = self.task_with_file()
        self.tick()
        payload = json.dumps({'action': 'closed', 'repository': {'html_url': 'https://forge.test/acme/app'},
                              'pull_request': {'number': 7, 'merged': True, 'html_url': 'https://forge.test/acme/app/pull/7',
                                               'head': {'ref': f'task/{tid}-x', 'sha': 'c' * 40}, 'updated_at': '2026-12-01T00:00:00Z'}}).encode()
        sig = 'sha256=' + hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
        h = {'X-Hub-Signature-256': sig, 'X-GitHub-Delivery': 'd-26', 'Content-Type': 'application/json'}
        url = f'/api/git/webhook/github/{self.team}/default'
        first = self.hub.post(url, data=payload, headers=h).get_json()
        second = self.hub.post(url, data=payload, headers=h).get_json()
        self.assertTrue(first['merged'])
        self.assertTrue(second['duplicate'], '重复投递只处理一次')
        with store.team_scope(self.team), store.project_scope('default'):
            self.assertEqual(store.row("SELECT COUNT(*) n FROM events WHERE kind='git_merged' AND task_id=?", (tid,))['n'], 1)

    def test_token_never_exposed(self):
        self.bind('github')
        self.task_with_file()
        with self.assertLogs(level=logging.DEBUG) as logs:
            logging.getLogger('probe').info('start')
            self.tick()
            with patch.object(git_external, '_remote', lambda c: os.path.join(self.tmp.name, 'missing.git') + f'?{TOKEN}'):
                self.task_with_file(title='第二个')
                self.tick()
        bodies = [self.hub.get('/api/git/config', headers=self.hdr).get_data(as_text=True),
                  self.hub.get('/api/git/external', headers=self.hdr).get_data(as_text=True)]
        with store.team_scope(self.team), store.project_scope('default'):
            bodies.append(json.dumps(store.rows("SELECT msg FROM events"), ensure_ascii=False))
            bodies.append(json.dumps(store.rows("SELECT error FROM git_external_pushes"), ensure_ascii=False))
        bodies += logs.output
        for text in bodies:
            self.assertNotIn(TOKEN, text)
        self.assertIn(TOKEN[-4:], bodies[1], '只显示末四位')

    def test_unbound_project_unchanged(self):
        self.task_with_file()
        self.assertEqual(self.tick(), {})
        with store.team_scope(self.team), store.project_scope('default'):
            self.assertEqual(store.row("SELECT COUNT(*) n FROM git_external_pushes")['n'], 0)
        self.assertEqual(self.git('for-each-ref'), '', '没有推送任何内容')
        self.assertEqual(self.hub.post('/api/git/external/migrate', headers=self.hdr, json={}).status_code, 409)

    def test_report_links_external_pr(self):
        self.bind('github')
        tid = self.task_with_file()
        self.tick()
        self.finish(tid)
        self.tick()
        md = self.hub.get('/api/reports/team?format=md', headers=self.hdr).get_data(as_text=True)
        self.assertIn('外部仓库的 PR / MR', md)
        self.assertIn('https://forge.test/github/acme/app/pull/1', md)

    def test_history_migration_repeatable(self):
        self.bind('gitlab')
        with store.team_scope(self.team), store.project_scope('default'):
            for i, body in enumerate([b'v1\n', b'v2\n'], 1):
                store.run("INSERT INTO file_history(path,rev,sha,author,task_id,ts,deleted,content) VALUES(?,?,?,?,?,?,0,?)",
                          ('README.md', i, hashlib.sha256(body).hexdigest(), self.me, None, 1790000000 + i, body))
                store.run("DELETE FROM files WHERE path='README.md'")
                store.run("INSERT INTO files(path,rev,sha,size,author,updated_at,deleted,content) VALUES(?,?,?,?,?,?,0,?)",
                          ('README.md', i, hashlib.sha256(body).hexdigest(), len(body), self.me, 1790000000 + i, body))
        a = self.hub.post('/api/git/external/migrate', headers=self.hdr, json={}).get_json()
        self.assertTrue(a['ok'], a)
        self.assertEqual(a['branch'], 'main', '远端为空时推到默认分支')
        self.assertEqual(self.git('show', 'main:README.md'), 'v2\n')
        b = self.hub.post('/api/git/external/migrate', headers=self.hdr, json={}).get_json()
        self.assertEqual(b['head_sha'], a['head_sha'], '重复执行不产生新提交')
        self.assertEqual(b['branch'], 'teamagent/history')


if __name__ == '__main__':
    unittest.main()
