import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'hub'), str(ROOT / 'shared')]
import app
import accounts
import chat
import chat_actions
import dispatch
import jobs
import store
import tasks


class AccountsChatTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [patch.object(store, 'STORAGE', self.tmp.name),
                        patch.object(store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                        patch.object(store, '_ready', False)]
        for p in self.patches:
            p.start()
        self.addCleanup(self.tmp.cleanup)
        for p in self.patches:
            self.addCleanup(p.stop)
        self.a = app.app.test_client()
        self.b = app.app.test_client()
        self.legacy = self.member('原管理员', 'admin', 'old-token')
        self.oldhdr = dict(Authorization='Bearer old-token')
        store.set_cfg('project_name', '原团队')
        store.set_cfg('cp_key', 'private-production-key')
        store.set_cfg('relay_secret', 'private-relay-secret')

    def member(self, name, role, token):
        return store.run('INSERT INTO members(name,role,token,relay_key,created_at) VALUES(?,?,?,?,?)',
                         (name, role, token, 'rk-' + token, time.time()))

    def register(self, client, username, name):
        r = client.post('/api/accounts/register', json=dict(agree=True, username=username, name=name, password='test-password-long'))
        self.assertEqual(r.status_code, 200, r.json)
        return r

    def create(self, client, name):
        r = client.post('/api/accounts/teams', json=dict(name=name))
        self.assertEqual(r.status_code, 200, r.json)
        return r.json['team_id'], dict(Authorization='Bearer ' + r.json['token'])

    def task(self, mid, title='测试任务', status='todo'):
        return store.run('INSERT INTO tasks(title,assignee,status,created_at) VALUES(?,?,?,?)', (title, mid, status, time.time()))

    def test_register_rate_limit_stays_at_twelve_per_ip(self):
        # 生产上限固定为同一 IP 15 分钟 12 次；端到端启动器（scripts/run_e2e_hub.py）只在自己的进程里放宽。
        source = Path(accounts.__file__).read_text(encoding='utf-8')
        self.assertIn("limited('register', 12)", source)
        for i in range(12):
            self.register(self.a, f'limit{i}', f'限流{i}')
        r = self.a.post('/api/accounts/register', json=dict(agree=True, username='limit12', name='限流12', password='test-password-long'))
        self.assertEqual(r.status_code, 429, r.json)
        self.assertIn('注册过于频繁', r.json.get('error', ''))

    def test_password_session_and_logout(self):
        r = self.register(self.a, 'alice', '甲')
        self.assertIn('HttpOnly', r.headers['Set-Cookie'])
        with accounts.registry() as c:
            self.assertNotIn('test-password-long', c.execute('SELECT password FROM accounts').fetchone()[0])
        self.assertEqual(self.a.post('/api/accounts/register', json=dict(agree=True, username='alice', name='乙', password='1234567890')).status_code, 400)
        self.assertEqual(self.a.post('/api/accounts/login', json=dict(username='alice', password='wrong')).status_code, 401)
        self.a.post('/api/accounts/logout', json={})
        self.assertEqual(self.a.get('/api/accounts/me').status_code, 401)
        self.assertEqual(self.a.post('/api/accounts/login', json=dict(username='alice', password='test-password-long')).status_code, 200)

    def test_teams_isolate_all_data_and_preserve_old_client(self):
        store.run("INSERT INTO files(path,content) VALUES('private.py',?)", (b'private',))
        self.task(self.legacy, '原任务')
        self.register(self.a, 'alice', '甲')
        tid, hdr = self.create(self.a, '新团队')
        ov = self.a.get('/api/overview', headers=hdr).json['overview']
        self.assertEqual(ov['project'], '新团队')
        self.assertEqual(ov['tasks'], [])
        self.assertEqual(len(ov['members']), 1)
        self.assertEqual(self.a.get('/api/repo/file?path=private.py', headers=hdr).status_code, 404)
        self.assertEqual(self.a.get('/api/chat', headers=hdr).json['messages'], [])
        self.assertEqual(self.a.get('/api/budget', headers=hdr).json['budget']['spent'], 0)
        with store.team_scope(tid):
            self.assertEqual(store.conf()['cp_key'], '')
            self.assertEqual(store.conf()['relay_secret'], '')
            self.assertEqual(store.conf()['prices'], {})
        self.a.post('/api/team', json=dict(name='已编辑', track='测试', brief='说明'), headers=hdr)
        self.assertEqual(store.conf()['project_name'], '原团队')
        r = self.a.post('/api/agent/ping', json=dict(host='existing-desktop', mode='daemon'), headers=self.oldhdr)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(store.row('SELECT host FROM presence')['host'], 'existing-desktop')
        self.assertEqual(self.a.get('/api/overview', headers=self.oldhdr).json['overview']['project'], '原团队')
        self.assertEqual(self.a.get('/api/overview', headers={'Authorization': 'Bearer tm_' + 'a'*32 + '_' + 'b'*32}).status_code, 401)
        self.assertEqual(self.a.post('/api/accounts/enter', json=dict(team_id='legacy')).status_code, 403)

    def test_invitation_permissions_revocation_use_once_and_removal(self):
        self.register(self.a, 'alice', '甲')
        tid, hdr = self.create(self.a, '测试组')
        self.register(self.b, 'bob', '乙')
        code = self.a.post('/api/team/invitations', json={}, headers=hdr).json['code']
        r = self.b.post('/api/accounts/join', json=dict(code=code))
        self.assertEqual(r.status_code, 200, r.json)
        bobhdr = dict(Authorization='Bearer ' + r.json['token'])
        self.assertEqual(self.b.post('/api/team/invitations', json={}, headers=bobhdr).status_code, 403)
        self.assertEqual(self.b.post('/api/team', json=dict(name='越权'), headers=bobhdr).status_code, 403)
        # 第 04 段：已是成员再次打开邀请链接，幂等成功并标记 already，不再报错
        again = self.b.post('/api/accounts/join', json=dict(code=code))
        self.assertEqual(again.status_code, 200, again.json)
        self.assertTrue(again.json['already'])
        inv = self.a.post('/api/team/invitations', json={}, headers=hdr).json
        self.a.post(f"/api/team/invitations/{inv['id']}/revoke", json={}, headers=hdr)
        self.assertTrue(self.b.post('/api/accounts/join', json=dict(code=inv['code'])).json['already'])
        # 撤销对非成员仍然生效，并返回明确错误码
        carol = app.app.test_client()
        self.register(carol, 'carol', '丙')
        r = carol.post('/api/accounts/join', json=dict(code=inv['code']))
        self.assertEqual(r.status_code, 410)
        self.assertEqual(r.json['reason_code'], 'invite_revoked')
        members = self.a.get('/api/team', headers=hdr).json['members']
        bob = next(m for m in members if m['name'] == '乙')
        r = self.a.post(f"/api/team/members/{bob['id']}", json=dict(name='乙', role='removed'), headers=hdr)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.b.get('/api/overview', headers=bobhdr).status_code, 401)
        self.assertEqual(self.b.get('/api/accounts/teams').json['teams'], [])

    def test_same_account_owns_and_joins_multiple_teams(self):
        from unittest import mock
        import platform_admin   # 第 07 段的每日建团队上限会挡住本用例一次建多个团队，这里临时放开
        patcher = mock.patch.dict(platform_admin.DEFAULTS, {'teams_per_account_day': 0})
        patcher.start(); self.addCleanup(patcher.stop)
        self.register(self.a, 'alice', '甲')
        self.register(self.b, 'bob', '乙')
        owned = dict(self.create(self.a, f'甲的团队 {i}') for i in range(11))
        joined = {}
        for i in range(2):
            tid, owner_headers = self.create(self.b, f'乙的团队 {i}')
            code = self.b.post('/api/team/invitations', json={}, headers=owner_headers).json['code']
            r = self.a.post('/api/accounts/join', json=dict(code=code))
            self.assertEqual(r.status_code, 200, r.json)
            joined[tid] = r.json['token']
        teams = {t['id']: t for t in self.a.get('/api/accounts/teams').json['teams']}
        self.assertEqual(set(teams), set(owned) | set(joined))
        for tid in owned:
            self.assertTrue(teams[tid]['owner'])
        for tid, token in joined.items():
            self.assertFalse(teams[tid]['owner'])
            self.assertEqual(teams[tid]['role'], 'member')
            self.assertEqual(self.a.post('/api/accounts/enter', json=dict(team_id=tid)).json['token'], token)
            self.assertEqual(self.a.get('/api/team/contributions', headers={'Authorization': 'Bearer ' + token}).status_code, 403)
        for hdr in owned.values():
            self.assertEqual(self.a.get('/api/team/contributions', headers=hdr).status_code, 200)

    def test_owner_contributions_are_team_scoped_and_grouped_across_projects(self):
        self.register(self.a, 'alice', '甲')
        self.register(self.b, 'bob', '乙')
        tid, hdr = self.create(self.a, '统计组')
        _, other_hdr = self.create(self.a, '另一组')
        code = self.a.post('/api/team/invitations', json={}, headers=hdr).json['code']
        worker = self.b.post('/api/accounts/join', json=dict(code=code)).json['token']
        worker_hdr = {'Authorization': 'Bearer ' + worker}
        mid = self.b.get('/api/team', headers=worker_hdr).json['me']
        self.assertEqual(self.a.post(f'/api/team/members/{mid}', headers=hdr, json=dict(name='乙', role='admin')).status_code, 200)
        self.assertEqual(self.b.get('/api/team/contributions', headers=worker_hdr).status_code, 403)
        created = self.a.post('/api/projects', headers=hdr, json=dict(name='第二项目'))
        pid = created.json['project_id']
        now = time.time()
        with store.team_scope(tid):
            self.task(mid)
            store.run("INSERT INTO tasks(title,assignee,status,finished_at) VALUES('刚交付',?,'done',?)", (mid, now))
            store.run("INSERT INTO tasks(title,assignee,status,finished_at) VALUES('较早交付',?,'done',?)", (mid, now - 8 * 86400))
            store.run("INSERT INTO events(ts,member_id,kind) VALUES(?,?,'push')", (now, mid))
            with store.project_scope(pid):
                approved = store.run("INSERT INTO human_tasks(title,assignee,status,finished) VALUES('通过审核',?,'approved',?)", (mid, now))
                store.run("INSERT INTO human_submissions(task_id,member_id,ts,state) VALUES(?,?,?,'approved')", (approved, mid, now))
                store.run("INSERT INTO human_tasks(title,assignee,status,due_ts) VALUES('过期工作',?,'todo',?)", (mid, now - 60))
                store.run("INSERT INTO paper_sections(title,owner,status,finished) VALUES('定稿章节',?,'done',?)", (mid, now))

        def result(headers, query):
            r = self.a.get('/api/team/contributions' + query, headers=headers)
            self.assertEqual(r.status_code, 200, r.json)
            return r.json['members']

        summary = next(m for m in result(hdr, '?days=7') if m['id'] == mid)
        self.assertEqual([summary[k] for k in ('agent_done', 'human_done', 'paper_done', 'pushes', 'active_days', 'pending', 'overdue')], [1, 1, 1, 1, 1, 2, 1])
        summary = next(m for m in result(hdr, '?days=30') if m['id'] == mid)
        self.assertEqual(summary['agent_done'], 2)
        summary = next(m for m in result(hdr, '?project=' + pid) if m['id'] == mid)
        self.assertEqual([summary[k] for k in ('agent_done', 'human_done', 'pushes', 'pending')], [0, 1, 0, 1])
        self.assertEqual(self.a.get('/api/team/contributions?project=' + pid, headers=other_hdr).status_code, 404)
        self.assertEqual(result(other_hdr, '')[0]['agent_done'], 0)

    def test_token_team_cannot_link_to_account_and_self_admin_cannot_remove(self):
        self.register(self.a, 'alice', '甲')
        self.assertEqual(self.a.post('/api/team/link-account', json={}).status_code, 401)
        # The token-only team stays outside the account system: no linking, listing or entering.
        self.assertEqual(self.a.post('/api/team/link-account', json={}, headers=self.oldhdr).status_code, 403)
        self.assertEqual(self.a.get('/api/accounts/teams').json['teams'], [])
        self.assertEqual(self.a.post('/api/accounts/enter', json=dict(team_id='legacy')).status_code, 403)
        self.assertEqual(self.a.post(f'/api/team/members/{self.legacy}', json=dict(name='原管理员', role='removed'), headers=self.oldhdr).status_code, 400)

    def test_background_job_keeps_team_context(self):
        self.register(self.a, 'alice', '甲')
        tid, hdr = self.create(self.a, '线程组')
        with store.team_scope(tid):
            jid = jobs.start('test', lambda: (store.set_cfg('thread-test', 'tenant'), dict(team=store.team_id()))[1])
        for _ in range(100):
            r = self.a.get(f'/api/jobs/{jid}', headers=hdr).json['job']
            if r['state'] != 'running':
                break
            time.sleep(.01)
        self.assertEqual(r['state'], 'done')
        self.assertEqual(r['result']['team'], tid)
        self.assertNotIn('thread-test', store.conf())
        self.assertIsNone(store.row('SELECT id FROM jobs WHERE id=?', (jid,)))

    def test_explicit_chat_assignment_locks_owner_and_preserves_progress(self):
        bob = self.member('张三', 'member', 'bob-token')
        store.run('INSERT INTO agent_runtime VALUES(?,?,?,?,?)',(bob,'test',time.time(),1,'ready'))
        tid = self.task(self.legacy, status='doing')
        store.run('UPDATE tasks SET progress=40,started_at=1 WHERE id=?', (tid,))
        with patch.object(chat.llm, 'chat', side_effect=AssertionError('No paid request')):
            r = chat.answer('原管理员', f'把 #{tid} 交给 张三', self.legacy)
        self.assertFalse(r['failed'], r)
        t = store.row('SELECT * FROM tasks WHERE id=?', (tid,))
        self.assertEqual((t['assignee'], t['assignment_locked'], t['status'], t['progress']), (bob, 1, 'todo', 40))
        self.assertFalse(dispatch._untouched(t))
        self.assertEqual(tasks.takeover_candidates(self.legacy, tasks.all_tasks(), {}, time.time()), [])
        other = self.member('王五', 'member', 'other-token')
        store.set_cfg('start_ts', 1)
        self.assertEqual(self.a.post(f'/api/tasks/{tid}/start', headers=dict(Authorization='Bearer other-token')).status_code, 403)
        self.assertIn('已分配', r['reply'])
        self.assertEqual(store.row("SELECT COUNT(*) n FROM events WHERE kind='dispatch'")['n'], 1)

    def test_model_actions_validate_current_question_and_whole_batch(self):
        bob = self.member('张三', 'member', 'bob-token')
        t1, t2 = self.task(self.legacy), self.task(self.legacy, '已完工', 'done')
        actions = [dict(task_id=t1, member_id=bob), dict(task_id=t2, member_id=bob)]
        with self.assertRaises(ValueError):
            chat_actions.apply_assignments(self.legacy, f'把 #{t1} 和 #{t2} 交给 张三', actions)
        self.assertEqual(store.row('SELECT assignee FROM tasks WHERE id=?', (t1,))['assignee'], self.legacy)
        with self.assertRaises(ValueError):
            chat_actions.apply_assignments(self.legacy, '请阅读代码', actions[:1])
        model = dict(reply='建议', assignments=[dict(task_id=t1, member_id=bob)])
        with patch.object(chat.llm, 'chat', return_value=json.dumps(model)):
            r = chat.answer('张三', f'请把 #{t1} 交给 张三', bob)
        self.assertFalse(r['failed'])
        self.assertEqual(store.row('SELECT assignee FROM tasks WHERE id=?', (t1,))['assignee'], self.legacy)

    def test_natural_language_model_assignment_and_admin_revocation(self):
        bob = self.member('张三', 'member', 'bob-token')
        store.run('INSERT INTO agent_runtime VALUES(?,?,?,?,?)',(bob,'test',time.time(),1,'ready'))
        tid = self.task(self.legacy, '接口联调')
        plan = json.dumps(dict(reply='准备改派', assignments=[dict(task_id=tid, member_id=bob)]))
        with patch.object(chat.llm, 'chat', return_value=plan):
            r = chat.answer('原管理员', '请安排张三负责接口联调', self.legacy)
        self.assertFalse(r['failed'], r)
        self.assertEqual(store.row('SELECT assignee FROM tasks WHERE id=?', (tid,))['assignee'], bob)
        store.run("UPDATE members SET role='member' WHERE id=?", (self.legacy,))
        with self.assertRaisesRegex(ValueError, '管理员'):
            chat_actions.apply_assignments(self.legacy, f'把 #{tid} 交给 张三', [dict(task_id=tid, member_id=bob)])


if __name__ == '__main__':
    unittest.main()
