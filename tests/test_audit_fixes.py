"""Regression tests for all P0/P1/P2 findings from the security & code audit report."""
import base64
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT / 'shared'), str(ROOT / 'client')]

import app, store, accounts, admin, platform_admin, tasks, scheduling, orchestration, llm, chat_actions, task_review, humans  # noqa: E402
import teamagent, teamctl, agent_studio  # noqa: E402


class AuditSecurityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for obj, key, val in [
            (store, 'STORAGE', self.tmp.name),
            (store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
            (store, '_ready', False),
            (store, '_tenant_ready', set()),
        ]:
            p = patch.object(obj, key, val)
            p.start()
            self.addCleanup(p.stop)
        p = patch.dict(app.app.config, TESTING=True)
        p.start()
        self.addCleanup(p.stop)
        self.c = app.app.test_client()

    def test_p0_1_site_admin_delete_blocks_last_and_cleans_on_delete(self):
        c1 = app.app.test_client()
        c2 = app.app.test_client()
        c1.post('/api/accounts/register', json=dict(agree=True, username='admin1', name='超管1', password='password-long-1'))
        c2.post('/api/accounts/register', json=dict(agree=True, username='admin2', name='超管2', password='password-long-2'))
        Path(self.tmp.name, 'site-admin.code').write_text('claim-xyz')
        self.assertEqual(c1.post('/api/platform/claim', json={'code': 'claim-xyz'}).status_code, 200)
        # Existing site_admin blocks re-claiming even if code file reappears
        Path(self.tmp.name, 'site-admin.code').write_text('claim-xyz')
        self.assertEqual(c2.post('/api/platform/claim', json={'code': 'claim-xyz'}).status_code, 409)
        # Last site_admin cannot delete account
        r = c1.post('/api/accounts/delete', json=dict(confirm='admin1', password='password-long-1'))
        self.assertEqual(r.status_code, 409)
        # Add admin2, then admin2 deletes account -> site_admins cleaned & new user does NOT inherit admin
        self.assertEqual(c1.post('/api/platform/admins', json=dict(username='admin2')).status_code, 200)
        self.assertEqual(c2.post('/api/accounts/delete', json=dict(confirm='admin2', password='password-long-2')).status_code, 200)
        c3 = app.app.test_client()
        c3.post('/api/accounts/register', json=dict(agree=True, username='newuser', name='新用户', password='password-long-3'))
        self.assertFalse(c3.get('/api/platform/me').json['site_admin'])

    def test_p0_2_cmd_sandbox_blocks_cmd_exe_bypasses(self):
        cwd = self.tmp.name
        dangerous = [
            "'x & powershell -enc ZQBjAGgAbwA='",
            "sh^utdown /s /t 0",
            "type .^.\\secret.txt",
            "type %USERPROFILE%\\.teamhub\\agent.json",
            "echo pwn>C:\\outside\\evil.bat",
            "echo pwn>>C:\\outside\\evil.bat",
        ]
        for cmd in dangerous:
            why = teamagent.is_dangerous(cmd, cwd)
            self.assertIsNotNone(why, f'Should have blocked: {cmd}')
        # Legitimate commands still allowed
        self.assertIsNone(teamagent.is_dangerous('python -m unittest -q', cwd))
        self.assertIsNone(teamagent.is_dangerous('echo hello > out.txt', cwd))

    def test_p0_3_safe_join_and_push_conflict_path_traversal(self):
        root = Path(self.tmp.name) / 'work'
        root.mkdir()
        self.assertIsNone(teamagent.safe_join(str(root), 'a.txt:ads'))
        self.assertIsNone(teamagent.safe_join(str(root), '../escape.txt'))
        self.assertEqual(teamagent.safe_join(str(root), 'sub/a.py'), os.path.realpath(str(root / 'sub' / 'a.py')))
        # Push conflict with ../../evil must NOT write outside workdir
        (root / 'ok.py').write_text('x = 1\n', encoding='utf-8')
        ag = teamagent.Agent(dict(teamagent.DEFAULTS), lambda _: None)
        cfg = {'dir': str(root), 'hub': 'http://hub.test', 'token': 't'}
        bad_resp = {
            'ok': True, 'accepted': [], 'unchanged': [], 'rejected': [],
            'conflicts': [{'path': '../../escaped', 'server_rev': 2, 'server_content_b64': base64.b64encode(b'evil').decode()}],
        }
        with patch.object(ag, 'call', return_value=bad_resp):
            _, notes, _ = ag.push(cfg, {'id': 1, 'owns': []}, 'sync')
        self.assertTrue(any('非法' in n for n in notes))
        self.assertFalse((Path(self.tmp.name).parent / 'escaped.theirs').exists())

    def test_p0_4_ssrf_blocked_in_hub_admin_settings(self):
        c1 = app.app.test_client()
        c1.post('/api/accounts/register', json=dict(agree=True, username='ssrf_user', name='甲', password='password-long-1'))
        r = c1.post('/api/accounts/teams', json=dict(name='SSRF测试团队')).json
        hdr = {'Authorization': 'Bearer ' + r['token']}
        for bad_url in ('http://127.0.0.1:8080/v1', 'http://169.254.169.254/latest', 'http://192.168.1.1/v1'):
            resp = c1.post('/api/admin/settings', json={'upstream_url': bad_url, 'upstream_key': 'sk-x'}, headers=hdr)
            self.assertEqual(resp.status_code, 400, bad_url)

    def test_p0_6_csrf_blocks_cross_origin_and_cross_port(self):
        c1 = app.app.test_client()
        c1.post('/api/accounts/register', json=dict(agree=True, username='csrfu', name='甲', password='password-long-1'))
        r = c1.post('/api/accounts/teams', json=dict(name='T'), headers={'Origin': 'http://localhost:9999'})
        self.assertEqual(r.status_code, 403)
        r2 = c1.post('/api/accounts/teams', json=dict(name='T'), headers={'Sec-Fetch-Site': 'cross-site'})
        self.assertEqual(r2.status_code, 403)

    def test_p1_hub_start_409_does_not_commit_takeover_and_takeover_skips_final(self):
        now = time.time()
        m1 = store.run("INSERT INTO members(name,role,token,relay_key,created_at) VALUES('甲','admin','t1','rk1',?)", (now,))
        m2 = store.run("INSERT INTO members(name,role,token,relay_key,created_at) VALUES('乙','member','t2','rk2',?)", (now,))
        store.set_cfg('start_ts', now - 9999)
        up = store.run("INSERT INTO tasks(title,assignee,status,created_at) VALUES('前置',?,'todo',?)", (m1, now))
        down = store.run("INSERT INTO tasks(title,assignee,status,deps,hard_deps,created_at) VALUES('后置',?,'todo',?,?,?)",
                         (m1, json.dumps([up]), json.dumps([up]), now))
        store.run("INSERT INTO agent_runtime VALUES(?,?,?,?,?)", (m2, 'test', now, 1, 'ready'))
        # m2 tries to start down whose dependency up is not done -> 409, assignee MUST remain m1!
        r = self.c.post(f'/api/tasks/{down}/start', json={}, headers={'Authorization': 'Bearer t2'})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(store.row('SELECT assignee FROM tasks WHERE id=?', (down,))['assignee'], m1)
        # blocked_final task (attempts >= MAX_ATTEMPTS) must NOT appear in takeover_candidates
        bf = store.run("INSERT INTO tasks(title,assignee,status,attempts,blocked_at,created_at) VALUES('耗尽',?,'blocked',?,?,?)",
                       (m1, tasks.MAX_ATTEMPTS, now - 9999, now))
        all_t = tasks.all_tasks()
        cands = tasks.takeover_candidates(m2, all_t, {t['id']: t for t in all_t}, now)
        self.assertNotIn(bf, [t['id'] for t in cands])

    def test_p1_dissolved_team_internal_usage_returns_410(self):
        c1 = app.app.test_client()
        c1.post('/api/accounts/register', json=dict(agree=True, username='disu', name='甲', password='password-long-1'))
        t = c1.post('/api/accounts/teams', json=dict(name='待解散')).json
        tid = t['team_id']
        accounts.dissolve(tid)
        r = c1.post('/internal/usage', json={'team': tid, 'member_id': 1, 'model': 'm'}, headers={'X-Relay-Secret': 'any'})
        self.assertEqual(r.status_code, 410)

    def test_p1_llm_timeout_and_escaped_quote_json_extractor(self):
        raw = 'prefix {"msg": "he said \\"hello {world}\\"", "ok": true} suffix'
        parsed = llm.extract_json(raw)
        self.assertEqual(parsed['msg'], 'he said "hello {world}"')
        self.assertTrue(parsed['ok'])
        with patch.object(llm, '_chat_once', return_value='ok') as m:
            llm.chat([{'role': 'user', 'content': 'hi'}], timeout=45, total=100)
        self.assertLessEqual(m.call_args.args[4], 45)

    def test_p1_chat_actions_blocks_summary_prompt_injection(self):
        now = time.time()
        adm = store.run("INSERT INTO members(name,role,token,relay_key,created_at) VALUES('组长','admin','ta','rka',?)", (now,))
        m = store.run("INSERT INTO members(name,role,token,relay_key,created_at) VALUES('张三','member','tb','rkb',?)", (now,))
        store.run("INSERT INTO agent_runtime VALUES(?,'n',?,1,'ready')", (m, now))
        tid = store.run("INSERT INTO tasks(title,assignee,status,created_at) VALUES('接口',?,'doing',?)", (adm, now))
        with self.assertRaises(ValueError):
            chat_actions.apply_assignments(adm, f'请总结张三在 #{tid} 上的完成情况。', [{'task_id': tid, 'member_id': m}])

    def test_p1_orchestration_contract_permissions_and_scheduling_contract_ok(self):
        now = time.time()
        m1 = store.run("INSERT INTO members(name,role,token,relay_key,created_at) VALUES('甲','member','t1','rk1',?)", (now,))
        m2 = store.run("INSERT INTO members(name,role,token,relay_key,created_at) VALUES('乙','member','t2','rk2',?)", (now,))
        up = store.run("INSERT INTO tasks(title,assignee,status,created_at) VALUES('上游',?,'todo',?)", (m1, now))
        down = store.run("INSERT INTO tasks(title,assignee,status,deps,created_at) VALUES('下游',?,'todo',?,?)", (m2, json.dumps([up]), now))
        cid = orchestration.propose({'task_id': up, 'body': '接口返回 {id, name} 列表，下游先按桩开发'}, m1)
        self.assertTrue(orchestration.contract_ok(down, up))
        # Non-owner cannot overwrite an already agreed contract
        with self.assertRaises(PermissionError):
            orchestration.propose({'task_id': up, 'body': '被其他人恶意篡改的约定内容至少十个字'}, m2)
        # default_hours cannot be 0.0001
        up2 = store.run("INSERT INTO tasks(title,assignee,status,created_at) VALUES('上游2',?,'todo',?)", (m1, now))
        cid2 = orchestration.propose({'task_id': up2, 'body': '另一个上游接口约定内容超过十个字', 'default_hours': 0.0001}, m2, now=now)
        c2 = store.row('SELECT default_ts FROM contracts WHERE id=?', (cid2,))
        self.assertGreaterEqual(c2['default_ts'] - now, 0.25 * 3600 - 1)

    def test_p1_agent_tools_and_studio_traversal_and_reminder_ts(self):
        rp = next(t for t in teamagent.AGENT_TOOLS if t['function']['name'] == 'report_progress')
        props = rp['function']['parameters']['properties']
        for k in ('design_brief', 'preview', 'design_review', 'browser', 'learn', 'exchange', 'inbox'):
            self.assertIn(k, props)
        st = agent_studio.Studio(home=self.tmp.name)
        with self.assertRaises(ValueError):
            st.action('forge/network/../../../api/admin/settings', {})
        with self.assertRaises(ValueError):
            st.action('forge/team-review', {'id': '../../admin', 'state': 'approved'})
        with patch.object(agent_studio, 'focus_window'):
            st.action('reminder/open', {'kind': 'issue', 'id': 3, 'title': 'hi'})
        self.assertIn('ts', st.open_request)


if __name__ == '__main__':
    unittest.main()
