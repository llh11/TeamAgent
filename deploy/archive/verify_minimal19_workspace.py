"""Browser acceptance against actual isolated hub + local Studio HTTP servers."""
import http.server,json,sys,tempfile,threading,time
from pathlib import Path
from unittest.mock import patch
from contextlib import ExitStack
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'hub'),str(ROOT/'client'),str(ROOT/'shared')]
import app,store,agent_studio as S,teamagent as A,teamctl as C
from werkzeug.serving import make_server,WSGIRequestHandler
from playwright.sync_api import sync_playwright
OUT=ROOT/'deploy/backups/20261028/minimal19';OUT.mkdir(parents=True,exist_ok=True)
class Quiet(WSGIRequestHandler):
    def log(self,*a,**k):pass

def bottom(page,selector):
    return page.locator(selector).evaluate('(e)=>e.scrollHeight-e.scrollTop-e.clientHeight')
def main():
 with tempfile.TemporaryDirectory() as tmp,ExitStack() as stack:
    root=Path(tmp);home=root/'home';home.mkdir();team=root/'team';team.mkdir()
    for obj,key,val in [(store,'STORAGE',tmp),(store,'DB_PATH',str(root/'hub.sqlite3')),(store,'_ready',False),(store,'_tenant_ready',set()),(C,'HOME',str(home)),(C,'CFG',str(home/'config.json')),(A,'ACFG',str(home/'agent.json'))]:stack.enter_context(patch.object(obj,key,val))
    stack.enter_context(patch.dict(app.app.config,TESTING=True))
    owner=store.run("INSERT INTO members(name,role,token) VALUES('QA所有者','admin','qa-owner')")
    worker=store.run("INSERT INTO members(name,role,token) VALUES('QA成员','member','qa-member')")
    store.set_cfg('project_name','多项目验收 · 原始项目');store.set_cfg('team_name','隔离验收团队')
    for i in range(140):store.run("INSERT INTO messages(ts,member_id,kind,text) VALUES(?,?,'chat',?)",(time.time()+i,owner,'验收消息 '+str(i)+' · 这是团队对话内容。'))
    hub=make_server('127.0.0.1',0,app.app,threaded=True,request_handler=Quiet);threading.Thread(target=hub.serve_forever,daemon=True).start();stack.callback(hub.shutdown)
    base='http://127.0.0.1:'+str(hub.server_port)
    C.save({'hub':base,'token':'qa-owner','dir':str(team)})
    A.save_acfg(dict(A.DEFAULTS,llm_base='http://127.0.0.1:9/v1',llm_key='qa-placeholder'))
    studio=S.Studio(home);server=http.server.ThreadingHTTPServer(('127.0.0.1',0),S.Handler);server.studio=studio;studio.server=server
    threading.Thread(target=server.serve_forever,daemon=True).start();stack.callback(server.shutdown)
    report={};errors=[]
    with sync_playwright() as pw:
      browser=pw.chromium.launch(headless=True)
      page=browser.new_page(viewport={'width':1440,'height':1050},reduced_motion='reduce');page.on('pageerror',lambda e:errors.append(str(e)))
      page.goto(base+'/?t=qa-owner');page.locator('#project-picker').wait_for();page.locator('#msgs').get_by_text('验收消息 139',exact=False).wait_for()
      assert bottom(page,'#msgs')<5,bottom(page,'#msgs');report['web_latest_initial']=True
      assert page.locator('#project-agents').count()==1
      assert page.locator('#plan').is_visible() and not page.locator('#recoverNow').is_visible()
      page.locator('.track-panel .compact-menu>summary').click();assert page.locator('#recoverNow').is_visible()
      page.keyboard.press('Escape');assert not page.locator('#recoverNow').is_visible()
      page.locator('.top .compact-menu>summary').click();assert page.locator('#dl').is_visible() and page.locator('#deploy').is_visible()
      page.locator('#workspace-title').click();assert not page.locator('#dl').is_visible()
      report['web_single_entry_and_secondary_menu_keyboard']=True
      page.locator('#msgs').evaluate('(e)=>e.scrollTop=0');page.locator('#chatin').fill('未发送草稿')
      with store.tx() as db:db.execute("INSERT INTO messages(ts,member_id,kind,text) VALUES(?,?,'chat','滚动保持验收')",(time.time()+200,owner))
      page.wait_for_timeout(4500);assert page.locator('#chatin').input_value()=='未发送草稿';assert bottom(page,'#msgs')>100;report['web_history_and_draft_preserved']=True
      page.screenshot(path=str(OUT/'web-desktop.png'),full_page=True)
      page.locator('.top .compact-menu>summary').click();page.get_by_role('button',name='新建项目',exact=True).click();page.locator('#project-new [name=name]').fill('第二个团队项目');page.locator('#project-new [name=instructions]').fill('先完成接口，保持项目隔离');page.locator('#project-new button').click()
      page.locator('#project-picker').wait_for();page.wait_for_function("document.querySelector('#project-picker')?.selectedOptions[0]?.textContent.includes('第二个')")
      pid=page.locator('#project-picker').input_value();assert pid!='default';assert page.locator('#msgs').get_by_text('验收消息 139',exact=False).count()==0;report['web_create_select_isolated']=True
      page.locator('.top .compact-menu>summary').click();page.get_by_role('button',name='项目调控',exact=True).click();page.locator('#project-edit [name=state]').select_option('paused');page.locator('#project-edit [name=priority]').fill('1');page.locator('#project-edit button').click();page.wait_for_timeout(500)
      page.locator('#project-agents').click();page.get_by_role('heading',name='Agent 自主协同').wait_for();page.screenshot(path=str(OUT/'web-controls.png'),full_page=True);page.locator('.project-dialog [data-close]').click();report['web_project_pause_controls']=True
      page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(1000);page.screenshot(path=str(OUT/'web-mobile.png'),full_page=True)
      assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2');report['web_mobile_no_overflow']=True
      # Member web management includes self edit and own executor control.
      member=browser.new_page(viewport={'width':1200,'height':900});member.on('pageerror',lambda e:errors.append(str(e)))
      member.goto(base+'/?t=qa-member');member.locator('#project-picker').wait_for();assert member.locator('#new-team-project').count()==0
      member.locator('#teambtn').click();member.locator('form[data-mid="'+str(worker)+'"] input[name=skills]').fill('API验证');member.locator('form[data-mid="'+str(worker)+'"] button[type=submit]').click();member.wait_for_timeout(300)
      assert store.row('SELECT skills FROM members WHERE id=?',(worker,))['skills']=='API验证';report['web_member_self_management']=True
      local=browser.new_page(viewport={'width':1440,'height':1050});local.on('pageerror',lambda e:errors.append(str(e)))
      local.goto('http://127.0.0.1:'+str(server.server_port)+'/#'+studio.token);local.get_by_role('heading',name='多项目验收 · 原始项目',exact=True).wait_for()
      assert bottom(local,'#chat-scroll')<5;report['local_latest_initial']=True
      local.locator('#chat-scroll').evaluate('(e)=>e.scrollTop=0');local.get_by_label('团队消息',exact=True).fill('本机草稿');local.get_by_label('问云端 AI',exact=True).check();local.locator('details[data-disclosure=project-management]>summary').click();local.locator('[data-action=refresh-team]').click();local.wait_for_timeout(300)
      assert local.get_by_label('团队消息',exact=True).input_value()=='本机草稿';assert local.get_by_label('问云端 AI',exact=True).is_checked();assert bottom(local,'#chat-scroll')>100;report['local_history_draft_preserved']=True
      local.screenshot(path=str(OUT/'local-desktop.png'),full_page=True)
      assert local.locator('#team-project-picker').count()==1 and local.locator('[data-action=team-select-project]').count()==0
      assert not local.locator('[data-action=team-edit-project]').is_visible()
      summary=local.locator('details[data-disclosure=project-management]>summary');summary.click()
      local.evaluate('loadTeam()');local.wait_for_timeout(1200)
      assert local.locator('details[data-disclosure=project-management]').get_attribute('open') is not None
      assert local.locator('details[data-disclosure=project-management]>summary').evaluate('(e)=>e===document.activeElement')
      local.keyboard.press('Escape');assert not local.locator('[data-action=team-edit-project]').is_visible()
      report['local_project_selector_and_polling_menu_focus']=True
      local.locator('details[data-disclosure=project-management]>summary').click();local.locator('[data-action=team-manage]').click();local.get_by_role('heading',name='团队管理',exact=True).wait_for();local.locator('#team-settings-local').click();local.get_by_label('团队说明',exact=True).fill('网页与本地端共用权限');local.locator('#modal-form button[type=submit]').click();local.wait_for_timeout(300)
      assert store.conf()['team_brief']=='网页与本地端共用权限';report['local_team_management']=True
      local.locator('#team-project-picker').select_option(pid);local.get_by_role('heading',name='第二个团队项目',exact=True).wait_for();assert C.load()['project_id']==pid;assert C.load()['dir']!=str(team);report['local_project_directory_isolated']=True
      local.set_viewport_size({'width':390,'height':844});local.wait_for_timeout(350);local.screenshot(path=str(OUT/'local-mobile.png'),full_page=True);assert local.evaluate('document.documentElement.scrollWidth<=innerWidth+2');report['local_mobile_no_overflow']=True
      for width in (320,390,768,1024):
       page.set_viewport_size({'width':width,'height':844});page.wait_for_timeout(300)
       page.locator('.top .compact-menu>summary').click();assert page.locator('#dl').is_visible()
       assert page.locator('.top .menu-items').evaluate('(e)=>{const r=e.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth+2}')
       page.keyboard.press('Escape')
       local.set_viewport_size({'width':width,'height':844});local.wait_for_timeout(300)
       local.locator('details[data-disclosure=project-management]>summary').click()
       assert local.locator('[data-action=team-manage]').is_visible()
       assert local.locator('.project-strip .menu-items').evaluate('(e)=>{const r=e.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth+2}')
       local.keyboard.press('Escape')
       assert local.evaluate('document.documentElement.scrollWidth<=innerWidth+2')
      report['secondary_actions_reachable_at_320_390_768_1024']=True
      browser.close()
    report['browser_errors']=errors;assert not errors,errors
    (OUT/'browser-qa.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(report,ensure_ascii=False))
if __name__=='__main__':main()
