"""Browser acceptance against actual isolated hub + local Studio HTTP servers."""
import http.server,json,sys,tempfile,threading,time
from pathlib import Path
from unittest.mock import patch
from contextlib import ExitStack
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'hub'),str(ROOT/'client'),str(ROOT/'shared')]
import app,store,agent_studio as S,teamagent as A,teamctl as C,forge,commons
from shared.forge_engine import Forge
import subprocess,platform
from werkzeug.serving import make_server,WSGIRequestHandler
from playwright.sync_api import sync_playwright
OUT=ROOT/'deploy/backups/20261029/paper19';OUT.mkdir(parents=True,exist_ok=True)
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
    # Controlled fixture files exercise overflow, highlighting and HTML injection safety.
    content='const message = "<img src=x onerror=window.CODE_XSS=1>";\n// ' + 'long_source_'*400 + '\nconsole.log(message);'
    filename='src/'+('long_directory_'*6)+'/sample.js'
    store.run("INSERT INTO files(path,rev,content,size) VALUES(?,1,?,?)",(filename,content.encode(),len(content.encode())))
    
    for title,status,pct in [('统一任务调度接口','doing',45),('对齐网页与本地页面','todo',0),('验证项目分区和权限','review',100)]:store.run("INSERT INTO tasks(title,detail,status,progress,assignee,est_min) VALUES(?,?,?,?,?,?)",(title,'隔离验收任务，用于检查真实内容的排列与长页面阅读。',status,pct,owner,30))
    store.set_cfg('downgrade',{'below_cny':0,'model':'retained-model','future_flag':'preserved'})
    with app.app.test_client() as fixture:
     for i,t in enumerate(['qa-owner','qa-member']):
      node=str(i+1)*32;headers={'Authorization':'Bearer '+t}
      fixture.post('/api/agents/heartbeat',headers=headers,json={'node_id':node,'name':'验收设备 '+str(i+1),'version':'1.9'})
      fixture.post('/api/agent/ping',headers=headers,json={'node':node,'mode':'executor' if i==0 else 'studio','accepting':i==0})
     fixture.post('/api/agents/messages',headers={'Authorization':'Bearer qa-owner'},json={'recipient':worker,'text':'请确认接口边界。','topic':'question','nonce':'singlepage-qa'})
    # Two actual minimal command checks, clearly scoped to this acceptance fixture.
    method=dict(title='QA跨团队依赖方法',when='Python module 依赖检查',preconditions='仅验收夹具',steps=['运行最小断言'],validation='检查退出码',limits='非业务任务与模型执行验收',intent='repair',platform=platform.system())
    local_forge=Forge(root/'qa-forge.sqlite3','qa')
    for run in ('one','two'):
     check=subprocess.run([sys.executable,'-c','assert 6*7==42'],capture_output=True);assert check.returncode==0
     aid=local_forge.record(method,dict(run_id=run,task='QA assertion',status='done',outcome='checks_passed',checks=[dict(command='python assertion',exit=check.returncode)],environment=platform.system(),artifacts='',duration=.1,model_calls=0))
    forge.engine().ingest(local_forge.bundle(aid));forge.engine().review(aid,'active','qa')
    other='e'*32;other_token='tm_'+other+'_'+'f'*32
    (root/'teams'/other).mkdir(parents=True)
    with store.team_scope(other):store.run('INSERT INTO members(name,role,token) VALUES(?,?,?)',('第二团队','admin',other_token))
    report={};errors=[]
    with sync_playwright() as pw:
     browser=pw.chromium.launch(headless=True)
     page=browser.new_page(viewport={'width':1440,'height':960},reduced_motion='reduce');page.on('pageerror',lambda e:errors.append(str(e)))
     page.goto(base+'/?t=qa-owner');page.locator('#project-picker').wait_for()
     assert page.locator('#app').get_attribute('data-area')=='work'
     assert page.get_by_text('项目概览',exact=True).count()==0
     assert page.locator('.surface-nav button').count()==0;assert page.locator('.hub-sidebar').count()==0;assert page.locator('#msgs').is_visible() and page.locator('#cols').is_visible();page.screenshot(path=str(OUT/'web-tasks-desktop.png'),full_page=True)
     report['overview_removed_default_tasks']=True
     assert page.locator('#manage-code').is_visible() and page.locator('#manage-engine').is_visible();assert page.locator('#hub-main').is_visible();
     page.locator('#msgs').get_by_text('验收消息 139',exact=False).wait_for();assert bottom(page,'#msgs')<5
     page.locator('#msgs').evaluate('(e)=>e.scrollTop=0');page.locator('#chatin').fill('未发送草稿')
     with store.tx() as db:db.execute("INSERT INTO messages(ts,member_id,kind,text) VALUES(?,?,'chat','滚动保持验收')",(time.time()+200,owner))
     page.wait_for_timeout(4500);assert page.locator('#chatin').input_value()=='未发送草稿';assert bottom(page,'#msgs')>100
     report['web_chat_latest_draft_history']=True
     page.locator('#ftree button').click();page.locator('#vbody .hljs-keyword').wait_for()
     assert page.locator('#vbody').text_content()==content
     assert not page.evaluate('window.CODE_XSS');assert page.locator('#vbody img').count()==0
     assert page.locator('#vbody').evaluate('(e)=>e.scrollWidth>e.clientWidth')
     page.screenshot(path=str(OUT/'web-code-desktop.png'),full_page=True)
     for width in (320,390,768,1024,1440):
      page.set_viewport_size({'width':width,'height':844});page.wait_for_timeout(200)
      assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2'),('web code overflow',width)
      assert page.locator('#vbody').evaluate('(e)=>e.getBoundingClientRect().right<=innerWidth+2')
     page.screenshot(path=str(OUT/'web-code-wide.png'),full_page=True);page.set_viewport_size({'width':1440,'height':960})
     report['web_code_highlight_safe_contained_5_widths']=True
     page.locator('.coord-member').first.wait_for()
     assert page.locator('.project-dialog').is_visible()==False
     assert page.locator('.coord-member').count()==2 and page.locator('.coord-node').count()==0
     assert page.locator('.coord-agent-state.ready').count()==1
     assert page.locator('[data-coord-control]').count()==2
     page.locator('[data-coord-control="'+str(owner)+'"]').click();page.get_by_text('Agent 已暂停',exact=True).wait_for()
     assert page.locator('.coord-agent-state.ready').count()==0
     page.locator('[data-coord-control="'+str(owner)+'"]').click();page.locator('.coord-agent-state.ready').wait_for()
     page.screenshot(path=str(OUT/'web-coordination-desktop.png'),full_page=True)
     page.locator('[data-coord-control]').first.focus();page.keyboard.press('Tab');assert page.evaluate('document.activeElement!==document.body')
     page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(200);assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2');page.screenshot(path=str(OUT/'web-coordination-mobile.png'),full_page=True)
     report['web_singlepage_controls_keyboard_mobile']=True
     page.set_viewport_size({'width':1440,'height':960});page.locator('#setbtn').click();page.wait_for_function("document.getElementById('s_dg_model').value==='retained-model'")
     assert page.locator('#s_dg_limit').input_value()=='0' and page.locator('#s_dg_model').input_value()=='retained-model'
     assert page.get_by_text('低额度自动降级 JSON',exact=True).count()==0
     page.locator('#s_dg_limit').fill('1.25');page.locator('#s_dg_model').fill('economy-model');page.locator('#s_save').click();page.wait_for_timeout(500)
     saved=store.conf()['downgrade'];assert saved=={'below_cny':1.25,'model':'economy-model','future_flag':'preserved'},saved
     page.locator('#s_dg_limit').fill('0');page.locator('#s_dg_model').fill('');page.locator('#s_save').click();page.wait_for_timeout(400);assert store.conf()['downgrade']['model']=='' and store.conf()['downgrade']['below_cny']==0
     page.locator('#setbtn').click();report['downgrade_form_zero_and_config_compatibility']=True
     page.locator('[data-network-share]').click();page.locator('.network-publish').wait_for()
     assert page.locator('.network-publish textarea[name=steps]').get_attribute('readonly') is not None
     page.locator('.network-publish input[name=confirmed]').check();page.locator('.network-publish [type=submit]').click();page.locator('.network-result').get_by_text('已发布，其他团队 Agent 可按需检索。').wait_for()
     page.screenshot(path=str(OUT/'web-network-desktop.png'),full_page=True)
     peer=browser.new_page(viewport={'width':390,'height':844});peer.on('pageerror',lambda e:errors.append(str(e)))
     peer.goto(base+'/?t='+other_token);peer.locator('#project-picker').wait_for();peer.locator('[data-network-import]').click();peer.locator('[data-network-import]').get_by_text('已导入当前项目').wait_for()
     assert peer.evaluate('document.documentElement.scrollWidth<=innerWidth+2');peer.screenshot(path=str(OUT/'web-network-mobile.png'),full_page=True)
     report['cross_team_browser_publication_import']=True
     member=browser.new_page();member.on('pageerror',lambda e:errors.append(str(e)));member.goto(base+'/?t=qa-member');member.locator('#project-picker').wait_for();member.locator('.coord-member').first.wait_for();assert member.locator('[data-coord-control]').count()==1;assert member.locator('[data-coord-control]').get_attribute('data-coord-control')==str(worker)
     report['member_self_control_only']=True
     local=browser.new_page(viewport={'width':1440,'height':960},reduced_motion='reduce');local.on('pageerror',lambda e:errors.append(str(e)))
     local.goto('http://127.0.0.1:'+str(server.server_port)+'/#'+studio.token);local.locator('#team-project-picker').wait_for()
     assert local.get_by_text('项目概览',exact=True).count()==0 and local.locator('.team-tabs').count()==0
     assert local.locator('#nav').count()==0;assert local.locator('.sidebar').count()==0;assert local.locator('#chat-scroll').is_visible();local.screenshot(path=str(OUT/'local-tasks-desktop.png'),full_page=True)
     local.get_by_label('任务显示方式').select_option('board');assert local.locator('.status-board').count()==1;local.get_by_label('任务显示方式').select_option('list')
     local.locator('#chat-scroll').get_by_text('验收消息 139',exact=False).wait_for();assert bottom(local,'#chat-scroll')<5
     local.locator('#chat-scroll').evaluate('(e)=>e.scrollTop=0');local.get_by_label('团队消息',exact=True).fill('本机草稿');local.evaluate('loadTeam()');local.wait_for_timeout(500);assert local.get_by_label('团队消息',exact=True).input_value()=='本机草稿' and bottom(local,'#chat-scroll')>100
     report['local_unique_navigation_chat_history']=True
     local.locator('[data-action=team-file]').click();local.locator('#code-scroll .hljs-keyword').wait_for()
     assert local.locator('#code-scroll').text_content()==content;assert not local.evaluate('window.CODE_XSS')
     assert local.locator('#code-scroll').evaluate('(e)=>e.scrollWidth>e.clientWidth');local.screenshot(path=str(OUT/'local-code-desktop.png'),full_page=True)
     for width in (320,390,768,1024,1440):
      local.set_viewport_size({'width':width,'height':844});local.wait_for_timeout(200)
      assert local.evaluate('document.documentElement.scrollWidth<=innerWidth+2'),('local code overflow',width)
      assert local.locator('#code-scroll').evaluate('(e)=>e.getBoundingClientRect().right<=innerWidth+2')
     local.set_viewport_size({'width':390,'height':844});local.screenshot(path=str(OUT/'local-code-mobile.png'),full_page=True)
     report['local_code_highlight_safe_contained_5_widths']=True
     local.set_viewport_size({'width':1440,'height':960});local.locator('.experience-network [data-network-import]').wait_for()
     assert local.locator('#manage-forge .engine-about').count()==1;assert local.locator('#chat-scroll').is_visible() and local.locator('#manage-code').is_visible();local.locator('#manage-team>summary').click();local.get_by_text('团队资料',exact=True).wait_for();local.locator('#manage-settings>summary').click();assert local.get_by_text('团队资料',exact=True).is_visible()
     local.locator('#settings-form input[name=model]').fill('保留的设置草稿');local.locator('#manage-usage>summary').click();local.locator('#team-billing h3').wait_for();assert local.locator('#settings-form input[name=model]').input_value()=='保留的设置草稿';assert local.get_by_text('团队资料',exact=True).is_visible()
     local.locator('#forge-query input').fill('保留的引擎查询');local.evaluate('loadTeam()');local.wait_for_timeout(500);assert local.locator('#forge-query input').input_value()=='保留的引擎查询';assert local.locator('#settings-form input[name=model]').input_value()=='保留的设置草稿';local.screenshot(path=str(OUT/'local-network-desktop.png'),full_page=True)
     report['local_network_and_management_retention']=True
     local.locator('.coord-member').first.wait_for()
     assert local.locator('.coord-member').count()==2 and local.locator('[data-coord-control]').count()==2
     local.locator('[data-coord-control="'+str(worker)+'"]').click();local.get_by_text('Agent 已暂停',exact=True).wait_for();local.screenshot(path=str(OUT/'local-coordination-desktop.png'),full_page=True)
     report['local_coordination_controls']=True
     local.set_viewport_size({'width':390,'height':844});local.wait_for_timeout(200);assert local.evaluate('document.documentElement.scrollWidth<=innerWidth+2');local.screenshot(path=str(OUT/'local-coordination-mobile.png'),full_page=True)
     local.set_viewport_size({'width':1440,'height':960});local.locator('details[data-disclosure=project-management]>summary').click();local.locator('[data-action=team-new-project]').click();local.get_by_label('项目名称',exact=True).fill('第二项目');local.locator('#modal-form button[type=submit]').click();local.wait_for_timeout(400)
     projects=store.rows('SELECT id,name FROM projects');pid=next(p['id'] for p in projects if p['name']=='第二项目');local.locator('#team-project-picker').select_option(pid);local.wait_for_timeout(600);assert C.load()['project_id']==pid
     assert local.locator('[data-action=team-file]').count()==0
     report['local_new_project_and_code_isolation']=True
     browser.close()
    report['browser_errors']=errors;assert not errors,errors
    (OUT/'browser-qa.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(report,ensure_ascii=False))
if __name__=='__main__':main()
