"""Real HTTP and browser QA with isolated, explicitly seeded test evidence."""
import http.server,json,sys,tempfile,threading,time
from pathlib import Path
from unittest.mock import patch
from contextlib import ExitStack
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'hub'),str(ROOT/'client'),str(ROOT/'shared'),str(ROOT/'tests')]
import app,store,agent_studio as S,teamagent as A,teamctl as C
from shared.forge_engine import Forge
from test_forge18 import STRATEGY,evidence
from werkzeug.serving import make_server,WSGIRequestHandler
from playwright.sync_api import sync_playwright
OUT=ROOT/'deploy/backups/20261028/minimal19';OUT.mkdir(parents=True,exist_ok=True)
class Quiet(WSGIRequestHandler):
 def log(self,*a,**k):pass

def main():
 with tempfile.TemporaryDirectory() as tmp,ExitStack() as stack:
  root=Path(tmp);home=root/'home';home.mkdir();team=root/'team';team.mkdir()
  for obj,key,val in [(store,'STORAGE',tmp),(store,'DB_PATH',str(root/'hub.sqlite3')),(store,'_ready',False),(store,'_tenant_ready',set()),(C,'HOME',str(home)),(C,'CFG',str(home/'config.json')),(A,'ACFG',str(home/'agent.json'))]:stack.enter_context(patch.object(obj,key,val))
  stack.enter_context(patch.dict(app.app.config,TESTING=True))
  owner=store.run("INSERT INTO members(name,role,token) VALUES('QA所有者','admin','qa-owner')")
  worker=store.run("INSERT INTO members(name,role,token) VALUES('QA成员','member','qa-member')")
  store.set_cfg('project_name','Forge 隔离验收项目');store.set_cfg('team_name','隔离验收团队')
  for title,status,progress,mid in [('梳理接口与项目分区','done',100,owner),('实现项目工作台','doing',55,worker),('验证桌面与手机布局','todo',0,owner)]:
   store.run("INSERT INTO tasks(title,status,progress,assignee,created_at,owns,accept) VALUES(?,?,?,?,?,'[\"qa/\"]','仅隔离界面验收数据')",(title,status,progress,mid,time.time()))
  for i,text in enumerate(['项目边界已确认，接下来检查两端界面。','协作记录独立于人员聊天，验收以实际测试为准。']):
   store.run("INSERT INTO messages(ts,member_id,kind,text) VALUES(?,?,'chat',?)",(time.time()+i,owner if i==0 else worker,text))
  with app.app.test_client() as fixture:
   for i,t in enumerate(['qa-owner','qa-member']):
    headers={'Authorization':'Bearer '+t};node=str(i+1)*32
    assert fixture.post('/api/agents/heartbeat',headers=headers,json={'node_id':node,'name':'QA 隔离节点 '+str(i+1),'version':'1.9','capabilities':['界面验收']}).status_code==200
    assert fixture.post('/api/agent/ping',headers=headers,json={'node':node,'mode':'executor' if i==0 else 'studio','accepting':i==0}).status_code==200
  hub=make_server('127.0.0.1',0,app.app,threaded=True,request_handler=Quiet);threading.Thread(target=hub.serve_forever,daemon=True).start();stack.callback(hub.shutdown)
  base='http://127.0.0.1:'+str(hub.server_port)
  C.save({'hub':base,'token':'qa-owner','dir':str(team)})
  A.save_acfg(dict(A.DEFAULTS,llm_base='http://127.0.0.1:9/v1',llm_key='qa-placeholder'))
  studio=S.Studio(home);server=http.server.ThreadingHTTPServer(('127.0.0.1',0),S.Handler);server.studio=studio;studio.server=server
  studio.projects.create('个人隔离验收',str(root/'personal'))
  threading.Thread(target=server.serve_forever,daemon=True).start();stack.callback(server.shutdown)
  # These records exercise UI state only; they are not real measured task runs.
  local=studio.forge();aid=local.record(STRATEGY,evidence());local.record(STRATEGY,evidence('two'))
  registry=Forge(root/'forge.sqlite3','project',reported=True);registry.ingest(local.bundle(aid))
  report={'fixture':'isolated seeded test evidence; model not called'};errors=[]
  with sync_playwright() as pw:
   browser=pw.chromium.launch(headless=True)
   page=browser.new_page(viewport={'width':1440,'height':1050},reduced_motion='reduce');page.on('pageerror',lambda e:errors.append(str(e)))
   page.goto(base+'/?t=qa-owner');page.locator('#project-picker').wait_for()
   assert page.locator('.hub-logo .app-symbol').evaluate('(e)=>e.complete&&e.naturalWidth>0');report['web_brand_loaded']=True
   page.screenshot(path=str(OUT/'web-overview-desktop.png'),full_page=True)
   page.locator('[data-hub-view=tasks]').click();assert page.locator('#cols').is_visible();assert not page.locator('.conv').is_visible()
   page.locator('[data-hub-view=conversation]').click();assert page.locator('#msgs').is_visible();assert not page.locator('.task-panel').is_visible()
   page.locator('[data-hub-view=code]').click();assert page.locator('#pane-code').is_visible()
   page.locator('[data-hub-view=overview]').first.click();page.locator('#project-agents').click();page.locator('.coord-summary').wait_for();assert page.locator('.coord-node').first.evaluate('(e)=>getComputedStyle(e).borderLeftWidth')=='1px';page.screenshot(path=str(OUT/'web-coordination-desktop.png'));page.locator('[data-close]').click();report['web_navigation_and_coordination']=True
   page.locator('#project-engine').click();page.locator('.forge-asset').wait_for()
   page.locator('[data-engine-tab=evidence]').click();assert page.locator('.engine-evidence-item').count()==2
   page.locator('[data-engine-tab=events]').click();assert page.locator('#engine-pane-events').is_visible()
   page.locator('[data-engine-tab=strategies]').click();page.locator('[data-engine-filter=quarantined]').click();assert page.locator('.engine-filter-empty').is_visible()
   page.locator('[data-engine-filter=all]').click();report['web_engine_tabs_and_filters']=True
   assert page.get_by_text('客户端报告',exact=False).count();page.locator('[data-forge-review]').click()
   page.locator('.forge-state.active').wait_for();report['web_review']=True
   page.locator('#forge-search input').fill('module');page.locator('#forge-search button').click();page.locator('#forge-results b').wait_for();report['web_retrieval']=True
   page.locator('.forge-asset>details>summary').click();page.locator('.forge-evidence').first.wait_for()
   page.screenshot(path=str(OUT/'web-engine-desktop.png'),full_page=True)
   with page.expect_download() as download:page.locator('[data-forge-export]').click()
   bundle=json.loads(Path(download.value.path()).read_text(encoding='utf-8'));assert bundle['strategy_id']==aid;report['web_export']=True
   page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(1000)
   assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2')
   assert page.locator('.forge-dialog').evaluate('(e)=>e.scrollWidth<=e.clientWidth+2')
   page.locator('.forge-dialog').evaluate('(e)=>e.scrollTop=0');page.screenshot(path=str(OUT/'web-engine-mobile.png'));report['web_mobile_no_overflow']=True
   page.locator('[data-forge-close]').click()
   page.set_viewport_size({'width':390,'height':844});page.locator('#hub-menu').click();page.locator('[data-hub-view=tasks]').click();assert not page.locator('#hub-menu').get_attribute('aria-expanded')=='true';page.screenshot(path=str(OUT/'web-overview-mobile.png'),full_page=True);report['web_mobile_menu']=True
   member=browser.new_page();member.on('pageerror',lambda e:errors.append(str(e)));member.goto(base+'/?t=qa-member');member.locator('#project-engine').click();member.locator('.forge-asset').wait_for();assert member.locator('[data-forge-review]').count()==0;assert member.locator('#forge-policy').count()==0;report['member_readonly_review']=True
   localpage=browser.new_page(viewport={'width':1440,'height':1050},reduced_motion='reduce');localpage.on('pageerror',lambda e:errors.append(str(e)))
   localpage.goto('http://127.0.0.1:'+str(server.server_port)+'/#'+studio.token);localpage.locator('[data-view=forge]').click();localpage.locator('.forge-card').wait_for()
   localpage.locator('[data-engine-tab=evidence]').click();assert localpage.locator('.engine-evidence-item').count()==2
   localpage.locator('[data-engine-tab=events]').click();assert localpage.locator('#engine-pane-events').is_visible()
   localpage.locator('[data-engine-tab=strategies]').click();assert localpage.locator('.app-symbol').evaluate('(e)=>e.complete&&e.naturalWidth>0');report['local_engine_tabs_and_brand']=True;assert localpage.locator('.forge-flow').count()==0;assert localpage.locator('.stats').count()==0
   localpage.locator('[data-view=exchange]').click();localpage.locator('.coord-summary').wait_for();assert localpage.locator('[data-action=refresh-exchange]').count()==1;assert localpage.get_by_role('heading',name='团队设备',exact=True).count()==0;assert localpage.locator('.coord-counters b').all_text_contents()==['2','1','0'];localpage.screenshot(path=str(OUT/'local-coordination-desktop.png'),full_page=True)
   with app.app.test_client() as fixture:
    assert fixture.post('/api/agents/control',headers={'Authorization':'Bearer qa-owner'},json={'member_id':owner,'paused':True}).status_code==200
   localpage.locator('[data-action=refresh-exchange]').first.click();localpage.get_by_text('Agent 已暂停',exact=True).wait_for();assert localpage.locator('.coord-counters b').all_text_contents()==['2','0','0']
   with app.app.test_client() as fixture:
    assert fixture.post('/api/agents/control',headers={'Authorization':'Bearer qa-owner'},json={'member_id':owner,'paused':False}).status_code==200
   report['paused_executor_state']=True
   localpage.locator('[data-view=team]').click();localpage.locator('.project-navigation').wait_for();localpage.screenshot(path=str(OUT/'local-overview-desktop.png'),full_page=True)
   localpage.locator('[data-view=forge]').click();localpage.locator('.forge-card').wait_for()
   localpage.locator('#forge-query input').fill('module');localpage.locator('#forge-query button').click();localpage.locator('#forge-query-results b').wait_for();report['local_retrieval']=True
   localpage.locator('.forge-card>details>summary').click();localpage.screenshot(path=str(OUT/'local-engine-desktop.png'),full_page=True)
   localpage.locator('.engine-settings>summary').click();localpage.locator('#forge-settings select[name=mode]').select_option('repair');localpage.locator('#forge-settings button').click();localpage.wait_for_timeout(250);assert studio.forge().configure()['mode']=='repair';report['local_policy']=True
   with localpage.expect_download() as download:localpage.locator('[data-action=forge-export]').click()
   assert json.loads(Path(download.value.path()).read_text(encoding='utf-8'))['strategy_id']==aid;report['local_export']=True
   localpage.locator('[data-action=forge-share]').click();localpage.wait_for_timeout(350)
   localpage.locator('[data-action=forge-source][data-source=team]').click();localpage.locator('.forge-card').wait_for();assert localpage.locator('[data-action=forge-review]').count();report['local_team_review_bridge']=True
   localpage.set_viewport_size({'width':390,'height':844});localpage.wait_for_timeout(1000);assert localpage.evaluate('document.documentElement.scrollWidth<=innerWidth+2');localpage.screenshot(path=str(OUT/'local-engine-mobile.png'),full_page=True);report['local_mobile_no_overflow']=True
   # Personal scope must not show team strategies or sharing actions.
   localpage.locator('#menu-toggle').click();localpage.locator('[data-action=workspace][data-workspace=personal]').click();localpage.locator('#menu-toggle').click();localpage.locator('[data-view=forge]').click();localpage.get_by_text('还没有策略资产',exact=True).wait_for();assert localpage.locator('[data-action=forge-share]').count()==0;report['personal_scope_empty_no_share']=True
   browser.close()
  report['browser_errors']=errors;assert not errors,errors
  (OUT/'engine-browser-qa.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(report,ensure_ascii=False))
if __name__=='__main__':main()
