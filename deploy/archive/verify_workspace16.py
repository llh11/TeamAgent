"""Real Chromium acceptance on isolated local data; no paid model or production mutations."""
import http.server
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest.mock import patch
import base64

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'deploy/backups/20261028/workspace16'
sys.path.insert(0,str(ROOT/'client'))
import agent_studio as S
import teamagent as A
import teamctl as C
from playwright.sync_api import sync_playwright


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);home=root/'home';home.mkdir();team=root/'team';team.mkdir()
        cfg={'hub':'http://127.0.0.1:9','token':'team-ui-test-secret','dir':str(team)}
        (home/'config.json').write_text(json.dumps(cfg))
        with patch.object(C,'HOME',str(home)),patch.object(C,'CFG',str(home/'config.json')),patch.object(A,'ACFG',str(home/'agent.json')):
            A.save_acfg(dict(A.DEFAULTS,llm_base='http://127.0.0.1:9/v1',llm_key='model-ui-test-secret',model='test-model'))
            studio=S.Studio(home);calls=[];now=time.time()
            members=[dict(id=1,name='林予',role='admin',online=True,device_online=True,running=1),dict(id=2,name='陈序',role='member',online=False,device_online=True,running=0),dict(id=3,name='周宁',role='member',online=True,device_online=True,running=2)]
            titles=['梳理产品信息层级与交互流程','实现团队工作区与任务调度','完成移动端适配与可访问性验收','统一组件规范与设计变量','核验数据接口和异常状态']
            tasks=[dict(id=n+1,title=titles[n%5]+(' · 长文本边界检查'*5 if n==99 else ''),assignee=[1,3,1][n%3],status=['doing','todo','blocked','review','done'][n%5],progress=[68,0,40,92,100][n%5],est_min=25+(n%4)*10,detail='此为界面验收测试资料。',accept='检查桌面、手机与错误状态。',owns=['src/area'+str(n)+'/'],deps=[],last_note='按当前约定继续实现',recovery_note='') for n in range(120)]
            overview=dict(project='TeamAgent · 协作工作区',remaining_min=142,duration_min=500,server_ts=now,started=True,percent=64.8,tasks=tasks,members=members,repo_rev=12,dispatch={'last_note':'自动调度：等待可接任务的 Agent'},deadline_ts=now+8520)
            def remote(path,body=None):
                calls.append((path,body))
                if path=='/api/overview':return {'ok':True,'overview':overview,'me':{'id':1,'name':'林予','role':'admin'},'team_id':'test'}
                if path=='/api/events':return {'ok':True,'events':[dict(id=n,member='周宁' if n%2 else None,ts=now-n*20,msg=['任务 #2 已同步进度，正在核验接口。','调度检查完成，陈序设备在线，但 Agent 尚未启动。','新的共享经验已通过审核。'][n%3]) for n in range(18)]}
                if path=='/api/chat' and body is None:return {'ok':True,'thinking':False,'messages':[dict(id=1,ts=now-30,member='周宁',kind='chat',text='新版团队工作区已同步，准备开始界面与交互检查。'),dict(id=2,ts=now-15,member=None,kind='ai',text='任务按可用 Agent 分配。设备保持连接的成员，需启动团队 Agent 后才能接任务。')]}
                if path=='/api/chat':return {'ok':True,'id':3,'job_id':None}
                if path=='/api/logs':return {'ok':True,'messages':[dict(id=1,ts=now,member='林予',text='已完成任务上下文同步，开始处理布局。',task_id=1)]}
                if path=='/api/repo/tree':return {'ok':True,'rev':12,'files':[{'path':'src/app.py','size':40},{'path':'web/index.html','size':40}]}
                if path.startswith('/api/repo/file'):return {'ok':True,'file':{'content_b64':base64.b64encode(b'print("local team workspace")\n# </code><img src=x onerror=alert(1)>').decode()}}
                if path=='/api/agents':return {'ok':True,'nodes':[dict(id='a'*32,member='周宁',member_id=3,name='Design Studio',version='1.6',online=True,agent_online=True)],'members':members,'me':1}
                if path.startswith('/api/agents/messages'):return {'ok':True,'messages':[]}
                if path=='/api/agents/experiences':return {'ok':True,'experiences':[],'can_review':True}
                if path=='/api/admin/recover':return {'ok':True,'moves':[],'waiting':[]}
                if path.endswith('/reassign'):return {'ok':True,'moves':[{'task':1}]}
                if path=='/api/budget':return {'ok':True,'budget':dict(spent=2.345678,left=97.654322,by_model=[dict(model='user-model',in_tok=1200,out_tok=600,cache_read_tok=450,cache_write_tok=200,cost=2.345678)],prices={'user-model':{'input':1,'output':2,'cache_read':.1}},statuses=[dict(billing_status='priced',calls=12)])}
                raise ValueError('Unhandled test route '+path)
            studio.remote=remote
            class Alive:
                def is_alive(self):return True
            agent=studio.make_agent('team');studio.team=agent;studio.threads[agent.parent_id]=Alive()
            for n in (1,2,3):
                agent.children[n]=dict(id='child-fixture-'+str(n),parent_id=agent.parent_id,task_id=n,title=titles[n-1],status='doing' if n==1 else 'done',progress=65 if n==1 else 100)
                studio.event('team',dict(kind='log',parent_id=agent.parent_id,child_id=agent.children[n]['id'],task_id=n,ts=now,text='测试执行记录 '+str(n)))
            server=http.server.ThreadingHTTPServer(('127.0.0.1',0),S.Handler);server.studio=studio;studio.server=server
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                with sync_playwright() as p:
                    browser=p.chromium.launch(headless=True);page=browser.new_page(viewport={'width':1440,'height':1050},reduced_motion='reduce')
                    errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.on('console',lambda m:errors.append(m.text) if m.type=='error' else None)
                    page.goto(f'http://127.0.0.1:{server.server_port}/#'+studio.token)
                    page.get_by_role('heading',name=overview['project'],exact=True).wait_for()
                    assert page.locator('.team-task').count()==120
                    assert page.locator('.team-activity').bounding_box()['y']<page.locator('.team-task-panel').bounding_box()['y']+50
                    page.screenshot(path=str(OUT/'team-desktop.png'),full_page=True)
                    page.locator('#tasks-scroll').evaluate('(e)=>e.scrollTop=4000');page.locator('[data-action="refresh-team"]').click();page.wait_for_timeout(250)
                    assert page.locator('#tasks-scroll').evaluate('(e)=>e.scrollTop')>=3900
                    page.get_by_role('tab',name='任务清单',exact=True).click();page.locator('[data-action="team-reassign"]').first.click()
                    assert '陈序' not in page.locator('#modal-form select').inner_text()
                    page.locator('#modal-form select').select_option('3');page.get_by_role('button',name='重新分配',exact=True).click();page.wait_for_timeout(200)
                    assert any(body and body.get('assignee')==3 for path,body in calls if path.endswith('/reassign'))
                    page.get_by_role('tab',name='状态看板',exact=True).click();page.screenshot(path=str(OUT/'team-board.png'),full_page=True)
                    page.get_by_role('tab',name='团队对话',exact=True).click();page.get_by_label('团队消息',exact=True).fill('请核验 #1 的进度')
                    page.wait_for_timeout(7600);assert page.get_by_label('团队消息',exact=True).input_value()=='请核验 #1 的进度'
                    page.get_by_label('问云端 AI',exact=True).check();page.get_by_role('button',name='发送',exact=False).click();page.wait_for_timeout(250)
                    assert any(path=='/api/chat' and body and body['ask_ai'] for path,body in calls)
                    page.get_by_role('tab',name='团队代码',exact=True).click();page.get_by_role('button',name='src/app.py',exact=True).click()
                    page.get_by_text('print("local team workspace")',exact=False).wait_for();assert page.locator('.code-preview img').count()==0
                    page.screenshot(path=str(OUT/'team-code.png'),full_page=True)
                    page.get_by_role('button',name='用量',exact=False).click();page.get_by_text('缓存读 450',exact=False).wait_for();page.get_by_role('button',name='关闭对话框').click()
                    page.get_by_role('button',name='Agent 运行',exact=True).click();page.get_by_label('筛选Agent日志').select_option('child-fixture-3');assert page.locator('#logs .log-line').count()==1
                    page.get_by_role('button',name='个人',exact=True).click();page.get_by_role('button',name='新建项目',exact=False).click()
                    page.get_by_label('项目名称',exact=True).fill('个人创作空间');page.get_by_label('本地项目目录',exact=True).fill(str(root/'personal'))
                    page.get_by_role('button',name='创建项目',exact=True).click();page.get_by_role('heading',name='个人创作空间',exact=True).wait_for()
                    page.get_by_role('button',name='添加任务',exact=False).first.click();page.get_by_label('任务目标',exact=True).fill('处理Python文本')
                    page.get_by_label('任务说明',exact=True).fill('创建result.txt并运行校验');page.get_by_label('验收标准',exact=True).fill('result.txt存在')
                    page.locator('#modal-form').get_by_role('button',name='添加任务',exact=True).click();page.get_by_role('heading',name='处理Python文本').wait_for()
                    command='py -3.12 -c "from pathlib import Path; assert Path(\'result.txt\').read_text()==\'verified\'; print(\'checked\')"' if sys.platform=='win32' else 'python3 -c "from pathlib import Path; assert Path(\'result.txt\').read_text()==\'verified\'; print(\'checked\')"'
                    model={'say':'保存文本并运行Python文件校验','write':[{'path':'result.txt','content':'verified'}],'run':[command],'done':True}
                    with patch.object(A,'llm_chat',return_value=(json.dumps(model),'stop')):
                        page.get_by_role('button',name='开始执行',exact=True).click();page.get_by_text('已保存本地快照',exact=True).wait_for(timeout=15000)
                    assert (root/'personal/result.txt').read_text()=='verified'
                    page.screenshot(path=str(OUT/'personal-project.png'),full_page=True)
                    page.get_by_role('button',name='经验与技能',exact=True).click();page.get_by_role('heading',name='执行复盘 · 处理Python文本',exact=True).wait_for()
                    assert any(x['kind']=='skill' for x in studio.memory.list()),studio.memory.list()
                    page.screenshot(path=str(OUT/'shared-learning.png'),full_page=True)
                    page.get_by_role('button',name='团队',exact=True).click();page.get_by_role('button',name='经验与技能',exact=True).click()
                    page.get_by_role('heading',name='执行复盘 · 处理Python文本',exact=True).wait_for()
                    page.get_by_role('button',name='设置',exact=True).click();page.get_by_label('模型名称',exact=True).fill('test-model-2');page.get_by_role('button',name='保存设置',exact=False).click()
                    page.get_by_text('设置已保存',exact=True).wait_for();assert A.load_acfg()['llm_key']=='model-ui-test-secret';assert C.load()['token']=='team-ui-test-secret'
                    page.get_by_role('button',name='团队概览',exact=True).click();page.get_by_role('tab',name='项目概览',exact=True).click()
                    page.set_viewport_size({'width':390,'height':844})
                    for name in ['项目概览','任务清单','状态看板','团队对话','本地动态','团队代码']:
                        page.get_by_role('tab',name=name,exact=True).click();page.wait_for_timeout(120)
                        assert not page.evaluate('document.documentElement.scrollWidth>innerWidth+2'),name
                    page.get_by_role('tab',name='项目概览',exact=True).click();page.screenshot(path=str(OUT/'team-mobile.png'),full_page=True)
                    for name in ['Agent 运行','Agent 互通','经验与技能','设计工坊','设置']:
                        page.get_by_role('button',name=name,exact=True).click();page.wait_for_timeout(200)
                        assert not page.evaluate('document.documentElement.scrollWidth>innerWidth+2'),name
                    page.get_by_role('button',name='个人',exact=True).click();page.wait_for_timeout(150);assert not page.evaluate('document.documentElement.scrollWidth>innerWidth+2')
                    # Offline reads use this team's persisted snapshot, with writes disabled.
                    studio.team_cache=None;studio.remote=lambda *a,**k:(_ for _ in ()).throw(ValueError('isolated offline test'))
                    assert studio.team_snapshot()['offline']
                    page.get_by_role('button',name='团队',exact=True).click()
                    page.get_by_text('离线缓存 · 仅查看',exact=False).wait_for()
                    assert page.locator('#team-chat-form button[type=submit]').is_disabled()
                    assert not errors,errors
                    page.goto('about:blank');page.close()
                    browser.close()
                    report=dict(ok=True,real_chromium=True,synthetic_team_data=True,stubbed_model=True,real_personal_command=True,long_tasks=120,
                                mobile_views=12,team_chat_and_admin_reassign=True,device_only_member_excluded=True,code_xss_escaped=True,
                                draft_preserved_during_refresh=True,offline_cache=True,personal_experience_visible_in_team=True,
                                automatic_experience_and_skill=True,credentials_preserved=True,console_errors=errors)
                    (OUT/'local-verification.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report))
            finally:
                for a in studio.agents.values():a.stop.set()
                server.shutdown();server.server_close()

if __name__=='__main__':main()
