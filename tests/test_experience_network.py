"""Real multi-tenant registry, publication privacy and outcome feedback acceptance."""
import copy, json, os, platform, sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent))
import test_forge18 as fixtures
import store, commons

class ExperienceNetwork(unittest.TestCase):
 setUp=fixtures.ForgeAPI.setUp
 req=fixtures.ForgeAPI.req
 def publish(self):
  self.req('/api/engine/bundles',{'bundle':self.bundle,'source_task':1})
  self.req('/api/engine/strategies/'+self.aid+'/review',{'state':'active'},who='owner')
  return self.req('/api/engine/network/publish',{'id':self.aid,'confirmed':True},who='owner')['id']
 def other(self):
  tid='e'*32;token='tm_'+tid+'_'+'d'*32
  (Path(store.STORAGE)/'teams'/tid).mkdir(parents=True,exist_ok=True)
  with store.team_scope(tid):
   store.run('INSERT INTO members(name,role,token) VALUES(?,?,?)',('other-owner','admin',token))
   store.run("INSERT INTO tasks(title,assignee,status) VALUES('other work',1,'doing')")
  return token
 def test_private_before_publish_and_review_gate(self):
  token=self.other()
  self.req('/api/engine/bundles',{'bundle':self.bundle})
  self.req('/api/engine/network/publish',{'id':self.aid,'confirmed':True},who='owner',status=409)
  self.assertEqual(self.req('/api/engine/network',who=token)['assets'],[])
  self.req('/api/engine/network/preview',{'id':self.aid},status=403)
  self.req('/api/engine/strategies/'+self.aid+'/review',{'state':'active'},who='owner')
  self.assertEqual(self.req('/api/engine/network',who=token)['assets'],[])
  edited=copy.deepcopy(self.bundle['strategy']);edited['steps']=['fake new method']
  self.req('/api/engine/network/publish',{'id':self.aid,'strategy':edited,'confirmed':True},who='owner',status=400)
  self.req('/api/engine/network/publish',{'id':self.aid},who='owner',status=400)
 def test_cross_team_capsule_import_withdrawal_and_feedback(self):
  # Deliberate private metadata must never reach another tenant.
  for e in self.bundle['evidence']:
   e['task']='private task';e['checks'][0]['command']='cat secret.py';e['checks'][0]['excerpt']='PRIVATE_OUTPUT'
   e['environment']='C:/private/host';e['artifacts']='C:/private/code.py'
  self.bundle['bundle_id']=fixtures.digest({k:v for k,v in self.bundle.items() if k!='bundle_id'})
  aid=self.publish();token=self.other()
  snapshot=self.req('/api/engine/network',who=token);public=json.dumps(snapshot)
  for value in ['secret.py','PRIVATE_OUTPUT','private task','C:/private','owner','member']:
   self.assertNotIn(value,public)
  self.assertEqual(snapshot['counts']['teams'],1)
  self.assertTrue(self.req('/api/engine/search?q=module',who=token)['matches'])
  self.req('/api/engine/network/'+aid+'/withdraw',{},who=token,status=400)
  self.req('/api/engine/network/'+aid+'/import',{},who=token)
  self.assertEqual(self.req('/api/engine',who=token)['assets'][0]['state'],'candidate')
  # A peer's explicit adoption is retained as its own review candidate on withdrawal.
  self.req('/api/engine/network/'+aid+'/withdraw',{},who='owner')
  self.assertEqual(self.req('/api/engine/network',who=token)['assets'],[])
  self.assertTrue(self.req('/api/engine/network',who='owner')['assets'][0]['owned'])
  self.assertEqual(self.req('/api/engine',who=token)['assets'][0]['state'],'candidate')
  self.publish()
  for run in ['a'*32,'b'*32]:
   self.req('/api/engine/network/feedback',dict(task_id=1,run_id=run,strategies=[aid],outcome='failed'),who=token)
  self.req('/api/engine/network/feedback',dict(task_id=1,run_id='b'*32,strategies=[aid],outcome='checks_passed'),who=token)
  a=self.req('/api/engine/network',who=token)['assets'][0]
  self.assertEqual(a['state'],'quarantined');self.assertEqual(a['reuse']['uses'],2)
  self.assertEqual(self.req('/api/engine/search?q=module',who=token)['matches'],[])
  self.publish();self.assertEqual(self.req('/api/engine/network',who=token)['assets'][0]['state'],'quarantined')
  self.assertTrue(self.req('/api/engine/network',who=token)['audit']['ok'])
 def test_team_accumulation_project_partition_and_source_disabling(self):
  aid=self.publish()
  pid=self.req('/api/projects',{'name':'next project'},who='owner')['project_id']
  self.assertEqual(self.req('/api/engine',pid=pid)['assets'],[])
  matches=self.req('/api/engine/search?q=module',pid=pid)['matches']
  self.assertEqual(matches[0]['source'],'team_library')
  self.req('/api/engine/policy',{'enabled':False},who='owner',pid=pid)
  self.assertEqual(self.req('/api/engine/search?q=module',pid=pid)['matches'],[])
  self.req('/api/engine/strategies/'+aid+'/review',{'state':'quarantined'},who='owner')
  self.assertFalse(self.req('/api/engine/network',who='owner')['assets'][0]['contributors'])
  self.req('/api/engine/policy',{'enabled':True},who='owner',pid=pid)
  self.assertEqual(self.req('/api/engine/search?q=module',pid=pid)['matches'],[])
 def test_feedback_requires_own_task_and_valid_identifiers(self):
  aid=self.publish()
  payload=dict(task_id=1,run_id='f'*32,strategies=[aid],outcome='failed')
  self.req('/api/engine/network/feedback',payload,who='owner',status=403)
  self.req('/api/engine/network/feedback',dict(payload,run_id='bad'),status=400)
  self.req('/api/projects/default',{'state':'paused'},who='owner')
  self.req('/api/engine/network/feedback',payload,status=409)

if __name__=='__main__':unittest.main()
