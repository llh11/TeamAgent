"""Evidence gates, transactional imports and actual local executor integration."""
import copy
import hashlib
import json
from pathlib import Path
import platform
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'client'),str(ROOT/'hub'),str(ROOT/'shared')]
from shared.forge_engine import Forge, digest, check_evidence
import forge_runtime as R
import teamagent as A, teamctl as C, agent_local as L
import app,store

STRATEGY=dict(title='依赖修复',when='Python import module 依赖缺失',preconditions='核对项目依赖与平台',
 steps=['读取依赖声明','安装已声明依赖后运行测试'],validation='运行 unittest 并检查退出码',limits='仅当前环境验证',intent='repair',platform=platform.system())

def evidence(run='one',exit=0):
 return dict(run_id=run,task='依赖修复',status='done',outcome='checks_passed' if exit==0 else 'failed',
  checks=[dict(command='python -m unittest',exit=exit,output_sha256='a'*64,excerpt='ok' if exit==0 else 'failed')],
  environment=platform.system(),artifacts='[]',duration=1.,model_calls=1)

class ForgeCore(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
  self.f=Forge(self.root/'forge.sqlite3','p')
 def active(self):
  aid=self.f.record(STRATEGY,evidence());self.f.record(STRATEGY,evidence('two'));return aid
 def test_gate_distinct_runs_and_failed_retention(self):
  aid=self.f.record(STRATEGY,evidence());self.assertEqual(self.f.assets()[0]['state'],'candidate')
  self.f.record(STRATEGY,evidence());self.assertEqual(len(self.f.assets()[0]['evidence']),1)
  self.f.record(STRATEGY,evidence('two'));self.assertEqual(self.f.assets()[0]['state'],'active')
  self.f.record(STRATEGY,evidence('three',1));self.f.record(STRATEGY,evidence('four',1))
  a=self.f.assets()[0];self.assertEqual(a['state'],'quarantined');self.assertEqual(a['gate']['failed_runs'],2)
  self.assertEqual(len(a['evidence']),4);self.assertTrue(self.f.audit()['ok'])
 def test_fabricated_status_and_conflicting_run_rejected(self):
  for fields in [dict(checks=[]),dict(status='blocked'),dict(checks=[dict(command='test',exit=1)])]:
   with self.assertRaises(ValueError):check_evidence(dict(evidence(),**fields))
  self.f.record(STRATEGY,evidence())
  with self.assertRaises(ValueError):self.f.record(STRATEGY,evidence(exit=1))
 def test_import_tampering_atomicity_and_review(self):
  aid=self.active();bundle=self.f.bundle(aid);dest=Forge(self.root/'reported.sqlite3','q',reported=True)
  dest.ingest(bundle);self.assertEqual(dest.assets()[0]['state'],'candidate');dest.review(aid,'active','admin')
  tampered=copy.deepcopy(bundle);tampered['evidence'][0]['task']='tampered'
  with self.assertRaises(ValueError):dest.ingest(tampered)
  # A valid first run followed by a conflicting existing run must import nothing.
  conflict=copy.deepcopy(bundle);conflict['evidence'][0]['run_id']='new-run';conflict['evidence'][1]['task']='changed'
  conflict['bundle_id']=digest({k:v for k,v in conflict.items() if k!='bundle_id'})
  before=dest.snapshot()
  with self.assertRaises(ValueError):dest.ingest(conflict)
  self.assertEqual(dest.snapshot(),before)
  with self.assertRaises(ValueError):self.f.ingest(bundle)
 def test_scope_platform_policy_selection_and_quarantine(self):
  aid=self.active();self.assertEqual(Forge(self.f.path,'other').assets(),[])
  self.assertFalse(self.f.select('依赖','OtherOS'))
  self.assertTrue(self.f.select('module',platform.system(),'use-one'))
  self.f.finish_reuse('use-one','failed');self.f.finish_reuse('use-one','checks_passed')
  self.f.select('module',platform.system(),'use-two');self.f.finish_reuse('use-two','failed')
  self.assertEqual(self.f.assets()[0]['state'],'quarantined');self.assertFalse(self.f.select('module'))
  self.f.configure({'enabled':False});self.assertFalse(self.f.select('module'))
 def test_audit_detects_changed_event(self):
  self.active()
  with self.f.db() as c:c.execute("UPDATE forge_events SET body='{}' WHERE seq=1")
  self.assertFalse(self.f.audit()['ok'])
 def test_runtime_budget_records_only_included_context(self):
  cfg={'_personal':True,'dir':str(self.root)};f=R.engine(self.root,cfg)
  giant=dict(STRATEGY,preconditions='依赖'*290,limits='边界'*290,steps=['测试'*195]*6)
  f.record(giant,evidence());f.record(giant,evidence('two'));f.configure({'context_chars':1000})
  agent=A.Agent({},lambda _:None)
  text=R.begin(agent,self.root,cfg,{'title':'依赖'},'budget')
  self.assertNotIn('依赖修复',text);self.assertEqual(f.snapshot()['counts']['reuse'],0)
 def test_later_writes_cannot_reuse_stale_checks_and_personal_never_uploads(self):
  cfg={'_personal':True,'dir':str(self.root)};agent=A.Agent({},lambda _:None)
  trace=[dict(observed_checks=evidence()['checks'],forge=STRATEGY),dict(written=['a.py'])]
  (self.root/'a.py').write_text('x=1')
  with patch.object(agent,'call') as network:R.finish(agent,self.root,cfg,{'id':1,'title':'依赖'},'run',trace,'done');network.assert_not_called()
  e=R.engine(self.root,cfg).assets()[0]['evidence'][0];self.assertEqual(e['outcome'],'incomplete')
  self.assertIn(hashlib.sha256(b'x=1').hexdigest(),e['artifacts'])
 def test_network_and_library_feedback_follow_selected_context(self):
  cfg={'hub':'https://qa.invalid','token':'qa','dir':str(self.root)};agent=A.Agent({},lambda _:None)
  f=R.engine(self.root,cfg);f.configure({'auto_share':False})
  matches=[dict(id=c*64,strategy=STRATEGY,source=source) for c,source in [('a','network'),('b','team_library'),('c','team')]]
  with patch.object(agent,'call',return_value={'matches':matches}) as remote:
   context=R.begin(agent,self.root,cfg,{'title':'依赖'},'d'*32)
   self.assertIn('a'*64,context);self.assertEqual(agent._context.forge_network_refs,['a'*64])
   R.finish(agent,self.root,cfg,{'id':3,'title':'依赖'},'d'*32,[dict(observed_checks=evidence()['checks'])],'done')
   posts={c.args[1]:c.args[2] for c in remote.call_args_list if len(c.args)==3}
   self.assertEqual(posts['/api/engine/network/feedback']['strategies'],['a'*64])
   self.assertEqual(set(posts['/api/engine/feedback']['strategies']),{'b'*64,'c'*64})
   self.assertEqual(posts['/api/engine/network/feedback']['outcome'],'checks_passed')
  f.configure({'context_chars':1000})
  with patch.object(agent,'call',return_value={'matches':[dict(matches[0],padding='x'*2000)]}) as remote:
   R.begin(agent,self.root,cfg,{'title':'依赖'},'e'*32)
   self.assertEqual(agent._context.forge_network_refs,[])
   R.finish(agent,self.root,cfg,{'id':3,'title':'依赖'},'e'*32,[dict(observed_checks=evidence()['checks'])],'done')
   self.assertFalse(any(c.args[1]=='/api/engine/network/feedback' for c in remote.call_args_list))
 def test_candidate_requires_explicit_adoption_and_new_actual_checks(self):
  cfg={'_personal':True,'dir':str(self.root)};f=R.engine(self.root,cfg)
  aid=f.record(STRATEGY,evidence());agent=A.Agent({},lambda _:None)
  context=R.begin(agent,self.root,cfg,{'title':'依赖'},'second')
  self.assertIn('validation_candidates',context);self.assertIn(aid,agent._context.forge_candidates)
  R.finish(agent,self.root,cfg,{'id':2,'title':'依赖'},'second',[dict(observed_checks=evidence()['checks'],forge={'strategy_id':aid})],'done')
  self.assertEqual(f.assets()[0]['state'],'active');self.assertEqual(len(f.assets()[0]['evidence']),2)
 def test_rejected_later_check_is_incomplete(self):
  cfg={'_personal':True,'dir':str(self.root)};agent=A.Agent({},lambda _:None)
  R.finish(agent,self.root,cfg,{'id':2,'title':'依赖'},'later',[dict(observed_checks=evidence()['checks'],forge=STRATEGY),dict(checks_attempted=True,checks_complete=False)],'done')
  self.assertEqual(R.engine(self.root,cfg).assets()[0]['evidence'][0]['outcome'],'incomplete')
 def test_actual_personal_executor_collects_command_and_hash(self):
  home=self.root/'home';home.mkdir();work=self.root/'work';work.mkdir()
  projects=L.Projects(home);pid=projects.create('真实命令验收',str(work));tid=projects.add_task(pid,'实现 Python 文件',detail='写入 answer.py 并自测',accept='命令退出码为0')
  agent=L.PersonalAgent(dict(A.DEFAULTS,allow_run=True,max_steps=3),lambda _:None,projects,tid)
  act=dict(say='实现并检查',write=[dict(path='answer.py',content='answer=42\n')],run=['python -c "assert 6*7==42"'],forge=STRATEGY,done=True)
  with patch.object(C,'HOME',str(home)),patch.object(A,'llm_chat',return_value=(json.dumps(act,ensure_ascii=False),'stop')):
   agent.execute()
  a=R.engine(home,{'_personal':True,'dir':str(work)}).assets()[0]
  self.assertEqual(a['evidence'][0]['outcome'],'checks_passed');self.assertEqual(a['evidence'][0]['checks'][0]['exit'],0)
  self.assertIn(hashlib.sha256((work/'answer.py').read_bytes()).hexdigest(),a['evidence'][0]['artifacts'])

class ForgeAPI(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);root=Path(self.tmp.name)
  for obj,key,val in [(store,'STORAGE',str(root)),(store,'DB_PATH',str(root/'hub.sqlite3')),(store,'_ready',False),(store,'_tenant_ready',set())]:
   p=patch.object(obj,key,val);p.start();self.addCleanup(p.stop)
  p=patch.dict(app.app.config,TESTING=True);p.start();self.addCleanup(p.stop)
  self.c=app.app.test_client()
  for name,role in [('owner','admin'),('member','member')]:store.run('INSERT INTO members(name,role,token) VALUES(?,?,?)',(name,role,name))
  store.run("INSERT INTO tasks(title,assignee,status) VALUES('test',2,'done')")
  local=Forge(root/'local.sqlite3','local');aid=local.record(STRATEGY,evidence());local.record(STRATEGY,evidence('two'))
  self.aid=aid;self.bundle=local.bundle(aid)
 def req(self,path,data=None,who='member',pid='default',status=200):
  r=self.c.open(path,method='GET' if data is None else 'POST',json=data,headers={'Authorization':'Bearer '+who,'X-Project-ID':pid})
  self.assertEqual(r.status_code,status,r.json);return r.json
 def test_submission_permissions_isolation_and_feedback(self):
  self.req('/api/engine/bundles',dict(bundle=self.bundle,source_task=1))
  self.assertEqual(self.req('/api/engine')['assets'][0]['state'],'candidate')
  self.assertFalse(self.req('/api/engine/search?q=module')['matches'])
  review='/api/engine/strategies/'+self.aid+'/review'
  self.req(review,dict(state='active'),status=403);self.req(review,dict(state='active'),who='owner')
  self.assertTrue(self.req('/api/engine/search?q=module')['matches'])
  pid=self.req('/api/projects',{'name':'other'},who='owner')['project_id']
  self.assertEqual(self.req('/api/engine',pid=pid)['assets'],[])
  for run in ['a'*32,'b'*32]:
   self.req('/api/engine/feedback',dict(run_id=run,task_id=1,strategies=[self.aid],outcome='failed'))
  self.assertEqual(self.req('/api/engine')['assets'][0]['state'],'quarantined')
  self.req('/api/engine/feedback',dict(run_id='c'*32,task_id=1,strategies=[self.aid],outcome='failed'),who='owner',status=403)
 def test_disabled_paused_and_invalid_bundles(self):
  self.req('/api/engine/policy',{'enabled':False},status=403)
  self.req('/api/engine/policy',{'enabled':False},who='owner')
  self.req('/api/engine/bundles',{'bundle':self.bundle},status=409)
  self.req('/api/engine/policy',{'enabled':True},who='owner')
  self.req('/api/engine/bundles',{'bundle':{}},status=400)
  self.req('/api/projects/default',{'state':'paused'},who='owner')
  self.req('/api/engine/bundles',{'bundle':self.bundle},status=409)
  self.assertTrue(self.req('/api/engine/search?q=module')['paused'])

if __name__=='__main__':unittest.main()
