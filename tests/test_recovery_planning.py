import base64
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'hub'), str(ROOT/'shared'), str(ROOT/'client')]
import app
import dispatch
import jobs
import llm
import planner
import recovery
import store
import teamagent


class RecoveryPlanningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for p in [patch.object(store,'STORAGE',self.tmp.name), patch.object(store,'DB_PATH',os.path.join(self.tmp.name,'hub.sqlite3')), patch.object(store,'_ready',False), patch.dict(app.app.config,TESTING=True)]:
            p.start(); self.addCleanup(p.stop)
        self.c = app.app.test_client()
        self.admin = self.member('管理员','admin','a')
        self.old = self.member('原成员','member','b')
        self.new = self.member('接手人','member','c')
        self.h = lambda token: {'Authorization':'Bearer '+token}
        self.now = time.time()
        self.online(self.new)

    def member(self,name,role,token):
        return store.run('INSERT INTO members(name,role,token,created_at) VALUES(?,?,?,?)',(name,role,token,time.time()))

    def online(self,mid,age=0):
        store.run('INSERT OR REPLACE INTO presence(member_id,seen) VALUES(?,?)',(mid,time.time()-age))
        store.run('INSERT OR REPLACE INTO agent_runtime VALUES(?,?,?,?,?)',(mid,'test',time.time()-age,1,'ready'))

    def task(self,status='doing',owner=None,age=400):
        return store.run("INSERT INTO tasks(title,assignee,status,progress,owns,created_at,started_at,assignment_locked) VALUES(?,?,?,?,?,?,?,1)", ('测试',owner or self.old,status,65,'["src/"]',self.now-age,self.now-age))

    def test_blocked_event_immediately_hands_off_and_fences_old_owner(self):
        tid = self.task(); self.online(self.old)
        store.run("INSERT INTO files(path,task_id,content) VALUES('src/main.py',?,?)",(tid,b'kept'))
        r=self.c.post(f'/api/tasks/{tid}/progress',json={'status':'blocked','note':'测试失败'},headers=self.h('b'))
        self.assertEqual(r.status_code,200)
        t=store.row('SELECT * FROM tasks WHERE id=?',(tid,))
        self.assertEqual((t['assignee'],t['status'],t['progress'],t['owns']),(self.new,'todo',65,'["src/"]'))
        self.assertEqual(store.row('SELECT content FROM files')['content'],b'kept')
        for path,body in [(f'/api/tasks/{tid}/start',{}),(f'/api/tasks/{tid}/progress',{'status':'done'}),('/api/repo/push',{'task_id':tid,'files':[{'path':'src/main.py','content_b64':base64.b64encode(b'bad').decode()}]}),('/api/logs',{'task_id':tid,'text':'stale log'})]:
            self.assertEqual(self.c.post(path,json=body,headers=self.h('b')).status_code,403,path)
        ready=self.c.get('/api/tasks/ready',headers=self.h('c')).json['tasks']
        self.assertIn(tid,[t['id'] for t in ready])

    def test_offline_threshold_and_online_stall(self):
        tid=self.task(age=10);self.online(self.old,59)
        self.assertFalse(recovery.run_once(force=True)['moves'])
        self.online(self.old,61)
        self.assertEqual(recovery.run_once(force=True)['moves'][0]['to'],self.new)
        store.run('DELETE FROM tasks')
        tid=self.task(age=181);self.online(self.old)
        self.assertEqual(recovery.run_once(force=True)['moves'][0]['task'],tid)

    def test_wait_is_deduplicated_and_does_not_delay_new_candidate(self):
        tid=self.task();self.online(self.old)
        store.run('DELETE FROM presence WHERE member_id=?',(self.new,))
        store.run('DELETE FROM agent_runtime WHERE member_id=?',(self.new,))
        self.assertTrue(recovery.run_once(force=True)['waiting'])
        recovery.run_once(force=True)
        self.assertEqual(store.row("SELECT COUNT(*) n FROM events WHERE kind='dispatch_wait'")['n'],1)
        self.online(self.new)
        self.assertTrue(recovery.run_once(force=True)['moves'])

    def test_no_pingpong_and_progress_resets_failed_owner_history(self):
        tid=self.task('blocked');self.online(self.old)
        recovery.run_once(force=True)
        # A second blockage must decide immediately, but may not bounce to a failed owner.
        self.c.post(f'/api/tasks/{tid}/progress',json={'status':'blocked'},headers=self.h('c'))
        self.assertEqual(store.row('SELECT assignee FROM tasks')['assignee'],self.new)
        self.assertIn('暂无',store.row('SELECT recovery_note FROM tasks')['recovery_note'])
        store.run("UPDATE tasks SET blocked_at=? WHERE id=?", (time.time() - 60, tid))
        self.c.post(f'/api/tasks/{tid}/progress',json={'status':'doing','progress':70},headers=self.h('c'))
        self.assertEqual(store.row('SELECT recovery_tried FROM tasks')['recovery_tried'],'[]')

    def test_manual_permissions_offline_target_and_same_owner_retry(self):
        tid=self.task()
        self.assertEqual(self.c.post(f'/api/tasks/{tid}/reassign',json={},headers=self.h('b')).status_code,403)
        r=self.c.post(f'/api/tasks/{tid}/reassign',json={'assignee':self.admin,'note':'人工接手'},headers=self.h('a'))
        self.assertEqual(r.status_code,400,r.json)
        self.online(self.admin)
        r=self.c.post(f'/api/tasks/{tid}/reassign',json={'assignee':self.admin,'note':'人工接手'},headers=self.h('a'))
        self.assertEqual(r.status_code,200,r.json)
        self.assertEqual(store.row('SELECT assignee FROM tasks')['assignee'],self.admin)
        self.assertEqual(self.c.post(f'/api/tasks/{tid}/reassign',json={'assignee':self.admin},headers=self.h('a')).status_code,200)
        self.assertEqual(self.c.post(f'/api/tasks/{tid}/start',json={},headers=self.h('b')).status_code,403)

    def test_running_directory_conflict_and_finished_tasks_are_not_moved(self):
        tid=self.task('blocked')
        self.online(self.admin)
        store.run('UPDATE tasks SET recovery_tried=? WHERE id=?',(json.dumps([self.admin]),tid))
        self.task('doing',owner=self.admin,age=10)
        result=recovery.run_once(force=True)
        self.assertFalse(result['moves']);self.assertTrue(result['waiting'])
        store.run("UPDATE tasks SET status='done' WHERE id=?",(tid,))
        self.assertEqual(self.c.post(f'/api/tasks/{tid}/reassign',json={},headers=self.h('a')).status_code,400)

    def test_team_scopes_are_isolated(self):
        tid=self.task('blocked')
        team='f'*32
        os.makedirs(Path(self.tmp.name)/'teams'/team)
        with store.team_scope(team):
            self.assertEqual(recovery.run_once(force=True)['moves'],[])
        self.assertEqual(store.row('SELECT assignee FROM tasks WHERE id=?',(tid,))['assignee'],self.old)

    def test_balance_does_not_report_a_failed_compare_and_swap(self):
        tid=self.task()
        mv=[{'task':tid,'title':'测试','from':self.old,'to':self.new,'reason':'均衡'}]
        dispatch._apply(mv,{},'test')
        self.assertEqual(mv,[])
        self.assertFalse(store.row("SELECT id FROM events WHERE kind='dispatch'"))

    def plan(self):
        return json.dumps({'tasks':[{'key':'k1','title':'规划任务','assignee':'接手人','owns':['new/']}]},ensure_ascii=False)

    def test_overview_distinguishes_device_presence_accepting_and_existing_leases(self):
        running, pending = self.task(owner=self.new), self.task(status='todo', owner=self.new)
        store.run("UPDATE agent_runtime SET accepting=0,state='draining' WHERE member_id=?", (self.new,))
        store.run("INSERT INTO executor_sessions VALUES(?,?,?)", (self.new, 'test', 'continuing-run'))
        store.run("INSERT INTO task_leases VALUES(?,?,?,?)", (running, self.new, 'test', 'continuing-run'))

        def view():
            overview = self.c.get('/api/overview', headers=self.h('a')).json['overview']
            return {task['id']: task for task in overview['tasks']}, next(m for m in overview['members'] if m['id'] == self.new)

        tasks, agent = view()
        self.assertTrue(agent['device_online'])
        self.assertFalse(agent['online'])
        self.assertNotIn('execution_wait', tasks[running])
        self.assertEqual(tasks[pending]['execution_wait'], '等待有人打开电脑端来执行')
        store.run('DELETE FROM agent_runtime WHERE member_id=?', (self.new,))
        self.assertEqual(view()[0][running]['execution_wait'], '等待有人打开电脑端来执行')
        store.run("INSERT INTO events(ts,task_id,kind,payload) VALUES(?,?,'a2a_claim',?)",
                  (time.time(), running, json.dumps({'run': 'continuing-run'})))
        self.assertNotIn('execution_wait', view()[0][running])

    def test_first_goal_and_planning_job_are_saved_together_and_replay_is_safe(self):
        path = '/api/admin/plan'
        self.assertTrue(self.c.post(path, json={}, headers=self.h('a')).json['goal_required'])
        goal = {'goal': '面向同学的二手交易查询工具', 'request_id': str(uuid4())}
        self.assertEqual(self.c.post(path, json=goal, headers=self.h('b')).status_code, 403)
        self.assertEqual(self.c.post(path, json={**goal, 'goal': '  '}, headers=self.h('a')).status_code, 400)
        self.assertFalse(store.rows('SELECT id FROM jobs'))
        self.assertFalse(store.conf()['brief'])

        def complete(jid, fn):
            self.assertEqual(store.conf()['brief'], goal['goal'])
            result = fn()
            store.run("UPDATE jobs SET state='done',result=? WHERE id=?", (json.dumps(result), jid))
            return jid

        with patch.object(jobs, 'run_existing', side_effect=complete) as run, patch.object(planner, '_chat_reporting', return_value=self.plan()):
            first = self.c.post(path, json=goal, headers=self.h('a')).json
            self.assertTrue(first['goal_saved'])
            replay = self.c.post(path, json=goal, headers=self.h('a')).json
            self.assertEqual(replay['job_id'], first['job_id'])
            self.assertTrue(replay['existing'])
            self.assertEqual(run.call_count, 1)
            self.assertEqual(len(store.rows("SELECT id FROM jobs WHERE kind='plan'")), 1)
            self.assertEqual(store.row('SELECT title FROM tasks')['title'], '规划任务')
            self.assertEqual(self.c.post(path, json={**goal, 'request_id': str(uuid4())}, headers=self.h('a')).status_code, 409)

    def test_retry_empty_then_valid_and_two_failures_leave_existing(self):
        tid=self.task()
        with patch.object(planner,'_chat_reporting',side_effect=[llm.IncompleteResponse('只有思考'),self.plan()]) as m:
            self.assertEqual(planner.request_plan([])['tasks'][0]['title'],'规划任务')
            self.assertEqual(m.call_count,2)
        with patch.object(planner,'_chat_reporting',side_effect=llm.IncompleteResponse('长度耗尽')) as m:
            with self.assertRaisesRegex(ValueError,'两次'):
                planner.do_plan()
            self.assertEqual(m.call_count,2)
        self.assertEqual(store.row('SELECT id FROM tasks')['id'],tid)

    def test_stream_finish_and_reasoning_only_are_detected(self):
        for delta,finish in [({'reasoning_content':'thinking'},'stop'),({'content':'{"tasks":['},'length')]:
            data=('data: '+json.dumps({'choices':[{'delta':delta,'finish_reason':finish}]})+'\n\ndata: [DONE]\n').encode()
            with self.assertRaises(llm.IncompleteResponse):
                llm._read_stream(io.BytesIO(data),time.time()+10)

    def test_concurrent_planner_claim_uses_same_job(self):
        ids=[]
        with patch.object(jobs,'run_existing',side_effect=lambda jid,*args:jid) as run:
            def claim(): ids.append(jobs.start_planning('plan',lambda:None)[0])
            ts=[threading.Thread(target=claim) for _ in range(5)]
            for t in ts:t.start()
            for t in ts:t.join()
            self.assertEqual(len(set(ids)),1);self.assertEqual(run.call_count,1)

    def test_replan_preserves_progress_and_file_ownership(self):
        tid=self.task('todo')
        planner.apply_plan({'tasks':[{'key':'n1','title':'新任务','assignee':'接手人'}]},[{'id':self.new,'name':'接手人'}])
        self.assertEqual(store.row('SELECT progress,owns FROM tasks WHERE id=?',(tid,)),{'progress':65,'owns':'["src/"]'})

    def test_client_stops_when_start_is_rejected_or_assignment_changes(self):
        agent=teamagent.Agent({},lambda _:None)
        task={'id':1,'title':'任务','assignee':2,'owns':['src/']}
        with patch.object(teamagent,'hub',return_value={'ok':False}),patch.object(teamagent,'llm_chat') as model:
            agent.work({},task,'');model.assert_not_called()
        agent._task_owners={1:2};agent.pending_done[1]=['done',0]
        with patch.object(teamagent,'hub',return_value={'ok':True,'task':{'assignee':3,'status':'doing'}}):
            self.assertFalse(agent.still_assigned({},1))
            self.assertNotIn(1,agent.pending_done)


if __name__ == '__main__': unittest.main()
