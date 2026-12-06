import functools
import http.server
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'client'),str(ROOT/'hub'),str(ROOT/'shared')]
import app
import store
import agent_studio as S
import agent_local as L
import agent_memory as M
import agent_knowledge as K
import teamagent as A
import teamctl as C


class AgentExchangeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        for key,value in [('STORAGE',self.tmp.name),('DB_PATH',str(Path(self.tmp.name)/'hub.sqlite3')),('_ready',False)]:
            p=patch.object(store,key,value);p.start();self.addCleanup(p.stop)
        self.web=app.app.test_client()
        self.ids={}
        for token,role in [('owner','admin'),('worker','member'),('other','member')]:
            self.ids[token]=store.run('INSERT INTO members(name,role,token,created_at) VALUES(?,?,?,?)',(token,role,token,time.time()))

    def get(self,path,who='worker'):return self.web.get(path,headers={'Authorization':'Bearer '+who})
    def post(self,path,data,who='worker'):return self.web.post(path,json=data,headers={'Authorization':'Bearer '+who})

    def test_node_owner_message_receipt_and_nonce(self):
        node='a'*32
        self.assertEqual(self.post('/api/agents/heartbeat',{'node_id':node,'children':[]}).status_code,200)
        self.assertEqual(self.post('/api/agents/heartbeat',{'node_id':node},'other').status_code,403)
        d={'recipient':self.ids['worker'],'text':'测试交接','topic':'handoff','nonce':'once','recipient_node':node}
        first=self.post('/api/agents/messages',d,'owner').json['id']
        self.assertEqual(first,self.post('/api/agents/messages',d,'owner').json['id'])
        self.assertEqual(self.get('/api/agents/messages').json['messages'],[])
        self.assertEqual(self.get('/api/agents/messages?node='+node).json['messages'][0]['id'],first)
        self.assertEqual(self.get('/api/agents/messages?node='+node,'other').json['messages'],[])
        d.update(node_id=node,nonce='spoof')
        self.assertEqual(self.post('/api/agents/messages',d,'owner').status_code,403)
        self.assertNotIn('token',self.get('/api/agents').json['members'][0])

    def test_experience_review_redaction_feedback_and_task_permission(self):
        item=dict(title='布局修正',problem='overflow',solution='API_KEY=sk_12345678901234 wrap grid',validation='测试样例390px',limits='仅适用此布局',tags=['UI'])
        ident=self.post('/api/agents/experiences',item).json['id']
        row=self.get('/api/agents/experiences').json['experiences'][0]
        self.assertEqual(row['status'],'pending');self.assertNotIn('12345678901234',row['solution'])
        self.assertEqual(self.post(f'/api/agents/experiences/{ident}/review',{'status':'active'}).status_code,403)
        self.assertEqual(self.post(f'/api/agents/experiences/{ident}/review',{'status':'active'},'owner').status_code,200)
        for _ in range(2):self.assertEqual(self.post(f'/api/agents/experiences/{ident}/feedback',{'outcome':'helpful'}).status_code,200)
        self.assertEqual(self.get('/api/agents/experiences').json['experiences'][0]['helpful'],1)
        self.post(f'/api/agents/experiences/{ident}/feedback',{'outcome':'failed'})
        self.assertEqual(self.get('/api/agents/experiences').json['experiences'][0]['helpful'],0)
        task=store.run('INSERT INTO tasks(title,assignee) VALUES(?,?)',('other task',self.ids['other']))
        self.assertEqual(self.post('/api/agents/experiences',dict(item,source_task=task)).status_code,403)

    def test_team_isolation_and_invalid_payloads(self):
        self.post('/api/agents/experiences',dict(title='legacy',problem='p',solution='s',validation='v',limits='l'))
        self.assertEqual(self.web.post('/api/accounts/register',json={'agree': True, 'username':'studio-test','name':'tester','password':'test-long-pass'}).status_code,200)
        r=self.web.post('/api/accounts/teams',json={'name':'isolated studio'}).json
        headers={'Authorization':'Bearer '+r['token']}
        self.assertEqual(self.web.get('/api/agents/experiences',headers=headers).json['experiences'],[])
        self.assertEqual(self.web.get('/api/agents/messages',headers=headers).json['messages'],[])
        for path,data in [('/api/agents/messages',{'recipient':None}),('/api/agents/heartbeat',{'node_id':'wrong'}),('/api/agents/experiences',[]),('/api/agents/experiences',{'title':'a'*30000})]:
            self.assertEqual(self.post(path,data).status_code,400)
        self.assertEqual(self.web.get('/api/agents').status_code,401)


class StudioTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.home=self.root/'home';self.home.mkdir();self.team=self.root/'team';self.team.mkdir()
        self.cfg={'hub':'http://127.0.0.1:9','token':'team-secret-value','dir':str(self.team)}
        (self.home/'config.json').write_text(json.dumps(self.cfg))
        for obj,key,value in [(C,'HOME',str(self.home)),(C,'CFG',str(self.home/'config.json')),(A,'ACFG',str(self.home/'agent.json'))]:
            p=patch.object(obj,key,value);p.start();self.addCleanup(p.stop)
        A.save_acfg(dict(A.DEFAULTS,llm_base='http://127.0.0.1:9/v1',llm_key='model-secret-value',custom_setting='preserve-me'))
        self.studio=S.Studio(self.home)

    def test_personal_task_executes_locally_saves_and_emits_child_events(self):
        p=self.studio.projects.create('Personal',str(self.root/'personal'))
        ident=self.studio.projects.add_task(p,'处理文字','生成测试文本','result.txt含hello')
        observed=[];agent=L.PersonalAgent({'max_steps':3},lambda _:None,self.studio.projects,ident,observer=observed.append)
        with patch.object(A,'llm_chat',return_value=(json.dumps({'write':[{'path':'result.txt','content':'hello'}],'done':True}),'stop')),patch.object(C,'call') as cloud,patch.object(A,'hub') as hub:
            agent.execute();cloud.assert_not_called();hub.assert_not_called()
        self.assertEqual(self.studio.projects.task(ident)['status'],'done')
        self.assertEqual((self.root/'personal/result.txt').read_text(),'hello')
        self.assertTrue(list((self.root/'personal/.teamhub/snapshots').glob('*.zip')))
        self.assertEqual(agent.children[ident]['status'],'done')
        self.assertTrue(all(e['child_id']==agent.children[ident]['id'] for e in observed))

    def test_project_isolation_and_no_implicit_execution(self):
        with self.assertRaises(ValueError):self.studio.projects.create('bad',str(self.team/'personal'))
        with self.assertRaises(ValueError):self.studio.projects.create('bad','')
        p=self.studio.projects.create('A',str(self.root/'personal'))
        with self.assertRaises(ValueError):self.studio.projects.create('B',str(self.root/'personal/child'))
        ident=self.studio.projects.add_task(p,'目标','说明','验收')
        self.assertEqual(self.studio.projects.task(ident)['status'],'queued');self.assertFalse(self.studio.agents)
        with self.assertRaises(ValueError):self.studio.save_settings({'directory':str(self.root/'personal')})

    def test_parallel_children_have_unique_parentage_and_log_context(self):
        observed=[];agent=A.Agent({},lambda _:None,observer=observed.append);barrier=threading.Barrier(2)
        def work(cfg,task,arch):
            barrier.wait(timeout=5);agent.log('task '+str(task['id']));agent.emit('progress',status='done',progress=100)
        with patch.object(agent,'work',side_effect=work):
            threads=[threading.Thread(target=agent._guard,args=({'dir':str(self.team)},{'id':n,'title':'T'+str(n)},'')) for n in (1,2)]
            for t in threads:t.start()
            for t in threads:t.join(8)
        logs=[e for e in observed if e['kind']=='log']
        self.assertEqual(len({e['child_id'] for e in logs}),2)
        self.assertTrue(all(e['parent_id']==agent.parent_id and e['text']=='task '+str(e['task_id']) for e in logs))

    def test_personal_model_probe_uses_trial_fields_without_saving_or_forwarding_old_key(self):
        draft = {'scope': 'personal', 'llm_base': 'https://models.example.invalid/v1', 'model': 'trial'}
        with patch.object(A, 'test_connection', return_value='连接正常') as probe:
            with self.assertRaisesRegex(ValueError, '填写此次测试使用的密钥'):
                self.studio.action('test-model', draft)
            probe.assert_not_called()
            self.assertEqual(self.studio.action('test-model', {**draft, 'llm_key': 'synthetic-new-key'})['message'], '连接正常')
            self.assertEqual(probe.call_args.args[0]['llm_key'], 'synthetic-new-key')
            self.assertEqual(probe.call_args.args[0]['model'], 'trial')
            self.assertEqual(self.studio.acfg['llm_key'], 'model-secret-value')
            probe.side_effect = RuntimeError('synthetic-new-key')
            with self.assertRaisesRegex(ValueError, '^模型连接失败') as error:
                self.studio.action('test-model', {**draft, 'llm_key': 'synthetic-new-key'})
            self.assertNotIn('synthetic-new-key', str(error.exception))

    def test_settings_preserve_secrets_and_unknown_fields(self):
        self.studio.save_settings({'model':'new-model','llm_key':'','token':'','parallel':2})
        self.assertEqual(A.load_acfg()['llm_key'],'model-secret-value')
        self.assertEqual(A.load_acfg()['custom_setting'],'preserve-me')
        self.assertEqual(C.load()['token'],'team-secret-value')
        output=json.dumps(self.studio.state())
        self.assertNotIn('model-secret-value',output);self.assertNotIn('team-secret-value',output)

    def test_token_logout_stops_team_and_preserves_personal_workspace(self):
        project = self.studio.projects.create('Personal', str(self.root/'personal'))
        agent = A.Agent({}, lambda _:None)
        thread = threading.Thread(target=agent.stop.wait, daemon=True)
        self.studio.team = self.studio.agents[agent.parent_id] = agent
        self.studio.threads[agent.parent_id] = thread
        (self.home/'studio-resume.json').write_text('{}')
        (self.team/'keep.txt').write_text('local changes')
        thread.start()
        self.studio.action('account/logout', {})
        self.assertFalse(thread.is_alive())
        self.assertFalse(self.studio.state()['settings']['token_saved'])
        self.assertEqual(C.load(), {'hub': self.cfg['hub']})
        self.assertEqual((self.team/'keep.txt').read_text(), 'local changes')
        self.assertEqual(self.studio.projects.list()[0]['id'], project)
        self.assertEqual(A.load_acfg()['llm_key'], 'model-secret-value')
        self.assertFalse((self.home/'studio-resume.json').exists())
        self.studio.projects.create('Offline', str(self.root/'offline'))

    def test_pending_command_is_single_use_and_can_be_refused(self):
        self.studio.acfg['confirm_commands'] = True
        agent = self.studio.make_agent('team')
        self.studio.threads[agent.parent_id] = threading.Thread()
        task = {'id': 5, 'title': 'verify'}
        settled = []
        for approved in (False, True):
            thread = threading.Thread(target=lambda: settled.append(agent.command_allowed(
                self.cfg, task, 'python -m unittest')), daemon=True)
            thread.start()
            for _ in range(100):
                pending = self.studio.state()['approvals']
                if pending:
                    break
                time.sleep(.01)
            self.assertEqual(pending[0]['command'], 'python -m unittest')
            self.studio.action('commands/decide', {'id': pending[0]['id'], 'approved': approved})
            thread.join(2)
            self.assertFalse(thread.is_alive())
            with self.assertRaises(ValueError):
                self.studio.action('commands/decide', {'id': pending[0]['id'], 'approved': True})
        self.assertEqual(settled, [False, True])

    def test_personal_resume_uses_only_its_saved_trace(self):
        project = self.studio.projects.create('Personal', str(self.root/'personal'))
        ident = self.studio.projects.add_task(project, '生成文本', '测试', '有结果')
        self.studio.projects.update(ident, 'paused', 35, '等待继续')
        self.studio.memory.checkpoint('personal', {'id': ident}, [{'method': 'review token=abc'}], True)
        self.studio.memory.checkpoint('team', {'id': ident}, [{'method': 'private team information'}])
        agent = L.PersonalAgent({}, lambda _:None, self.studio.projects, ident)
        with patch.object(agent, 'work') as work:
            agent.execute()
        task = work.call_args.args[1]
        self.assertEqual(task['last_note'], '等待继续')
        self.assertEqual(task['_resume_trace'][0]['method'], 'review token=[已隐藏]')

    def test_workspace_recovers_a_token_with_no_directory(self):
        missing = {k: self.cfg[k] for k in ('hub', 'token')}
        C.save(missing)
        self.studio.remember_workspace(dict(self.cfg, team_root=str(self.team)))
        restored = S.Studio(self.home)
        self.assertEqual(C.load()['dir'], str(self.team))
        self.assertEqual(restored.state()['settings']['workspace_error'], '')

        C.save(dict(missing, token='another-team'))
        restored = S.Studio(self.home)
        generated = Path(C.load()['dir'])
        self.assertTrue(generated.is_dir())
        self.assertTrue(generated.is_relative_to(self.home / 'team-workspaces'))
        pid = 'a' * 32
        with patch.object(restored, 'remote', return_value={'projects': [{'id': pid}]}):
            restored.action('team/project/select', {'project_id': pid})
        self.assertEqual(C.load()['project_id'], pid)
        self.assertEqual(C.load()['team_root'], str(generated))
        self.assertTrue(Path(C.load()['dir']).is_dir())

    def test_saving_first_directory_creates_valid_workspace(self):
        C.save({'hub': self.cfg['hub'], 'token': self.cfg['token']})
        directory = self.root / 'custom-workspace'
        self.studio.save_settings({'directory': str(directory)})
        self.assertEqual(C.load()['dir'], str(directory))
        self.assertTrue(directory.is_dir())

    def test_auth_screen_pauses_desktop_reminder_until_return(self):
        self.studio.reminder_proc = object()
        with patch.object(self.studio, 'stop_reminder') as stop, patch.object(self.studio, 'start_reminder') as start:
            self.studio.action('reminder/auth', {'open': True})
            self.studio.action('reminder/auth', {'open': True})
            stop.assert_called_once()
            start.assert_not_called()
            self.studio.action('reminder/auth', {'open': False})
            start.assert_called_once()
            self.assertFalse(self.studio.auth_open)

    def test_account_lifecycle_matches_web_team_membership(self):
        from werkzeug.serving import make_server, WSGIRequestHandler

        class Quiet(WSGIRequestHandler):
            def log_request(self, *args, **kwargs):
                pass

        storage = self.root / 'hub'
        storage.mkdir()
        for field, value in [('STORAGE', str(storage)), ('DB_PATH', str(storage/'hub.sqlite3')), ('_ready', False), ('_tenant_ready', set())]:
            p = patch.object(store, field, value)
            p.start()
            self.addCleanup(p.stop)
        server = make_server('127.0.0.1', 0, app.app, threaded=True, request_handler=Quiet)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        p = patch.object(S.Studio, 'start_reminder')
        p.start()
        self.addCleanup(p.stop)
        origin = f'http://127.0.0.1:{server.server_port}'
        login = {'hub': origin + '/app', 'username': 'local-tester', 'name': 'Local Tester', 'password': 'studio-test-pass', 'agree': '1'}
        self.assertFalse(self.studio.account_workspace('register', login)['teams'])
        self.assertNotIn('token', C.load())
        first = self.studio.account_workspace('create', {'name': 'First'})['team_id']
        first_cfg = C.load()
        self.assertEqual(first_cfg['account_team'], first)
        self.assertTrue(Path(first_cfg['dir']).is_dir())
        self.assertNotIn(login['password'], self.studio.account_cookies.read_text(encoding='utf-8'))
        restarted = S.Studio(self.home)
        self.assertTrue(restarted.state()['settings']['account_session'])
        self.assertEqual(restarted.account_workspace('teams', {})['teams'][0]['id'], first)
        second = restarted.account_workspace('create', {'name': 'Second'})['team_id']
        self.assertNotEqual(C.load()['dir'], first_cfg['dir'])
        restarted.account_workspace('enter', {'team_id': first})
        self.assertEqual(C.load()['dir'], first_cfg['dir'])
        restarted.account_workspace('leave', {})
        self.assertNotIn('token', C.load())
        self.assertEqual({t['id'] for t in restarted.account_workspace('teams', {})['teams']}, {first, second})
        restarted.account_workspace('logout', {})
        self.assertFalse(restarted.account_cookies.exists())
        with self.assertRaisesRegex(ValueError, '账号或密码错误'):
            restarted.account_workspace('login', dict(login, password='incorrect'))
        self.assertEqual(len(restarted.account_workspace('login', login)['teams']), 2)
        with self.assertRaises(ValueError):
            restarted.account_workspace('token', {'hub': origin, 'token': 'invalid'})
        self.assertTrue(restarted.state()['settings']['account_session'])
        restarted.account_workspace('token', {'hub': origin, 'token': first_cfg['token']})
        self.assertFalse(restarted.state()['settings']['account_session'])
        self.assertEqual(C.load()['dir'], first_cfg['dir'])
        self.assertNotIn('account_team', C.load())

    def test_busy_update_defers_all_replacement(self):
        agent=A.Agent({},lambda _:None);agent.running[1]='busy';self.studio.agents[agent.parent_id]=agent
        self.studio.team=agent
        with patch.object(C,'call',return_value={'files':{n:'new-version' for n in C.CLIENT_FILES}}),patch.object(C,'selfupdate') as update:
            self.studio.check_update();update.assert_not_called()
        self.assertTrue(self.studio.update_pending);self.assertTrue(agent.update_pending)

    def test_local_http_requires_session_host_origin_and_hides_secrets(self):
        server=http.server.ThreadingHTTPServer(('127.0.0.1',0),S.Handler);server.studio=self.studio;self.studio.server=server
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        url='http://127.0.0.1:'+str(server.server_port)
        def request(path,headers=None,data=None):
            try:
                with urllib.request.urlopen(urllib.request.Request(url+path,headers=headers or {},data=data),timeout=5) as r:return r.status,r.read()
            except urllib.error.HTTPError as e:return e.code,e.read()
        self.assertEqual(request('/api/state')[0],403)
        hdr={'Authorization':'Bearer '+self.studio.token}
        code,body=request('/api/state',hdr);self.assertEqual(code,200);self.assertNotIn(b'model-secret-value',body)
        self.assertEqual(request('/api/state',dict(hdr,Origin='https://evil.example'))[0],403)
        self.assertEqual(request('/api/state',dict(hdr,Host='evil.example'))[0],403)
        self.assertEqual(request('/config.json')[0],404)
        self.assertEqual(request('/api/settings',dict(hdr,**{'Content-Type':'application/json'}),b'[]')[0],400)
        self.assertEqual(request('/')[0],200)

    def test_design_sources_retrieved_and_context_bounded(self):
        text=K.context({'title':'dashboard','detail':'collaboration'},self.team)
        self.assertIn('hierarchy-rhythm-review',text);self.assertIn('WORKFLOW.md',text)
        self.assertLess(len(text),20000);self.assertTrue(K.status()['ready'])
        with self.assertRaises(ValueError):self.studio.memory.add(dict(title='t',problem='p',solution='s',validation='v',limits='l',tags='wrong'))

    def test_local_experience_persists_deduplicates_and_recalls(self):
        value=dict(title='responsive layout',problem='grid overflow',solution='minmax(0,1fr)',validation='390px preview passed',limits='CSS grid only',tags=['responsive'],source='personal:1')
        item=self.studio.memory.add(value)
        self.assertEqual(self.studio.memory.add(value)['id'],item['id'])
        self.assertEqual(len(self.studio.memory.list()),1)
        self.assertEqual(self.studio.memory.recall('responsive grid')[0]['id'],item['id'])

    def test_team_agent_receives_device_mail_with_own_identity(self):
        agent=self.studio.make_agent('team')
        with patch.object(A,'hub',return_value={'ok':True}) as cloud:
            agent.call(self.cfg,'/api/agents/messages')
            self.assertEqual(cloud.call_args.args[1],'/api/agents/messages?node='+self.studio.node_id)
            agent.call(self.cfg,'/api/agents/messages',dict(recipient=2,text='hello'))
            self.assertEqual(cloud.call_args.args[2]['node_id'],self.studio.node_id)

    @unittest.skipUnless(os.environ.get('TEAMHUB_MCP_TESTS')=='1','opt-in actual MCP server')
    def test_real_mcp_navigate_click_type_and_snapshot(self):
        import agent_browser as B
        (self.root/'index.html').write_text('<h1>MCP test</h1><button onclick="this.innerText=\'Clicked\'">Try action</button><label>Name<input></label>')
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self,*args):pass
        srv=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Quiet,directory=str(self.root)))
        threading.Thread(target=srv.serve_forever,daemon=True).start();self.addCleanup(srv.server_close);self.addCleanup(srv.shutdown)
        b=B.BrowserSession(self.root,threading.Event());self.addCleanup(b.close)
        snapshot=b.perform({'url':'http://127.0.0.1:'+str(srv.server_port)})
        target=re.search(r'button "Try action".*?\[ref=(.*?)\]',snapshot).group(1)
        text=b.perform({'steps':[{'action':'click','target':target}]})
        self.assertIn('Clicked',text)
        snapshot=b.perform({'steps':[{'action':'snapshot'}]})
        target=re.search(r'textbox "Name".*?\[ref=(.*?)\]',snapshot).group(1)
        b.perform({'steps':[{'action':'type','target':target,'text':'Test User'},{'action':'press','key':'Tab'}]})
        with self.assertRaises(ValueError):b.perform({'url':'https://example.com/'})

if __name__=='__main__':unittest.main()
