import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT / 'shared'), str(ROOT / 'client')]
import app
import decision_hub
import humans
import member_mcp
import planner
import store


class HumanAiFusionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for p in [
            patch.object(store, 'STORAGE', self.tmp.name),
            patch.object(store, 'DB_PATH', os.path.join(self.tmp.name, 'hub.sqlite3')),
            patch.object(store, '_ready', False),
            patch.object(store, '_tenant_ready', set()),
            patch.dict(app.app.config, TESTING=True),
        ]:
            p.start()
            self.addCleanup(p.stop)
        self.c = app.app.test_client()
        self.admin = self.member('队长', 'admin', 'tok_admin', skills='系统架构、后端', ai_experience='Claude Code 分步重构', ai_endpoint='TeamAgent Studio')
        self.alice = self.member('小张', 'member', 'tok_alice', skills='医疗影像、Python', ai_experience='Cursor 边界审查、Prompt 拆解', ai_endpoint='WorkBuddy + 小豆语音提醒')
        self.bob = self.member('小李', 'member', 'tok_bob', skills='前端界面、交互设计', ai_experience='AI 视觉走查', ai_endpoint='Claude Code (MCP)')
        self.h = lambda tok: {'Authorization': 'Bearer ' + tok}
        self.online(self.admin)
        self.online(self.alice)
        self.online(self.bob)

    def member(self, name, role, token, skills='', ai_experience='', ai_endpoint=''):
        mid = store.run('INSERT INTO members(name,role,token,skills,created_at) VALUES(?,?,?,?,?)',
                        (name, role, token, skills, time.time()))
        store.run('UPDATE members SET ai_experience=?, ai_endpoint=? WHERE id=?', (ai_experience, ai_endpoint, mid))
        return mid

    def online(self, mid):
        now = time.time()
        store.run('INSERT OR REPLACE INTO presence(member_id,seen) VALUES(?,?)', (mid, now))
        store.run('INSERT OR REPLACE INTO agent_runtime VALUES(?,?,?,?,?)', (mid, 'node1', now, 1, 'ready'))
        store.run('INSERT OR REPLACE INTO executor_sessions VALUES(?,?,?)', (mid, 'node1', 'run1'))

    def test_profile_and_overview_expose_expertise_and_endpoint(self):
        r = self.c.post('/api/me/profile', headers=self.h('tok_alice'), json={
            'skills': '医疗影像、临床质控、Python',
            'ai_experience': '擅长用 Cursor 做边界单测与 AI 产出复核',
            'ai_endpoint': 'WorkBuddy + 小豆语音提醒',
        })
        self.assertEqual(r.status_code, 200)
        ov = self.c.get('/api/overview', headers=self.h('tok_alice')).get_json()['overview']
        me = next(m for m in ov['members'] if m['id'] == self.alice)
        self.assertIn('临床质控', me['skills'])
        self.assertIn('边界单测', me['ai_experience'])
        self.assertEqual(me['ai_endpoint'], 'WorkBuddy + 小豆语音提醒')

    def test_scoring_and_humans_suggest_use_ai_experience(self):
        ms = humans.members()
        best, _, reason = humans.suggest('Cursor 边界审查清单整理', '结合临床医疗影像经验复核', ms=ms, load={})
        self.assertEqual(best, self.alice)
        self.assertIn('AI 经验', reason)

        load = {m['id']: 0.0 for m in ms}
        task = {'title': '医疗影像接口与 Cursor 边界审查', 'detail': 'Python 后端校验'}
        chosen = min(ms, key=lambda m: decision_hub.score_assignee(m, task, load))
        self.assertEqual(chosen['id'], self.alice)
        self.assertIn('WorkBuddy', decision_hub.explain_match(chosen, task))

    def test_owner_confirm_gate_guidance_decline_and_reminders(self):
        # Enable owner pre-confirmation gate via admin settings
        s = self.c.post('/api/admin/settings', headers=self.h('tok_admin'), json={'require_owner_confirm': True})
        self.assertEqual(s.status_code, 200)

        ms = store.rows("SELECT id,name,skills,COALESCE(ai_experience,'') AS ai_experience,COALESCE(ai_endpoint,'') AS ai_endpoint FROM members")
        plan = {
            'project_name': '人机融合示范项目',
            'architecture': '分层架构',
            'tasks': [
                {'key': 't1', 'title': '医疗影像脱敏服务', 'detail': '实现脱敏接口', 'assignee': '小张',
                 'assign_reason': '匹配小张的医疗影像领域经验与 Cursor 边界审查经验',
                 'owns': ['backend/imaging/'], 'accept': 'pytest 通过', 'est_min': 30, 'deps': []},
                {'key': 't2', 'title': '临床质控报表导出', 'detail': '导出报表', 'assignee': '小张',
                 'owns': ['backend/report/'], 'accept': '导出成功', 'est_min': 25, 'deps': []},
                {'key': 't3', 'title': '交互原型与前端页面', 'detail': '实现主页面', 'assignee': '小李',
                 'owns': ['web/'], 'accept': '页面可访问', 'est_min': 30, 'deps': []},
            ],
        }
        planner.apply_plan(plan, ms)

        # Before confirmation, local executor cannot claim pending tasks
        ready_before = self.c.get('/api/tasks/ready', headers=self.h('tok_alice')).get_json()
        self.assertEqual(ready_before['tasks'], [])

        ov = self.c.get('/api/overview', headers=self.h('tok_alice')).get_json()['overview']
        self.assertTrue(ov['require_owner_confirm'])
        self.assertEqual(ov['pending_confirm'], 3)
        t1 = next(t for t in ov['tasks'] if t['title'] == '医疗影像脱敏服务')
        t2 = next(t for t in ov['tasks'] if t['title'] == '临床质控报表导出')
        self.assertEqual(t1['confirm_state'], 'pending')
        self.assertIn('医疗影像', t1['assign_reason'])

        # Edge-port reminder feed reports pending confirmations with voice_text
        rem = self.c.get('/api/me/reminders', headers=self.h('tok_alice')).get_json()
        self.assertEqual(len(rem['pending_confirmations']), 2)
        self.assertIn('2 项任务待确认分工', rem['voice_text'])
        self.assertEqual(rem['endpoint'], 'WorkBuddy + 小豆语音提醒')

        # Attempting to start before confirmation is rejected
        st_fail = self.c.post(f"/api/tasks/{t1['id']}/start", headers=self.h('tok_alice'), json={})
        self.assertEqual(st_fail.status_code, 409)

        # Owner confirms t1 with domain + AI experience guidance
        cf = self.c.post(f"/api/tasks/{t1['id']}/confirm", headers=self.h('tok_alice'), json={
            'owner_guidance': 'DICOM 脱敏字段严禁改名；先用模拟病例跑通边界单测再提交。'
        })
        self.assertEqual(cf.status_code, 200)
        self.assertEqual(cf.get_json()['task']['confirm_state'], 'adjusted')

        # Now t1 is ready for local AI execution and carries owner_guidance
        ready_after = self.c.get('/api/tasks/ready', headers=self.h('tok_alice')).get_json()
        self.assertEqual([t['id'] for t in ready_after['tasks']], [t1['id']])
        self.assertIn('DICOM', ready_after['tasks'][0]['owner_guidance'])

        # Owner declines t2 and gets a recommended alternate
        dec = self.c.post(f"/api/tasks/{t2['id']}/decline", headers=self.h('tok_alice'), json={
            'reason': '前端报表样式较多，建议交给前端负责人'
        })
        self.assertEqual(dec.status_code, 200)
        self.assertEqual(dec.get_json()['confirm_state'], 'declined')
        self.assertIsNotNone(dec.get_json()['recommended'])

        # Batch confirm Bob's pending task
        bm = self.c.post('/api/tasks/confirm-mine', headers=self.h('tok_bob'), json={})
        self.assertEqual(bm.status_code, 200)
        self.assertEqual(bm.get_json()['confirmed'], 1)

    def test_mcp_tools_registered(self):
        for tool in ('confirm_task', 'decline_task', 'my_reminders', 'update_my_profile'):
            self.assertIn(tool, member_mcp.TOOLS)


if __name__ == '__main__':
    unittest.main()
