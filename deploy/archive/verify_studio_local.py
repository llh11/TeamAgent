"""Real Chromium UI verification against an isolated Studio and synthetic team data."""
import http.server
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'deploy/backups/20261027/studio-upgrade'
sys.path.insert(0,str(ROOT/'client'))
import agent_design as D
import agent_studio as S
import teamagent as A
import teamctl as C
from playwright.sync_api import sync_playwright


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);home=root/'home';home.mkdir();team=root/'team';team.mkdir()
        (home/'config.json').write_text(json.dumps({'hub':'http://127.0.0.1:9','token':'team-ui-test-secret','dir':str(team)}))
        with patch.object(C,'HOME',str(home)),patch.object(C,'CFG',str(home/'config.json')),patch.object(A,'ACFG',str(home/'agent.json')):
            A.save_acfg(dict(A.DEFAULTS,llm_base='http://127.0.0.1:9/v1',llm_key='model-ui-test-secret',model='test-model'))
            studio=S.Studio(home)
            class Alive:
                def is_alive(self):return True
            agent=studio.make_agent('team');studio.team=agent;studio.threads[agent.parent_id]=Alive()
            for n,title,pct,status in [(101,'构建项目概览与核心交互',72,'doing'),(102,'整理数据接口与组件规范',100,'done'),(103,'检查移动端菜单与错误状态',35,'blocked')]:
                agent.children[n]=dict(id='child-fixture-'+str(n),parent_id=agent.parent_id,task_id=n,title=title,progress=pct,status=status,scope='team')
                studio.event('team',dict(kind='log',parent_id=agent.parent_id,child_id=agent.children[n]['id'],task_id=n,ts=time.time()-20+n-101,text=['已完成基础布局，正在验证关键交互。','接口规范已保存，组件命名保持一致。','发现窄屏导航溢出，等待修正后重新检查。'][n-101]))
            node=dict(id='a'*32,member='林予',member_id=2,name='Design Studio',version='1.5',online=True,children=[])
            def remote(path,body=None):
                if path.startswith('/api/agents/messages'):return {'ok':True,'messages':[dict(id=1,sender=2,sender_name='林予',recipient=1,topic='handoff',text='测试资料：组件采用统一间距与字级，手机端菜单已补充键盘焦点。',task_id=102,ts=time.time())]}
                if path=='/api/agents/experiences':return {'ok':True,'experiences':[],'can_review':True}
                return {'ok':True,'nodes':[node],'members':[dict(id=1,name='当前成员',role='admin'),dict(id=2,name='林予',role='member')],'me':1}
            studio.remote=remote
            server=http.server.ThreadingHTTPServer(('127.0.0.1',0),S.Handler);server.studio=studio;studio.server=server
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                with sync_playwright() as p:
                    browser=p.chromium.launch(headless=True)
                    page=browser.new_page(viewport={'width':1440,'height':1000},device_scale_factor=1,reduced_motion='reduce')
                    errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                    page.on('console',lambda m:errors.append(m.text) if m.type=='error' else None)
                    page.goto(f'http://127.0.0.1:{server.server_port}/#'+studio.token);page.get_by_role('heading',name='让想法，开始执行。').wait_for()
                    page.screenshot(path=str(OUT/'studio-desktop.png'),full_page=True)
                    assert page.locator('.child-row').count()==3
                    page.get_by_label('筛选Agent日志').select_option('child-fixture-103');assert page.locator('#logs .log-line').count()==1
                    page.get_by_role('button',name='用量',exact=False).click();page.get_by_role('heading',name='本次运行用量').wait_for();page.get_by_role('button',name='关闭对话框').click()
                    page.get_by_role('button',name='个人项目',exact=True).click();page.get_by_role('button',name='新建项目',exact=False).click()
                    page.get_by_label('项目名称',exact=True).fill('我的创作空间');page.get_by_label('本地项目目录',exact=True).fill(str(root/'personal'))
                    page.get_by_role('button',name='创建项目',exact=True).click();page.get_by_role('heading',name='我的创作空间',exact=True).wait_for()
                    page.get_by_role('button',name='添加任务',exact=False).first.click()
                    page.get_by_label('任务目标',exact=True).fill('整理项目说明');page.get_by_label('任务说明',exact=True).fill('生成一个简洁的文本文件');page.get_by_label('验收标准',exact=True).fill('result.txt 包含 studio verified')
                    page.locator('#modal-form').get_by_role('button',name='添加任务',exact=True).click();page.get_by_role('heading',name='整理项目说明').wait_for()
                    assert studio.projects.tasks()[0]['status']=='queued'
                    with patch.object(A,'llm_chat',return_value=(json.dumps({'say':'已写入测试文本','write':[{'path':'result.txt','content':'studio verified'}],'done':True}),'stop')):
                        page.get_by_role('button',name='开始执行',exact=True).click()
                        page.get_by_text('已保存本地快照',exact=True).wait_for(timeout=10000)
                    assert (root/'personal/result.txt').read_text()=='studio verified'
                    page.screenshot(path=str(OUT/'studio-projects.png'),full_page=True)
                    page.get_by_role('button',name='团队互通',exact=True).click();page.get_by_text('Design Studio',exact=False).wait_for()
                    page.screenshot(path=str(OUT/'studio-exchange.png'),full_page=True)
                    page.get_by_role('button',name='经验库',exact=True).click();page.get_by_role('button',name='记录经验',exact=False).first.click()
                    for label,value in [('标题','验证布局的经验'),('问题','手机端列表溢出'),('解决方法','使用minmax(0,1fr)'),('验证记录','测试夹具390px检查通过'),('适用边界','只适用本次CSS布局')]:page.get_by_label(label,exact=True).fill(value)
                    page.get_by_role('button',name='保存',exact=True).click();page.get_by_role('heading',name='验证布局的经验').wait_for()
                    page.get_by_role('button',name='设计工坊',exact=True).click();page.get_by_text('资料已就绪',exact=False).first.wait_for()
                    page.screenshot(path=str(OUT/'studio-design.png'),full_page=True)
                    page.get_by_role('button',name='设置',exact=True).click();page.get_by_label('模型名称',exact=True).fill('new-test-model');page.get_by_role('button',name='保存设置',exact=False).click()
                    page.get_by_text('设置已保存',exact=True).wait_for();assert A.load_acfg()['llm_key']=='model-ui-test-secret';assert C.load()['token']=='team-ui-test-secret'
                    page.set_viewport_size({'width':390,'height':844})
                    for name in ('工作台','个人项目','团队互通','经验库','设计工坊','设置'):
                        page.get_by_role('button',name=name,exact=True).click();page.wait_for_timeout(300)
                        assert not page.evaluate('document.documentElement.scrollWidth>innerWidth+2'),name+' mobile overflow'
                    page.get_by_role('button',name='工作台',exact=True).click();page.wait_for_timeout(200)
                    page.screenshot(path=str(OUT/'studio-mobile.png'),full_page=True)
                    assert not errors,errors
                    browser.close()
                    report={'ok':True,'real_browser':True,'synthetic_team_data':True,'model_stubbed':True,'paid_model_called':False,
                            'desktop':[1440,1000],'mobile':[390,844],'all_six_mobile_views_no_overflow':True,'console_errors':errors,
                            'personal_task_executed_and_saved':True,'subagent_log_filter':True,'settings_secrets_preserved':True,
                            'projects_memory_exchange_design_settings_usage_interactions':True}
                    (OUT/'local-verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
                    print(json.dumps(report))
            finally:
                for a in studio.agents.values():a.stop.set()
                server.shutdown();server.server_close()

if __name__=='__main__':main()
