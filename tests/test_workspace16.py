"""Executor liveness, local team boundary, and cross-workspace learning regressions."""
from collections import Counter
from io import BytesIO
import json
from pathlib import Path
from queue import Queue
import sys
import tempfile
from threading import Event, Thread
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'client'),str(ROOT/'hub'),str(ROOT/'shared')]
import app,store,recovery,dispatch,planner,chat_actions
import agent_studio as S
import agent_memory as M
import teamagent as A
import teamctl as C


class ExecutorTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        for obj,key,value in [(store,'STORAGE',self.tmp.name),(store,'DB_PATH',str(Path(self.tmp.name)/'hub.sqlite3')),(store,'_ready',False)]:
            p=patch.object(obj,key,value);p.start();self.addCleanup(p.stop)
        self.c=app.app.test_client()
        self.a=store.run("INSERT INTO members(name,token,role) VALUES('owner','owner','admin')")
        self.b=store.run("INSERT INTO members(name,token) VALUES('device','device')")
        self.cmid=store.run("INSERT INTO members(name,token) VALUES('executor','executor')")

    def ping(self,token,**kw):
        return self.c.post('/api/agent/ping',json=kw,headers={'Authorization':'Bearer '+token})

    def task(self):
        return store.run("INSERT INTO tasks(title,assignee,status,progress,created_at,owns) VALUES('work',?,'doing',40,?,'[\"src/\"]')",(self.b,time.time()-300))

    def test_device_daemon_cli_and_browser_do_not_make_executor_available(self):
        for mode in ('studio','daemon','cli'):
            self.ping('device',mode=mode,accepting=True)
        self.c.get('/api/overview',headers={'Authorization':'Bearer device'})
        roster=self.c.get('/api/overview',headers={'Authorization':'Bearer owner'}).json['overview']['members']
        member=next(m for m in roster if m['id']==self.b)
        self.assertTrue(member['device_online']);self.assertFalse(member['online'])
        self.assertFalse(dispatch._snapshot()[3][1]['online'])

    def test_stop_immediately_reassigns_to_active_executor_and_fences_owner(self):
        self.ping('device',mode='executor',accepting=True,node='machine-b')
        self.ping('executor',mode='executor',accepting=True,node='machine-c')
        tid=self.task()
        self.ping('device',mode='executor',accepting=False,node='machine-b')
        row=store.row('SELECT * FROM tasks WHERE id=?',(tid,))
        self.assertEqual((row['assignee'],row['progress'],row['status']),(self.cmid,40,'todo'))
        self.assertEqual(self.c.post(f'/api/tasks/{tid}/start',json={},headers={'Authorization':'Bearer device'}).status_code,403)
        self.ping('device',mode='studio')
        self.assertFalse(store.executor_status()[self.b]['online'])

    def test_expired_and_multiple_devices(self):
        self.ping('device',mode='executor',accepting=True,node='a')
        self.ping('device',mode='executor',accepting=True,node='b')
        self.ping('device',mode='executor',accepting=False,node='a')
        self.assertTrue(store.executor_status()[self.b]['online'])
        store.run('UPDATE agent_runtime SET seen=? WHERE node=?',(time.time()-61,'b'))
        self.assertFalse(store.executor_status()[self.b]['online'])

    def test_no_executor_means_wait_and_no_ai_or_manual_assignment_to_device(self):
        self.ping('device',mode='studio');tid=self.task()
        self.assertFalse(recovery.run_once(force=True)['moves'])
        with self.assertRaisesRegex(ValueError,'Agent'):
            recovery.run_once(task_id=tid,target=self.b,actor_id=self.a)
        with self.assertRaisesRegex(ValueError,'Agent'):
            chat_actions.apply_assignments(self.a,f'把 #{tid} 交给 device',[{'task_id':tid,'member_id':self.b}])
        result=planner.apply_plan({'tasks':[{'key':'new','title':'new','assignee':'device','owns':['new/']}]},store.rows('SELECT * FROM members'),replan=True)
        self.assertEqual(result['tasks'],1)
        self.assertEqual(store.row("SELECT assignee FROM tasks WHERE title='new'")['assignee'],self.b)   # 按规划分给本人，不因为没开电脑端就改派
        self.ping('executor',mode='executor',accepting=True,node='ready')
        self.assertEqual(store.row("SELECT assignee FROM tasks WHERE title='new'")['assignee'],self.cmid)


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.home=self.root/'home';self.home.mkdir();self.cfg={'hub':'http://127.0.0.1:9','token':'team-secret','dir':str(self.root/'team')}
        (self.home/'config.json').write_text(json.dumps(self.cfg))
        for obj,key,value in [(C,'HOME',str(self.home)),(C,'CFG',str(self.home/'config.json')),(A,'ACFG',str(self.home/'agent.json'))]:
            p=patch.object(obj,key,value);p.start();self.addCleanup(p.stop)
        self.s=S.Studio(self.home)

    def _http_ok(self, payload):
        class _Resp(BytesIO):
            headers = {'Content-Type': 'application/json'}
        return _Resp(payload if isinstance(payload, bytes) else json.dumps(payload).encode())

    def studio_http(self):
        server = S.ThreadingHTTPServer(('127.0.0.1', 0), S.Handler)
        server.studio = self.s
        Thread(target=server.serve_forever, kwargs={'poll_interval': .02}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def request(path, body=None, project=None):
            headers = {
                'Authorization': 'Bearer ' + self.s.token,
                'X-Team-Context': self.s.team_context,
            }
            if project is not None:
                headers['X-Studio-Project'] = project
            if body is not None:
                headers['Content-Type'] = 'application/json'
            req = Request(f'http://127.0.0.1:{server.server_port}/api/{path}',
                          data=json.dumps(body).encode() if body is not None else None, headers=headers)
            try:
                with urlopen(req, timeout=5) as response:
                    return response.status, json.load(response)
            except HTTPError as exc:
                with exc:
                    return exc.code, json.load(exc)
        return request

    def test_project_task_pages_are_isolated_and_legacy_state_still_works(self):
        request = self.studio_http()
        alpha = self.s.projects.create('Alpha', str(self.root/'alpha'))
        beta = self.s.projects.create('Beta', str(self.root/'beta'))
        original = self.s.projects.add_task(alpha, 'Original', 'Details', 'Acceptance')
        for i in range(151):
            self.s.projects.add_task(beta, f'Beta {i}', 'Details', 'Acceptance')

        _, legacy = request('state')
        self.assertEqual(len(legacy['tasks']), 150)
        _, alpha_state = request(f'state?project={alpha}&task_limit=50')
        self.assertEqual([t['id'] for t in alpha_state['tasks']], [original])
        self.assertEqual(alpha_state['tasks_total'], 1)
        _, beta_last = request(f'state?project={beta}&task_limit=50&task_offset=150')
        self.assertEqual(beta_last['tasks_total'], 151)
        self.assertEqual(beta_last['tasks_offset'], 150)
        self.assertEqual([t['title'] for t in beta_last['tasks']], ['Beta 0'])

    def test_workspace_write_rejects_stale_ui_and_pins_an_accepted_request(self):
        request = self.studio_http()
        next_project = 'b' * 32
        action = self.s.action

        def update_config(project):
            C.save(dict(self.cfg, project_id=project))

        def request_started(path, body):
            update_config(next_project)
            return action(path, body)

        with patch.object(C, 'call', return_value={'ok': True}) as cloud:
            update_config(next_project)
            status, response = request('team/chat', {'text': 'Message for the previous project'}, project='default')
            self.assertEqual((status, response['code']), (409, 'workspace_changed'))
            cloud.assert_not_called()

            update_config('default')
            with patch.object(self.s, 'action', side_effect=request_started):
                self.assertEqual(request('team/chat', {'text': 'Message for the displayed project'}, project='default')[0], 200)
            self.assertEqual(cloud.call_args.kwargs['cfg']['project_id'], 'default')
            self.assertEqual(self.s.cfg()['project_id'], next_project)

    def test_manual_team_refresh_fetches_current_data_even_with_warm_cache(self):
        request = self.studio_http()
        project_name = 'Original'

        def remote(path, body=None, *, cfg=None):
            if path == '/api/overview':
                return {'overview': {'project': project_name}, 'me': {'id': 1}, 'project_id': 'default'}
            return {'ok': True}

        with patch.object(self.s, 'remote', side_effect=remote):
            _, before = request('team')
            project_name = 'Updated'
            _, cached = request('team')
            _, refreshed = request('team?fresh=1')
        self.assertEqual(before['overview']['project'], 'Original')
        self.assertEqual(cached['overview']['project'], 'Original')
        self.assertEqual(refreshed['overview']['project'], 'Updated')

    def test_personal_model_probe_uses_unsaved_form_and_reuses_key_for_saved_origin(self):
        request = self.studio_http()
        self.s.acfg.update(llm_base='http://personal.example/v1', model='saved', llm_key='saved-personal-key')
        C.save(dict(self.cfg, account_team='team', relay_url='http://relay.example/v1', relay_key='relay-key'))
        with patch.object(S.A, 'test_connection', return_value='connected') as probe:
            status, result = request('test-model', {
                'scope': 'personal', 'llm_base': 'http://personal.example/compatible/v1', 'model': 'edited', 'llm_key': '',
            })
        self.assertEqual((status, result['scope']), (200, 'personal'))
        self.assertEqual(probe.call_args.args[0]['llm_base'], 'http://personal.example/compatible/v1')
        self.assertEqual(probe.call_args.args[0]['model'], 'edited')
        self.assertEqual(probe.call_args.args[0]['llm_key'], 'saved-personal-key')
        self.assertEqual(self.s.acfg['model'], 'saved')

    def test_team_cache_is_local_offline_and_credential_partitioned(self):
        def remote(path,body=None,*,cfg=None):
            if path=='/api/overview':return {'overview':{'project':'original'},'me':{'id':1,'role':'admin'}}
            return {'ok':True,'messages':[],'events':[],'files':[]}
        with patch.object(self.s,'remote',side_effect=remote):
            self.assertFalse(self.s.team_snapshot(force=True)['offline'])
        self.s.team_cache=None
        with patch.object(self.s,'remote',side_effect=ValueError('offline')):
            self.assertTrue(self.s.team_snapshot(force=True)['offline'])
        self.s.team_cache = None
        with patch.object(self.s, 'remote', side_effect=S.TeamSignInRequired('invalid token')):
            with self.assertRaises(S.TeamSignInRequired):
                self.s.team_snapshot(force=True)
        with patch.object(self.s,'remote',side_effect=ValueError('offline')):
            self.cfg['token']='different-team';C.save(self.cfg)
            with self.assertRaises(ValueError):self.s.team_snapshot(force=True)
        self.assertNotIn('team-secret',''.join(p.read_text() for p in self.home.glob('team-cache-*')))

    def test_workbench_and_reminder_recover_from_transient_team_read_errors(self):
        seen=Counter()
        def open_request(req,timeout):
            path=urlsplit(req.full_url).path
            seen[path]+=1
            if seen[path]==1 and path in ('/api/overview','/api/me/todo'):
                raise HTTPError(req.full_url,503,'Gateway unavailable',{},BytesIO())
            if seen[path]==2 and path=='/api/me/todo':
                raise ConnectionResetError('Interrupted response')
            if path=='/api/notifications':   # 第 11 步：提醒窗同时读未读提醒；这里没有提醒
                return self._http_ok({'ok':True,'items':[],'unread':0})
            return self._http_ok({'ok':True,'overview':{'project':'original'},'me':{'id':1},
                                  'items':[{'key':'todo'}],'counts':{'total':1}})
        reminder=S.ReminderWindow.__new__(S.ReminderWindow)
        reminder.parent=None
        reminder.queue=Queue()
        reminder.kick=Event()
        reminder.quit=Event()
        reminder.alpha=.9
        reminder.unread=0
        reminder.state={}
        with (
            patch.object(C.urllib.request,'urlopen',side_effect=open_request),
            patch.object(C.time,'sleep'),
            patch.object(reminder.kick,'wait',side_effect=lambda _:reminder.quit.set()),
        ):
            self.assertFalse(self.s.team_snapshot()['offline'])
            reminder.worker()
        self.assertEqual(seen['/api/overview'],2)
        self.assertEqual(seen['/api/me/todo'],3)
        self.assertEqual(reminder.queue.get_nowait()[:4],('data',[{'key':'todo'}],{'total':1},''))
        self.assertTrue(reminder.queue.empty())

    def test_team_auth_error_and_write_are_not_replayed(self):
        def rejected(req,timeout):
            status=401 if req.get_method()=='GET' else 503
            raise HTTPError(req.full_url,status,'Rejected',{},BytesIO(b'{"ok":false,"error":"invalid token"}'))
        with patch.object(C.urllib.request,'urlopen',side_effect=rejected) as opener:
            with self.assertRaisesRegex(S.TeamSignInRequired,'invalid token'):
                self.s.remote('/api/team')
            self.assertEqual(opener.call_count,1)
            with self.assertRaisesRegex(ValueError,'团队服务暂时无法连接'):
                self.s.remote('/api/chat',{'text':'once'})
            self.assertEqual(opener.call_count,2)

    def test_legacy_hub_config_reaches_current_host_and_reuses_working_copy(self):
        old=dict(self.cfg, hub='http://199.7.140.33:8024')
        project='1'*32
        existing=C.project_config(old,project)
        new=dict(existing,hub=C.current_server_url(old['hub']))
        self.assertEqual(C.project_config(new,project)['dir'],existing['dir'])
        with patch.object(C.urllib.request,'urlopen',side_effect=lambda *a,**kw: self._http_ok(b'{"ok":true}')) as opener:
            self.assertTrue(C.call('/api/overview',cfg=old)['ok'])
        self.assertEqual(opener.call_args.args[0].full_url,'https://www.teamagents.top/api/overview')
        self.assertEqual(C.current_server_url('http://example.test/199.7.140.33:8025'),'http://example.test/199.7.140.33:8025')

    def test_fixed_team_actions_do_not_create_arbitrary_proxy(self):
        with patch.object(self.s,'remote',return_value={'ok':True}) as call:
            self.s.action('team/chat',{'text':'hello','ask_ai':True,'path':'http://attacker'})
            self.assertEqual(call.call_args.args,('/api/chat',{'text':'hello','ask_ai':True}))
            with self.assertRaises(ValueError):self.s.action('proxy',{'path':'/api/admin/settings'})

    def test_automatic_learning_and_skills_reuse_both_scopes_and_redaction(self):
        memory=self.s.memory
        trace=[{'method':'验证Python文本处理','checks':['$ python check.py\nexit=0\nAPI_KEY=sk_12345678901234'],'notes':[]}]
        item=memory.capture('personal-run',{'id':1,'title':'Python文本处理'},trace,'done',True)
        self.assertTrue(item)
        found=memory.recall('团队 Python 文本处理')
        self.assertEqual({x['kind'] for x in found},{'skill','experience'})
        self.assertTrue(all('12345678901234' not in json.dumps(x) for x in found))
        self.assertTrue(all(x['source'].startswith('personal:') for x in found))
        memory.capture('failure',{'id':2,'title':'失败任务'},[{'method':'排错','checks':['exit=1\nfailed'],'notes':[]}],'blocked',False)
        self.assertFalse(any(x['kind']=='skill' and 'failure' in x['source'] for x in memory.list()))
        with memory.db() as db:
            self.assertEqual(db.execute("SELECT status FROM learning_runs WHERE id='failure'").fetchone()[0],'blocked')

    def test_shared_skill_import_revocation_and_team_namespace(self):
        item=dict(id=1,title='layout',kind='skill',problem='grid',solution='minmax',validation='one run',limits='recheck',status='active')
        self.s.import_shared([item]);self.assertEqual(self.s.memory.list()[0]['kind'],'skill')
        self.s.memory.sync_shared([dict(item,title='other')],'other-team')
        self.s.import_shared([dict(item,status='quarantined')])
        self.assertEqual([x['title'] for x in self.s.memory.list()],['other'])

    def test_update_resume_is_single_use_and_bound_to_team(self):
        from types import SimpleNamespace
        import threading
        self.s.team=SimpleNamespace(stop=threading.Event(),parent_id='team-test')
        self.s.threads['team-test']=SimpleNamespace(is_alive=lambda:True)
        self.s.request_restart()
        with patch.object(self.s,'start_team') as start:
            self.s.resume_update();self.s.resume_update();start.assert_called_once()
        self.s.request_restart();self.cfg['token']='other-team';C.save(self.cfg)
        with patch.object(self.s,'start_team') as start:
            self.s.resume_update();start.assert_not_called()


if __name__=='__main__':unittest.main()
