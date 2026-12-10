"""Git 桥接权限：终审签核角色、禁止自签与互签、自建任务 owns 越界。"""
import os
import random
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT / 'shared')]
import app as hub_app  # noqa: E402
import store  # noqa: E402

REPO = 'https://git.example.test/acme/demo'
ITEMS = [{'id': 'r1', 'text': '修复', 'path': 'src/a.py', 'kind': 'file', 'required': True}]


class GitBridgePermissionTests(unittest.TestCase):
    def setUp(self):
        self._ip = f'10.44.{random.randint(10, 250)}.{random.randint(1, 250)}'
        self.owner, self.worker = hub_app.app.test_client(), hub_app.app.test_client()
        if not (os.environ.get('TEAMAGENT_MYSQL_HOST') or os.environ.get('TEAMAGENT_MYSQL_URL')):
            folder = self.enterContext(tempfile.TemporaryDirectory())
            self.enterContext(patch.multiple(store, STORAGE=folder, DB_PATH=str(Path(folder) / 'hub.sqlite3'),
                                             _ready=False, _tenant_ready=set()))
        self.enterContext(patch.dict(hub_app.app.config, TESTING=True))
        sfx = uuid.uuid4().hex[:10]
        for cli, name in ((self.owner, f'own_{sfx}'), (self.worker, f'wrk_{sfx}')):
            r = cli.post('/api/accounts/register', json={'agree': True, 'username': name, 'name': name,
                                                         'password': 'strong-password-gb'}, environ_base={'REMOTE_ADDR': self._ip})
            self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        team = self._api(self.owner, '/api/accounts/teams', {'name': f'权限团队_{sfx}'})
        self.team_id, self.owner_tok = team['team_id'], team['token']
        inv = self._api(self.owner, '/api/team/invitations', {'label': 'w'}, self.owner_tok)
        self.worker_tok = self._api(self.worker, '/api/accounts/join', {'code': inv['code']})['token']
        self.project_id = self._api(self.owner, '/api/projects', {'name': f'p_{sfx}', 'kind': 'dev'}, self.owner_tok)['project_id']
        with store.team_scope(self.team_id):
            self.owner_id = store.row('SELECT id FROM members WHERE token=?', (self.owner_tok,))['id']
            self.worker_id = store.row('SELECT id FROM members WHERE token=?', (self.worker_tok,))['id']
        self._api(self.owner, '/api/git/config', {'provider': 'github', 'repo_url': REPO, 'enabled': True,
                                                   'allow_external_write': False}, self.owner_tok)
        self._n = 0

    def _api(self, cli, path, body=None, token=None, code=200):
        headers = {'X-Project-ID': getattr(self, 'project_id', 'default')}
        if token:
            headers['Authorization'] = f'Bearer {token}'
        r = cli.open(path, method='GET' if body is None else 'POST', json=body, headers=headers)
        self.assertEqual(r.status_code, code, r.get_data(as_text=True))
        return r.get_json()

    def _bind(self, cli, tok, assignee, owns, code=200):
        self._n += 1
        return self._api(cli, '/api/git/issues/bind-task', {
            'provider': 'github', 'issue_key': f'acme/demo#{self._n}', 'issue_url': f'{REPO}/issues/{self._n}',
            'title': f'任务 {self._n}', 'owns': owns, 'assignee': assignee, 'accept_items': ITEMS}, tok, code=code)

    def _grant(self, role):
        with store.team_scope(self.team_id), store.project_scope(self.project_id):
            store.set_cfg('enterprise_project_roles', {str(self.worker_id): role})

    def test_plain_member_cannot_sign_off(self):
        tid = self._bind(self.owner, self.owner_tok, self.owner_id, ['src/'])['task_id']
        self._api(self.worker, f'/api/git/tasks/{tid}/signoff', {}, self.worker_tok, code=403)

    def test_assignee_cannot_sign_own_task(self):
        tid = self._bind(self.owner, self.owner_tok, self.worker_id, ['src/'])['task_id']
        self._grant('reviewer')
        self._api(self.worker, f'/api/git/tasks/{tid}/signoff', {}, self.worker_tok, code=403)

    def test_mutual_signoff_is_rejected(self):
        mine = self._bind(self.owner, self.owner_tok, self.worker_id, ['src/'])['task_id']
        theirs = self._bind(self.owner, self.owner_tok, self.owner_id, ['docs/'])['task_id']
        with store.team_scope(self.team_id), store.project_scope(self.project_id):
            now = time.time()
            store.run('INSERT INTO git_delivery_records(task_id,project_id,signoff_by,signoff_at,record_json,created_at) '
                      'VALUES(?,?,?,?,?,?)', (mine, self.project_id, self.owner_id, now, '{}', now))
        self._grant('reviewer')
        r = self._api(self.worker, f'/api/git/tasks/{theirs}/signoff', {}, self.worker_tok, code=403)
        self.assertIn('互相签核', r['error'])

    def test_member_owns_outside_grant_is_rejected(self):
        self._bind(self.worker, self.worker_tok, self.worker_id, ['hub/secret/'], code=403)
        self._bind(self.owner, self.owner_tok, self.worker_id, ['src/'])
        self._bind(self.worker, self.worker_tok, self.worker_id, ['src/sub/'])   # 在本人已分配目录内
        self._bind(self.worker, self.worker_tok, self.worker_id, ['docs/'], code=403)

    def test_admin_flow_still_works(self):
        r = self._bind(self.owner, self.owner_tok, self.worker_id, ['anything/'])
        self.assertTrue(r['task_id'])


if __name__ == '__main__':
    unittest.main()
