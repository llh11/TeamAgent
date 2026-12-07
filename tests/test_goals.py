"""第 20 步：老板的 AI 参谋 · 目标驱动。

目标 → 草案 → 修改并确认 → 项目创建并关联；里程碑会延期的场景在一个评估周期内出现调整方案，数字与数据库一致；
request_support 在对方同意前不产生改动；老板无法直接改团队任务（403）；回答附带依据；模型不可用时仍显示偏差；
用量标记“参谋”，自动生成次数上限生效。
"""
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
import accounts  # noqa: E402
import admin  # noqa: E402
import app  # noqa: E402
import goals  # noqa: E402
import llm  # noqa: E402
import orgs as org  # noqa: E402
import store  # noqa: E402

DAY = 86400


def down(*a, **k):
    raise RuntimeError('model down')


class GoalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        for target, name, value in [(store, 'STORAGE', self.tmp.name), (store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
                                    (store, '_ready', False), (store, '_tenant_ready', set()),
                                    (admin, 'relay_call', lambda *a, **k: {})]:
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        goals._last_eval['ts'] = 0
        self.hub = app.app.test_client()
        self.boss = self.account('boss20', '老板')
        self.oid = self.boss.post('/api/orgs', json={'name': '公司'}).get_json()['org']['id']
        self.teams = []
        for i, client in enumerate([self.boss, self.account('lead20', '负责人')]):   # 团队 0 由老板本人创建（老板是该团队管理员）
            r = client.post('/api/accounts/teams', json={'name': f'团队{i}', 'kind': 'dev'}).get_json()
            hdr = {'Authorization': 'Bearer ' + r['token']}
            self.boss.post(f'/api/orgs/{self.oid}/invites', json={'team_id': r['team_id']})
            inv = self.hub.get('/api/team/org', headers=hdr).get_json()['invites'][0]
            self.hub.post(f"/api/team/org/invites/{inv['id']}/accept", headers=hdr, json={})
            self.teams.append((r['team_id'], hdr))

    def account(self, username, name):
        c = app.app.test_client()
        r = c.post('/api/accounts/register', json={'username': username, 'name': name, 'password': 'test-password-long', 'agree': True})
        self.assertEqual(r.status_code, 200, r.get_json())
        return c

    def goal(self, **kw):
        body = {'name': '季度上线', 'measure': '上线并有 10 家客户', 'deadline': '2027-03-31', 'owner_team': self.teams[0][0]}
        body.update(kw)
        r = self.boss.post(f'/api/orgs/{self.oid}/goals', json=body).get_json()
        self.assertTrue(r['ok'], r)
        return r['goal_id']

    def test_draft_edit_confirm_creates_and_links_projects(self):
        gid = self.goal()
        with patch.object(llm, 'chat', down):
            d = self.boss.post(f'/api/orgs/{self.oid}/goals/{gid}/draft', json={}).get_json()
        self.assertEqual(d['source'], 'template', '模型不可用时用规则模板')
        draft = d['draft']
        draft['projects'] = [{'name': '前端改版', 'team': self.teams[0][0], 'why': ''}, {'name': '接口支持', 'team': self.teams[1][0], 'why': ''}]
        base = f"/api/orgs/{self.oid}/goals/{gid}/drafts/{d['draft_id']}"
        self.assertEqual(self.boss.post(base, json={'draft': draft}).status_code, 200)
        r = self.boss.post(base + '/confirm', json={}).get_json()
        self.assertEqual([p['name'] for p in r['created']], ['前端改版'], '老板是团队 0 的管理员：直接创建')
        self.assertEqual([p['name'] for p in r['requested']], ['接口支持'], '团队 1 由负责人确认')
        view = self.boss.get(f'/api/orgs/{self.oid}/goals/{gid}').get_json()['goal']
        self.assertEqual([p['name'] for p in view['projects']], ['前端改版'])
        self.assertEqual(len(view['milestones']), 3)
        req = self.hub.get('/api/team/goal-requests', headers=self.teams[1][1]).get_json()['items'][0]
        self.assertEqual(self.hub.post(f"/api/team/goal-requests/{req['id']}/accept", headers=self.teams[1][1], json={}).status_code, 200)
        view = self.boss.get(f'/api/orgs/{self.oid}/goals/{gid}').get_json()['goal']
        self.assertEqual(sorted(p['name'] for p in view['projects']), ['前端改版', '接口支持'])

    def link_project(self, gid, done, total):
        tid = self.teams[0][0]
        with store.team_scope(tid), store.project_scope('default'):
            for i in range(total):
                store.run("INSERT INTO tasks(title,status,created_at) VALUES(?,?,?)", (f'任务{i}', 'done' if i < done else 'todo', time.time()))
        self.assertEqual(self.boss.post(f'/api/orgs/{self.oid}/goals/{gid}/link', json={'team': tid, 'project': 'default'}).status_code, 200)

    def age_goal(self, gid, days):
        with accounts.registry(True) as c:
            c.execute("UPDATE goals SET created=created-?, progress_changed=? WHERE id=?", (days * DAY, time.time(), gid))

    def test_late_milestone_produces_plan_with_db_numbers(self):
        gid = self.goal()
        self.link_project(gid, 1, 10)            # 项目完成率 10%，没有里程碑完成 → 进度 = (10 + 0) / 2 = 5
        with accounts.registry(True) as c:
            c.execute("INSERT INTO goal_milestones(goal,title,due_ts,position) VALUES(?,?,?,?)", (gid, '内测', time.time() + 5 * DAY, 0))
            c.execute("INSERT INTO goal_milestones(goal,title,due_ts,position) VALUES(?,?,?,?)", (gid, '上线', time.time() + 30 * DAY, 1))
        self.age_goal(gid, 10)                   # 10 天 5 个百分点 → 每天 0.5
        with patch.object(llm, 'chat', down):
            made = goals.tick()
        self.assertEqual(len(made), 1, '一个评估周期内出现调整方案')
        view = self.boss.get(f'/api/orgs/{self.oid}/goals/{gid}').get_json()['goal']
        self.assertEqual(view['progress'], 5)
        late = next(s for s in view['signals'] if s['type'] == 'milestone_late')
        self.assertEqual((late['evidence']['progress'], late['evidence']['target'], late['evidence']['rate_per_day']), (5, 50, 0.5))
        self.assertEqual(late['evidence']['milestone'], '内测')
        plan = view['plan']
        self.assertEqual(plan['source'], 'rules', '模型不可用时仍显示规则发现的偏差和选项')
        self.assertGreaterEqual(len(plan['options']), 2)
        self.assertEqual(plan['options'][0]['action']['name'], 'adjust_milestone')
        self.assertIn('0.5', plan['options'][0]['impact'])
        self.assertEqual(goals.tick(), [], '5 分钟内不重复评估')

    def test_auto_plan_daily_cap(self):
        gid = self.goal()
        with accounts.registry(True) as c:
            c.execute("INSERT INTO goal_signals(goal,type,severity,evidence,dedupe,state,created) VALUES(?,?,?,?,?,?,?)",
                      (gid, 'goal_stalled', 'warn', json.dumps({'days': 6, 'progress': 0}), 'x', 'open', time.time()))
        calls = []
        with patch.object(llm, 'chat', lambda *a, **k: calls.append(llm.USAGE_TAG.get()) or '目标 6 天没有进展。'):
            got = [goals.make_plan(gid, auto=True) for _ in range(3)]
            manual = goals.make_plan(gid, auto=False)
        self.assertEqual([bool(x) for x in got], [True, True, False], '每个目标每天自动生成最多 2 次')
        self.assertTrue(manual, '手动不受限')
        self.assertEqual(set(calls), {'advisor'}, '用量标记为参谋')
        import budget
        self.assertEqual(budget.USAGE_TAGS['advisor'], '/advisor')

    def test_request_support_no_change_until_accepted(self):
        gid = self.goal()
        t1, hdr1 = self.teams[1]
        with store.team_scope(t1), store.project_scope('default'):
            before = store.row("SELECT COUNT(*) n FROM tasks")['n'], store.row("SELECT COUNT(*) n FROM projects")['n']
        r = self.boss.post(f'/api/orgs/{self.oid}/goals/{gid}/actions', json={'name': 'request_support', 'params': {'team': t1, 'note': '需要协助'}})
        self.assertEqual(r.status_code, 200, r.get_json())
        with store.team_scope(t1), store.project_scope('default'):
            after = store.row("SELECT COUNT(*) n FROM tasks")['n'], store.row("SELECT COUNT(*) n FROM projects")['n']
        self.assertEqual(before, after, '对方同意前不产生任何改动')
        items = self.hub.get('/api/team/goal-requests', headers=hdr1).get_json()['items']
        self.assertEqual([(x['kind'], x['state']) for x in items], [('support', 'pending')])
        # 第 24 步起追加预算可用：组织所有者确认后生效；非所有者仍被拒绝（409）
        r = self.boss.post(f'/api/orgs/{self.oid}/goals/{gid}/actions', json={'name': 'raise_budget', 'params': {'amount': 10}})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.get_json()['result']['amount'], 10.0)
        with patch.object(org, 'org_role', lambda c, oid, account: ({}, 'admin')):
            self.assertEqual(self.boss.post(f'/api/orgs/{self.oid}/goals/{gid}/actions', json={'name': 'raise_budget', 'params': {'amount': 10}}).status_code, 409)
        self.assertEqual(self.boss.post(f'/api/orgs/{self.oid}/goals/{gid}/actions', json={'name': 'delete_tasks', 'params': {}}).status_code, 400)

    def test_boss_cannot_modify_team_tasks(self):
        tok = self.boss.post(f'/api/orgs/{self.oid}/enter', json={}).get_json()['token']
        hdr = {'Authorization': 'Bearer ' + tok}
        for path in ('/api/tasks/1', '/api/tasks/1/status', '/api/admin/plan', '/api/tasks/1/assign', '/api/tasks/1/reassign'):
            self.assertEqual(self.hub.post(path, headers=hdr, json={}).status_code, 403, path)

    def test_answers_cite_sources(self):
        gid = self.goal()
        self.link_project(gid, 2, 4)
        with patch.object(llm, 'chat', lambda *a, **k: '进度 25% [S1]，项目完成 2/4 [S2]。'):
            r = self.boss.post(f'/api/orgs/{self.oid}/goals/{gid}/ask', json={'question': '为什么延期'}).get_json()
        self.assertEqual([s['id'] for s in r['sources']], ['S1', 'S2'])
        self.assertTrue(all(s['link'] for s in r['sources']), '依据都可以点开')
        with patch.object(llm, 'chat', lambda *a, **k: '没有引用的回答'):
            r = self.boss.post(f'/api/orgs/{self.oid}/goals/{gid}/ask', json={'question': '还有什么办法'}).get_json()
        self.assertIsNone(r['answer'])
        self.assertTrue(r['sources'], '没有引用时直接列出依据')


if __name__ == '__main__':
    unittest.main()
