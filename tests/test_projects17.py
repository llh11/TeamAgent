"""Real SQLite/API checks for team identity and project execution boundaries."""
import base64
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'hub'),str(ROOT/'client'),str(ROOT/'shared')]
import app,store,projects,jobs,recovery,agent_exchange,teamagent as A,teamctl as C

class Projects17(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        for obj,key,val in [(store,'STORAGE',self.tmp.name),(store,'DB_PATH',str(Path(self.tmp.name)/'hub.sqlite3')),(store,'_ready',False),(store,'_tenant_ready',set())]:
            p=patch.object(obj,key,val);p.start();self.addCleanup(p.stop)
        p=patch.dict(app.app.config,TESTING=True);p.start();self.addCleanup(p.stop)
        self.c=app.app.test_client()
        self.owner=self.member('owner','admin','a');self.admin=self.member('admin','admin','b');self.worker=self.member('worker','member','c')
        store.set_cfg('project_name','original');store.set_cfg('team_name','team')
        self.pid=self.req('/api/projects',{'name':'second','instructions':'deliver api first'})['project_id']
    def member(self,name,role,token):
        return store.run('INSERT INTO members(name,role,token,created_at) VALUES(?,?,?,?)',(name,role,token,time.time()))
    def req(self,path,body=None,token='a',pid='default',status=200):
        r=self.c.open(path,method='GET' if body is None else 'POST',json=body,headers={'Authorization':'Bearer '+token,'X-Project-ID':pid,'X-Agent-Node':'n-'+token})
        self.assertEqual(r.status_code,status,(path,r.status_code,r.json));return r.json
    def task(self,owner=None,status='todo'):
        return store.run('INSERT INTO tasks(title,assignee,status,created_at,owns) VALUES(?,?,?,?,?)',('work',owner or self.worker,status,time.time(),'["src/"]'))
    def ping(self,token='c',pid='default',accepting=True):
        return self.req('/api/agent/ping',{'mode':'executor','node':'n-'+token,'accepting':accepting},token,pid)
    def test_project_work_isolation_and_shared_identity_money(self):
        self.task();store.run("INSERT INTO messages(kind,text) VALUES('chat','old')")
        store.run('UPDATE members SET spent_cny=7 WHERE id=?',(self.worker,))
        with store.project_scope(self.pid):
            self.assertEqual(store.rows('SELECT * FROM tasks'),[])
            self.assertEqual(self.task(),1)
            self.assertEqual(store.row('SELECT spent_cny FROM members WHERE id=?',(self.worker,))['spent_cny'],7)
            store.run('UPDATE members SET spent_cny=9 WHERE id=?',(self.worker,))
            store.run("INSERT INTO usage(member_id,cost) VALUES(?,2)",(self.worker,))
        self.assertEqual(store.row('SELECT spent_cny FROM members WHERE id=?',(self.worker,))['spent_cny'],9)
        self.assertEqual(store.row('SELECT SUM(cost) n FROM usage')['n'],2)
        self.req('/api/chat',{'text':'new project'},pid=self.pid)
        chat=self.req('/api/chat',pid=self.pid)['messages'];self.assertEqual([m['text'] for m in chat],['new project'])
        self.req('/api/repo/push',{'files':[{'path':'src/a.py','content_b64':base64.b64encode(b'new').decode()}]},pid=self.pid)
        self.assertEqual(store.rows('SELECT * FROM files'),[])
        self.assertEqual(store.row('SELECT text FROM messages')['text'],'old')
        self.assertEqual(self.req('/api/overview',pid=self.pid)['me']['id'],self.owner)
        self.assertEqual(store.project_id(),'default')
    def test_cross_team_and_spoof_headers_are_rejected(self):
        self.req('/api/projects',pid='f'*32,status=404)
        self.req('/api/projects',pid='../bad',status=400)
        self.req('/api/projects',pid=self.pid,token='fake',status=401)
        other='e'*32;os.makedirs(Path(self.tmp.name)/'teams'/other)
        with store.team_scope(other):
            token='tm_'+other+'_'+'d'*32
            self.member('other','admin',token)
        self.req('/api/projects',pid=self.pid,token=token,status=404)
    def test_pausing_fences_work_and_owner_admin_permissions(self):
        self.task();self.ping()
        self.req('/api/projects/'+self.pid,{'state':'paused'})
        self.req('/api/admin/plan',{},pid=self.pid,status=409)
        self.req('/api/repo/push',{},pid=self.pid,status=409)
        self.req('/api/projects',{'name':'forbidden'},token='c',status=403)
        self.req('/api/admin/members',{'name':'escalate','role':'admin'},token='b',status=403)
        self.req('/api/team/members/'+str(self.admin),{'name':'admin','role':'member'},token='b',status=400)
        self.req('/api/team/members/'+str(self.owner),{'name':'owner','role':'admin'},token='b',status=403)
        self.req('/api/agents/control',{'member_id':self.owner,'paused':True},token='c',status=403)
        self.req('/api/agents/control',{'paused':True},token='c')
        self.assertTrue(self.req('/api/tasks/ready',token='c')['paused'])
        self.req('/api/tasks/1/start',{},token='c',status=409)
        self.req('/api/agents/control',{'paused':False},token='c')
        self.req('/api/tasks/1/start',{},token='c')
    def test_single_executor_recovers_overlapping_offline_work(self):
        t1=self.task(self.admin,'doing');t2=self.task(self.owner,'doing')
        self.ping()
        self.assertEqual({t['assignee'] for t in store.rows('SELECT assignee FROM tasks')},{self.worker})
        self.assertEqual({t['id'] for t in self.req('/api/tasks/ready',token='c')['tasks']},{t1,t2})
    def test_priority_recommendation_and_context_in_background_job(self):
        with store.project_scope(self.pid):self.task()
        self.req('/api/projects/'+self.pid,{'priority':1})
        self.assertEqual(self.req('/api/projects/next',token='c')['project_id'],self.pid)
        self.req('/api/agents/control',{'paused':True},token='c',pid=self.pid)
        self.assertIsNone(self.req('/api/projects/next',token='c')['project_id'])
        with store.project_scope(self.pid):
            jid=jobs.start('fixture',lambda:dict(project=store.project_id(),team=store.team_id()))
        for _ in range(100):
            with store.project_scope(self.pid):r=store.row('SELECT * FROM jobs WHERE id=?',(jid,))
            if r['state']!='running':break
            time.sleep(.01)
        self.assertEqual(json.loads(r['result'])['project'],self.pid)
        self.assertEqual(store.rows('SELECT * FROM jobs'),[])
    def test_mail_latest_runtime_origin_idempotence_and_autonomous_reply(self):
        self.ping('b');self.ping('c')
        for i in range(105):
            self.req('/api/agents/messages',{'recipient':self.worker,'node_id':'n-b','origin':'agent','topic':'answer','text':str(i),'nonce':str(i)},token='b')
        rows=self.req('/api/agents/messages?node=n-c',token='c')['messages']
        self.assertEqual((len(rows),rows[0]['text'],rows[-1]['text']),(100,'5','104'))
        q=self.req('/api/agents/messages',{'recipient':self.worker,'node_id':'n-b','origin':'agent','text':'what is the API?','nonce':'q'},token='b')['id']
        agent=A.Agent({},lambda _:None);agent.node_id='n-c'
        def call(cfg,path,body=None):return self.req(path,body,token='c')
        cfg={'hub':'http://fixture','token':'c','dir':self.tmp.name}
        with patch.object(C,'HOME',self.tmp.name),patch.object(agent,'call',side_effect=call),patch.object(A,'llm_chat',return_value=('{"reply":"API is pending verification"}','stop')) as model:
            agent.coordinate(cfg);agent.coordinate(cfg);self.assertEqual(model.call_count,1)
        reply=self.req('/api/agents/messages?node=n-b',token='b')['messages'][-1]
        self.assertEqual((reply['topic'],reply['origin'],reply['recipient_node']),('answer','agent','n-b'))
        self.assertEqual(store.row('SELECT COUNT(*) n FROM agent_mail WHERE nonce=?',('auto-answer-'+str(q),))['n'],1)
        with store.project_scope(self.pid):
            with agent_exchange.db() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM agent_mail').fetchone()[0],0)
    def test_children_do_not_leak_between_project_views(self):
        self.req('/api/agents/heartbeat',{'node_id':'a'*32,'children':[{'task_id':1,'title':'private task'}]},pid=self.pid)
        self.assertEqual(self.req('/api/agents')['nodes'][0]['children'],[])
        self.assertEqual(len(self.req('/api/agents',pid=self.pid)['nodes'][0]['children']),1)
    def test_idle_auto_selection_stops_old_lease_and_saves_new_directory(self):
        cfg={'hub':'http://fixture','token':'c','dir':str(Path(self.tmp.name)/'work'),'project_auto':True}
        agent=A.Agent({'poll':3},lambda _:None);seen=[]
        def call(cfg,path,body=None):
            if path=='/api/projects/next':return {'ok':True,'project_id':self.pid}
            if path=='/api/tasks/ready':agent.stop.set();return {'ok':True,'tasks':[]}
            return {'ok':True}
        with patch.object(C,'load',return_value=cfg),patch.object(C,'save') as save,patch.object(agent,'call',side_effect=call),patch.object(agent,'coordinate'),patch.object(agent,'check_update'),patch.object(agent,'executor_ping',side_effect=lambda c,a:seen.append((c.get('project_id'),a))):
            agent.loop()
        self.assertEqual(save.call_args[0][0]['project_id'],self.pid)
        self.assertNotEqual(save.call_args[0][0]['dir'],cfg['dir'])
        self.assertIn(('default',False),seen);self.assertIn((self.pid,True),seen)

    def test_local_project_directories_are_distinct_and_default_preserved(self):
        cfg={'hub':'http://test','token':'a','dir':str(Path(self.tmp.name)/'team')}
        p=C.project_config(cfg,self.pid);d=C.project_config(p,'default')
        self.assertEqual(d['dir'],cfg['dir']);self.assertNotEqual(p['dir'],cfg['dir'])
        q=C.project_config(dict(p,token='b'),self.pid);self.assertNotEqual(p['dir'],q['dir'])

if __name__=='__main__':unittest.main()
