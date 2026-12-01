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
OUT=ROOT/'deploy/backups/20261028/forge18';OUT.mkdir(parents=True,exist_ok=True)
class Quiet(WSGIRequestHandler):
 def log(self,*a,**k):pass

def main():
 with tempfile.TemporaryDirectory() as tmp,ExitStack() as stack:
  root=Path(tmp);home=root/'home';home.mkdir();team=root/'team';team.mkdir()
  for obj,key,val in [(store,'STORAGE',tmp),(store,'DB_PATH',str(root/'hub.sqlite3')),(store,'_ready',False),(store,'_tenant_ready',set()),(C,'HOME',str(home)),(C,'CFG',str(home/'config.json')),(A,'ACFG',str(home/'agent.json'))]:stack.enter_context(patch.object(obj,key,val))
  stack.enter_context(patch.dict(app.app.config,TESTING=True))
  store.run("INSERT INTO members(name,role,token) VALUES('QA所有者','admin','qa-owner')")
  store.run("INSERT INTO members(name,role,token) VALUES('QA成员','member','qa-member')")
  store.set_cfg('project_name','Forge 隔离验收项目');store.set_cfg('team_name','隔离验收团队')
  hub=make_server('127.0.0.1',0,app.app,threaded=True,request_handler=Quiet);threading.Thread(target=hub.serve_forever,daemon=True).start();stack.callback(hub.shutdown)
  base='http://127.0.0.1:'+str(hub.server_port)
  C.save({'hub':base,'token':'qa-owner','dir':str(team)})
  A.save_acfg(dict(A.DEFAULTS,llm_base='http://127.0.0.1:9/v1',llm_key='qa-placeholder'))
  studio=S.Studio(home);server=http.server.ThreadingHTTPServer(('127.0.0.1',0),S.Handler);server.studio=studio;studio.server=server
  threading.Thread(target=server.serve_forever,daemon=True).start();stack.callback(server.shutdown)
  # These records exercise UI state only; they are not real measured task runs.
  local=studio.forge();aid=local.record(STRATEGY,evidence());local.record(STRATEGY,evidence('two'))
  registry=Forge(root/'forge.sqlite3','project',reported=True);registry.ingest(local.bundle(aid))
  report={'fixture':'isolated seeded test evidence; model not called'};errors=[]
  with sync_playwright() as pw:
   browser=pw.chromium.launch(headless=True)
   page=browser.new_page(viewport={'width':1440,'height':1050},reduced_motion='reduce');page.on('pageerror',lambda e:errors.append(str(e)))
   page.goto(base+'/?t=qa-owner');page.locator('#project-engine').click();page.locator('.forge-asset').wait_for()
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
   page.screenshot(path=str(OUT/'web-engine-mobile.png'),full_page=True);report['web_mobile_no_overflow']=True
   page.locator('[data-forge-close]').click()
   member=browser.new_page();member.on('pageerror',lambda e:errors.append(str(e)));member.goto(base+'/?t=qa-member');member.locator('#project-engine').click();member.locator('.forge-asset').wait_for();assert member.locator('[data-forge-review]').count()==0;assert member.locator('#forge-policy').count()==0;report['member_readonly_review']=True
   localpage=browser.new_page(viewport={'width':1440,'height':1050},reduced_motion='reduce');localpage.on('pageerror',lambda e:errors.append(str(e)))
   localpage.goto('http://127.0.0.1:'+str(server.server_port)+'/#'+studio.token);localpage.locator('[data-view=forge]').click();localpage.locator('.forge-card').wait_for()
   localpage.locator('#forge-query input').fill('module');localpage.locator('#forge-query button').click();localpage.locator('#forge-query-results b').wait_for();report['local_retrieval']=True
   localpage.locator('.forge-card>details>summary').click();localpage.screenshot(path=str(OUT/'local-engine-desktop.png'),full_page=True)
   localpage.locator('#forge-settings select[name=mode]').select_option('repair');localpage.locator('#forge-settings button').click();localpage.wait_for_timeout(250);assert studio.forge().configure()['mode']=='repair';report['local_policy']=True
   with localpage.expect_download() as download:localpage.locator('[data-action=forge-export]').click()
   assert json.loads(Path(download.value.path()).read_text(encoding='utf-8'))['strategy_id']==aid;report['local_export']=True
   localpage.locator('[data-action=forge-share]').click();localpage.wait_for_timeout(350)
   localpage.locator('[data-action=forge-source][data-source=team]').click();localpage.locator('.forge-card').wait_for();assert localpage.locator('[data-action=forge-review]').count();report['local_team_review_bridge']=True
   localpage.set_viewport_size({'width':390,'height':844});localpage.wait_for_timeout(1000);assert localpage.evaluate('document.documentElement.scrollWidth<=innerWidth+2');localpage.screenshot(path=str(OUT/'local-engine-mobile.png'),full_page=True);report['local_mobile_no_overflow']=True
   # Personal scope must not show team strategies or sharing actions.
   p=studio.projects.create('个人隔离验收',str(root/'personal'))
   localpage.locator('[data-action=workspace][data-workspace=personal]').click();localpage.locator('[data-view=forge]').click();localpage.get_by_text('还没有策略资产',exact=True).wait_for();assert localpage.locator('[data-action=forge-share]').count()==0;report['personal_scope_empty_no_share']=True
   browser.close()
  report['browser_errors']=errors;assert not errors,errors
  (OUT/'browser-qa.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(report,ensure_ascii=False))
if __name__=='__main__':main()
