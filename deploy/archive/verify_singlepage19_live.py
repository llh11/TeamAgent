"""Live API and browser acceptance, restricted to the existing QA team."""
import hashlib,io,json,platform,subprocess,sys,tempfile,time,urllib.request,zipfile
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'deploy'),str(ROOT/'client')]
from verify_workspace17_live import BASE,call,client
from shared.forge_engine import Forge,digest
OLD=ROOT/'deploy/backups/20261028/workspace17'
OUT=ROOT/'deploy/backups/20261028/singlepage19'

def main():
 accounts=json.loads((OLD/'live-qa-private.json').read_text(encoding='utf-8'))
 prior=json.loads((OLD/'live-api-qa.json').read_text(encoding='utf-8'));tid=prior['team_id'];pid=prior['project_id']
 assert tid=='456ca8356296d595ec56b2879db893d1', 'QA team identity mismatch'
 clients=[client(),client()];tokens=[]
 for c,account in zip(clients,accounts):
  call(c,'/api/accounts/login',account);tokens.append(call(c,'/api/accounts/enter',{'team_id':tid})['token'])
 owner,member=clients;at,bt=tokens
 overview=call(owner,'/api/overview',token=at)
 ownerid=overview['me']['id'];task=next(t for t in overview['overview']['tasks'] if t['id']==1)
 source,token=(owner,at) if task['assignee']==ownerid else (member,bt)
 result={'team_id':tid,'project_id':'default','paid_model_calls':0};errors=[]
 project_list=call(owner,'/api/projects',token=at)['projects'];original=next(p['state'] for p in project_list if p['id']=='default')
 policy=call(owner,'/api/engine',token=at)['policy']
 try:
  call(owner,'/api/projects/default',{'state':'active'},at)
  call(owner,'/api/engine/policy',{'enabled':True,'mode':'balanced'},at)
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);f=Forge(root/'forge.sqlite3','qa')
   strat=dict(title='QA Forge 实际命令采集 '+time.strftime('%H%M%S'),when='QA forge acceptance unittest',preconditions='仅隔离验收项目',steps=['运行本机断言并保存退出码'],validation='重新运行断言',limits='仅本机最小断言检查，不代表业务或模型任务验收',intent='repair',platform=platform.system())
   for i in range(2):
    start=time.monotonic();p=subprocess.run([sys.executable,'-c','assert 6*7==42; print("QA assertion passed")'],capture_output=True)
    assert p.returncode==0
    aid=f.record(strat,dict(run_id='live-forge-'+str(time.time_ns()),task='QA 本机真实命令，非业务任务',status='done',outcome='checks_passed',checks=[dict(command='python -c "assert 6*7==42"',exit=p.returncode,output_sha256=hashlib.sha256(p.stdout+p.stderr).hexdigest(),excerpt=p.stdout.decode().strip())],environment=platform.system()+' / Python '+platform.python_version(),artifacts='',duration=time.monotonic()-start,model_calls=0))
   bundle=f.bundle(aid)
  response=call(source,'/api/engine/bundles',{'bundle':bundle,'source_task':1},token);assert response['status']=='candidate' and response['evidence_kind']=='client_reported'
  review='/api/engine/strategies/'+aid+'/review'
  call(member,review,{'state':'active'},bt,expected=403);call(owner,review,{'state':'active'},at)
  assert any(x['id']==aid for x in call(source,'/api/engine/search?q=forge',token=token)['matches']);result['submit_review_retrieve']=True
  assert call(owner,'/api/engine',token=at,pid=pid)['assets']==[];result['project_isolation']=True
  call(member,'/api/engine/policy',{'enabled':False},bt,expected=403)
  call(owner,'/api/engine/policy',{'enabled':False},at)
  assert call(owner,'/api/engine/search?q=forge',token=at)['matches']==[]
  call(source,'/api/engine/bundles',{'bundle':bundle,'source_task':1},token,expected=409)
  call(owner,'/api/engine/policy',{'enabled':True},at);result['owner_member_permissions_and_disabled']=True
  exported=call(member,'/api/engine/strategies/'+aid+'/bundle',token=bt)['bundle'];assert exported['strategy_id']==aid and {e['run_id'] for e in exported['evidence']}=={e['run_id'] for e in bundle['evidence']};assert digest({k:v for k,v in exported.items() if k!='bundle_id'})==exported['bundle_id']
  # Browser displays live server results; credentials stay in localStorage, out of URLs.
  with sync_playwright() as pw:
   browser=pw.chromium.launch(headless=True)
   for index,t in enumerate(tokens):
    ctx=browser.new_context(viewport={'width':1440,'height':1000},reduced_motion='reduce')
    ctx.add_init_script('localStorage.setItem("tm_token",'+json.dumps(t)+');')
    page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto(BASE+'/');page.locator('#project-picker').wait_for()
    assert page.locator('#project-agents').count()==1
    assert not page.locator('#dl').is_visible()
    page.locator('.top .compact-menu>summary').click();assert page.locator('#dl').is_visible()
    page.keyboard.press('Escape');assert not page.locator('#dl').is_visible()
    if index==0:assert not page.locator('#recoverNow').is_visible()
    assert page.locator('.hub-logo .app-symbol').evaluate('(e)=>e.complete&&e.naturalWidth>0')
    page.locator('[data-hub-view=conversation]').click();assert page.locator('#msgs').is_visible()
    if index==0:
     page.locator('[data-hub-view=tasks]').last.click();page.screenshot(path=str(OUT/'public-overview-desktop.png'),full_page=True)
     page.locator('#project-agents').click();page.locator('.coord-member').first.wait_for();page.screenshot(path=str(OUT/'public-coordination-desktop.png'));assert page.locator('.project-dialog').is_visible()==False
    page.locator('#project-engine').click();page.locator('.forge-asset').first.wait_for()
    assert page.locator('.forge-stats,.forge-pipeline').count()==0
    assert not page.locator('.engine-about').get_attribute('open')
    assert page.locator('[data-forge-review="'+aid+'"]').count()==(1 if index==0 else 0)
    if index==1:assert page.locator('[data-forge-review]').count()==0
    page.locator('[data-engine-tab=evidence]').click();assert page.locator('.engine-evidence-item').count()>=2
    page.locator('[data-engine-tab=events]').click();assert page.locator('#engine-pane-events').is_visible()
    page.locator('[data-engine-tab=strategies]').click();page.locator('[data-engine-filter=active]').click()
    assert page.locator('.forge-asset:visible').count()>=1
    page.locator('[data-engine-filter=all]').click()
    page.screenshot(path=str(OUT/('public-engine-owner.png' if index==0 else 'public-engine-member.png')),full_page=True)
    if index==0:
     page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(1000)
     assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2')
     assert page.locator('.forge-dialog').evaluate('(e)=>e.scrollWidth<=e.clientWidth+2')
     page.screenshot(path=str(OUT/'public-engine-mobile.png'))
     page.locator('[data-forge-close]').click();page.locator('#hub-menu').click();assert page.locator('#hub-menu').get_attribute('aria-expanded')=='true'
     page.locator('button[data-hub-view=tasks]').click();assert page.locator('#hub-menu').get_attribute('aria-expanded')=='false'
     page.screenshot(path=str(OUT/'public-tasks-mobile.png'),full_page=True)
    ctx.close()
   browser.close()
  assert not errors,errors;result['live_browser_owner_member_mobile']=True;result['browser_errors']=errors
  for run in ('1'*32,'2'*32):call(source,'/api/engine/feedback',{'run_id':run,'task_id':1,'strategies':[aid],'outcome':'failed'},token)
  # Repeating the same completed feedback cannot overwrite or inflate its outcome.
  call(source,'/api/engine/feedback',{'run_id':'2'*32,'task_id':1,'strategies':[aid],'outcome':'checks_passed'},token)
  asset=next(a for a in call(owner,'/api/engine',token=at)['assets'] if a['id']==aid)
  assert asset['state']=='quarantined' and asset['reuse']['uses']==2
  result['feedback_idempotence_quarantine']=True;assert call(owner,'/api/engine',token=at)['audit']['ok'];result['event_chain']=True
  manifest=call(owner,'/client/manifest')['files']
  assert {'teamagent.ico','forge_engine.py','forge_runtime.py'}<=set(manifest)
  assert all(hashlib.sha256((ROOT/'client'/name).read_bytes()).hexdigest()==h for name,h in manifest.items())
  with urllib.request.urlopen(BASE+'/client.zip',timeout=90) as r:z=zipfile.ZipFile(io.BytesIO(r.read()))
  assert all(z.read(name)==(ROOT/'client'/name).read_bytes() for name in manifest)
  assert not any(n.endswith(('.sqlite3','.pyc')) or n.split('/')[-1] in ('agent.json','config.json','setup.key') for n in z.namelist())
  with zipfile.ZipFile(io.BytesIO(z.read('agent-studio.ui.zip'))) as ui:assert json.loads(ui.read('SOURCE.json'))['version']=='1.9'
  assert z.read('forge_engine.py')==(ROOT/'shared/forge_engine.py').read_bytes();result['distribution_hashes_and_version']=True
  with urllib.request.urlopen(BASE+'/teamagent.ico',timeout=30) as r:
   assert r.headers.get_content_type()=='image/x-icon'
   assert r.read()==(ROOT/'client/teamagent.ico').read_bytes()
  result['public_icon_and_workspace_design']=True
 finally:
  for asset in call(owner,'/api/engine',token=at)['assets']:
   if asset['strategy']['title'].startswith('QA Forge ') and asset['state']!='quarantined':
    call(owner,'/api/engine/strategies/'+asset['id']+'/review',{'state':'quarantined'},at)
  call(owner,'/api/engine/policy',policy,at)
  call(owner,'/api/projects/default',{'state':original},at)
  result['qa_project_restored']=original
 (OUT/'live-api-qa.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result,ensure_ascii=False))
if __name__=='__main__':main()
