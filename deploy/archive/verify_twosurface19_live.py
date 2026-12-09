# 历史脚本，旧地址已停用（199.7.140.112 / 199.7.140.33 已退役，现用 https://www.teamagents.top）。
"""Live two-team acceptance restricted to named QA teams; never prints tokens."""
import hashlib,io,json,platform,subprocess,sys,tempfile,time,urllib.request,zipfile
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'deploy'),str(ROOT/'client')]
from verify_workspace17_live import BASE,call,client
from backup_remote import remote
from shared.forge_engine import Forge,digest
OLD=ROOT/'deploy/backups/20261028/workspace17'
OUT=ROOT/'deploy/backups/20261028/twosurface19'

def main():
 accounts=json.loads((OLD/'live-qa-private.json').read_text(encoding='utf-8'))
 tid='456ca8356296d595ec56b2879db893d1';clients=[client(),client()];tokens=[]
 for c,account in zip(clients,accounts):
  call(c,'/api/accounts/login',account);tokens.append(call(c,'/api/accounts/enter',{'team_id':tid})['token'])
 owner,member=clients;at,bt=tokens
 teams=call(owner,'/api/accounts/teams')['teams'];peer=next((t for t in teams if t['name']=='QA19 跨团队经验隔离验收'),None)
 peerid=peer['id'] if peer else call(owner,'/api/accounts/teams',{'name':'QA19 跨团队经验隔离验收'})['team_id']
 pt=call(owner,'/api/accounts/enter',{'team_id':peerid})['token']
 peerwho=call(owner,'/api/overview',token=pt)['me']['id']
 # Only the specifically selected isolated QA team may receive a fixture task.
 script="""import pathlib,re,sqlite3,json
tid=TID
assert re.fullmatch('[a-f0-9]{32}',tid)
db=sqlite3.connect(pathlib.Path('/www/wwwroot/199.7.140.33/hub/storage/teams')/tid/'hub.sqlite3')
assert db.execute("SELECT value FROM config WHERE key='team_name'").fetchone()[0].strip('"')=='QA19 跨团队经验隔离验收'
r=db.execute("SELECT id FROM tasks WHERE title='QA19 跨团队复用检查' AND assignee=?",(WHO,)).fetchone()
if not r:
 task=db.execute("INSERT INTO tasks(title,assignee,status,created_at) VALUES('QA19 跨团队复用检查',?,'doing',?)",(WHO,__import__('time').time())).lastrowid;db.commit()
else:task=r[0]
db.close();print(json.dumps({'task':task}))
""".replace('TID',repr(peerid)).replace('WHO',str(peerwho))
 peertask=json.loads(remote(script))['task']
 task=next(t for t in call(owner,'/api/overview',token=at)['overview']['tasks'] if t['id']==1)
 who=call(owner,'/api/overview',token=at)['me']['id'];source,st=(owner,at) if task['assignee']==who else (member,bt)
 originals={t:next(p['state'] for p in call(owner,'/api/projects',token=t)['projects'] if p['id']=='default') for t in (at,pt)}
 policies={t:call(owner,'/api/engine',token=t)['policy'] for t in (at,pt)}
 result={'team_id':tid,'peer_team_id':peerid,'paid_model_calls':0};errors=[];aid=None
 try:
  for t in (at,pt):
   call(owner,'/api/projects/default',{'state':'active'},t)
   call(owner,'/api/engine/policy',{'enabled':True,'mode':'balanced'},t)
  with tempfile.TemporaryDirectory() as tmp:
   f=Forge(Path(tmp)/'qa.sqlite3','qa')
   strategy=dict(title='QA19 跨团队 unittest '+time.strftime('%H%M%S'),when='QA19 cross team unittest acceptance',preconditions='仅隔离验收环境',steps=['运行本机 Python 断言','检查退出码与输出哈希'],validation='重新运行断言并检查退出码',limits='只验证最小断言与传递流程，不代表业务成效',intent='repair',platform=platform.system())
   for i in range(2):
    started=time.monotonic();p=subprocess.run([sys.executable,'-c','assert 6*7==42; print("QA19 assertion passed")'],capture_output=True);assert p.returncode==0
    aid=f.record(strategy,dict(run_id='qa19-'+str(time.time_ns()),task='PRIVATE_QA19_TASK',status='done',outcome='checks_passed',checks=[dict(command='python -c "assert 6*7==42"',exit=p.returncode,output_sha256=hashlib.sha256(p.stdout+p.stderr).hexdigest(),excerpt='PRIVATE_QA19_OUTPUT')],environment='PRIVATE_QA19_HOST',artifacts='PRIVATE_QA19_PATH',duration=time.monotonic()-started,model_calls=0))
   bundle=f.bundle(aid)
  call(source,'/api/engine/bundles',{'bundle':bundle,'source_task':1},st)
  call(member,'/api/engine/strategies/'+aid+'/review',{'state':'active'},bt,expected=403)
  call(owner,'/api/engine/strategies/'+aid+'/review',{'state':'active'},at)
  assert not any(a['id']==aid for a in call(owner,'/api/engine/network',token=pt)['assets'])
  call(member,'/api/engine/network/publish',{'id':aid,'confirmed':True},bt,expected=403)
  edited=dict(strategy,steps=['未重验的新方法'])
  call(owner,'/api/engine/network/publish',{'id':aid,'strategy':edited,'confirmed':True},at,expected=400)
  result['private_until_reviewed_publication_and_permissions']=True
  with sync_playwright() as pw:
   browser=pw.chromium.launch(headless=True)
   for index,t in enumerate((at,bt,pt)):
    ctx=browser.new_context(viewport={'width':1440,'height':960},reduced_motion='reduce')
    ctx.add_init_script('localStorage.setItem("tm_token",'+json.dumps(t)+');')
    page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)));page.goto(BASE+'/');page.locator('#project-picker').wait_for()
    assert page.locator('.surface-nav button').count()==2
    assert page.locator('.sidebar').count()==0 and page.locator('#msgs').is_visible()
    assert page.get_by_text('项目概览',exact=True).count()==0
    assert page.locator('.hub-logo .app-symbol').evaluate('(e)=>e.complete&&e.naturalWidth>0')
    page.screenshot(path=str(OUT/('public-work-peer.png' if index==2 else 'public-work-owner.png' if index==0 else 'public-work-member.png')),full_page=True)
    page.locator('[data-hub-view=manage]').click();page.locator('#project-engine').click();page.locator('.experience-network .network-heading').wait_for()
    assert page.locator('.engine-tabs').count()==0
    if index==0:
     page.locator('[data-network-share="'+aid+'"]').click();page.locator('.network-publish').wait_for()
     assert page.locator('.network-publish textarea[name=steps]').get_attribute('readonly') is not None
     page.locator('.network-publish input[name=confirmed]').check();page.locator('.network-publish [type=submit]').click()
     page.locator('.network-result').get_by_text('已发布，其他团队 Agent 可按需检索。').wait_for()
    elif index==1:assert page.locator('[data-network-share]').count()==0
    else:
     page.locator('[data-network-import="'+aid+'"]').click();page.locator('[data-network-import="'+aid+'"]').get_by_text('已导入当前项目').wait_for()
    page.screenshot(path=str(OUT/('public-network-peer.png' if index==2 else 'public-network-owner.png' if index==0 else 'public-network-member.png')),full_page=True)
    page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(300)
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2')
    page.screenshot(path=str(OUT/('public-network-mobile-'+str(index)+'.png')),full_page=True);ctx.close()
   browser.close()
  assert not errors,errors;result.update(live_browser_two_teams_owner_member_mobile=True,browser_errors=errors)
  public=json.dumps(call(owner,'/api/engine/network',token=pt),ensure_ascii=False)
  assert all(x not in public for x in ('PRIVATE_QA19_TASK','PRIVATE_QA19_OUTPUT','PRIVATE_QA19_HOST','PRIVATE_QA19_PATH','python -c'))
  assert next(a for a in call(owner,'/api/engine',token=pt)['assets'] if a['id']==aid)['state']=='candidate'
  assert any(a['id']==aid and a['source']=='network' for a in call(owner,'/api/engine/search?q=QA19',token=pt)['matches'])
  result['cross_team_retrieval_redaction_candidate_import']=True
  for run in ('7'*32,'8'*32):call(owner,'/api/engine/network/feedback',dict(run_id=run,task_id=peertask,strategies=[aid],outcome='failed'),pt)
  call(owner,'/api/engine/network/feedback',dict(run_id='8'*32,task_id=peertask,strategies=[aid],outcome='checks_passed'),pt)
  snapshot=call(owner,'/api/engine/network',token=pt);asset=next(a for a in snapshot['assets'] if a['id']==aid)
  assert asset['state']=='quarantined' and asset['reuse']['uses']==2 and snapshot['audit']['ok']
  assert not any(a['id']==aid for a in call(owner,'/api/engine/search?q=QA19',token=pt)['matches'])
  call(owner,'/api/engine/network/'+aid+'/withdraw',{},at)
  assert not any(a['id']==aid for a in call(owner,'/api/engine/network',token=pt)['assets'])
  result['feedback_idempotence_quarantine_withdrawal_audit']=True
  manifest=call(owner,'/client/manifest')['files']
  assert all(hashlib.sha256((ROOT/'client'/n).read_bytes()).hexdigest()==h for n,h in manifest.items())
  with urllib.request.urlopen(BASE+'/client.zip',timeout=90) as r:z=zipfile.ZipFile(io.BytesIO(r.read()))
  assert all(z.read(n)==(ROOT/'client'/n).read_bytes() for n in manifest)
  assert not any(n.endswith(('.sqlite3','.pyc')) or n.split('/')[-1] in ('config.json','agent.json','setup.key') for n in z.namelist())
  result['client_distribution_matches_reviewed_source']=True
 finally:
  if aid:
   # Disabling only this QA contribution also withdraws any active publication.
   assets=call(owner,'/api/engine',token=at)['assets']
   if any(a['id']==aid for a in assets):call(owner,'/api/engine/strategies/'+aid+'/review',{'state':'quarantined'},at)
  for t in (at,pt):
   call(owner,'/api/engine/policy',policies[t],t)
   call(owner,'/api/projects/default',{'state':originals[t]},t)
  result['qa_project_states_and_policies_restored']=True
  call(owner,'/api/projects/default',{'state':'archived'},pt);result['peer_qa_project_archived']=True
 (OUT/'live-api-qa.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__':main()
