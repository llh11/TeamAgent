# 历史脚本，旧地址已停用（199.7.140.112 / 199.7.140.33 已退役，现用 https://www.teamagents.top）。
"""Bounded real-model design sample; no production tasks or repository mutations.

Uses the existing relay and quota. Model credentials remain in memory and are
never included in reports. All workspace data in this sample is fictional.
"""
import json
from pathlib import Path
import shutil
import sys
import threading
import time

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
OUT=HERE/'backups/20261027/design-agent/real-model'
sys.path[:0]=[str(ROOT/'client'),str(HERE)]
from backup_remote import remote
import agent_design as D
import teamagent as A


def credentials():
    source=r'''
import sqlite3,json
db=sqlite3.connect('/www/wwwroot/199.7.140.33/hub/storage/hub.sqlite3')
cfg={k:json.loads(v) for k,v in db.execute('SELECT key,value FROM config')}
key=db.execute("SELECT relay_key FROM members WHERE role='admin' ORDER BY id LIMIT 1").fetchone()[0]
db.close()
print(json.dumps({'llm_base':cfg['relay_url'].rstrip('/')+'/v1','llm_key':key,'model':cfg.get('default_model') or cfg.get('planner_model') or ''}))
'''
    return json.loads(remote(source))


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    work=OUT/time.strftime('sample-%H%M%S')
    work.mkdir()
    cfg={'dir':str(work)}
    acfg=credentials()
    task={'id':1,'title':'设计有辨识度的团队协作工作台','owns':['web/'],
          'detail':'仅在隔离目录制作单页自包含HTML/CSS/JS，不能请求外部资源或执行命令。面向中文学生创作团队，突出今日任务、成员协作和项目进度，风格清晰、有质感且避免默认卡片堆叠。所有内容标为模拟数据，不写真实名字。手机导航必须可展开，菜单按钮aria-label="展开导航"。包含空状态/加载/错误示例和可见键盘焦点。',
          'accept':'桌面1440与手机390均无溢出，字体层级、留白和品牌统一，手机菜单可操作，浏览器检查及看图审阅通过。'}
    agent=A.Agent(acfg,lambda _:None)
    session=D.DesignSession(work,task)
    seen=set()
    messages=[{'role':'system','content':A.SYSTEM+'\n'+D.GUIDE+'\n'+D.skill_text()},
              {'role':'user','content':json.dumps(task,ensure_ascii=False)+'\n这次先只返回design_brief字段，不写实现文件。后续会单独实现和预览。'}]
    report={'real_model_called':True,'model':acfg['model'],'fixture_data':'simulated',
            'production_tasks_modified':False,'cloud_repository_submission':False,
            'workspace':str(work),'calls':0,'reviews':[],'ok':False}
    try:
        report['calls']+=1
        brief_text,brief_finish=A.llm_chat(acfg,messages,max_tokens=4000,deadline=180,tries=1)
        if brief_finish=='length':
            raise ValueError('方案生成被截断')
        session.save_brief(A.extract_json(brief_text).get('design_brief'))
        messages.append({'role':'assistant','content':brief_text})
        messages.append({'role':'user','content':'按方案实现web/index.html完整文件，返回write字段，保持自包含，不超过9000字符。菜单按钮aria-label="展开导航"。本轮不需要run、done或preview。'})
        for attempt in range(2):
            report['calls']+=1
            text,finish=A.llm_chat(acfg,messages,max_tokens=8000,deadline=240,tries=1)
            if finish=='length':
                raise ValueError('模型生成被截断，未执行')
            act=A.extract_json(text)
            if 'design_brief' in act:
                session.save_brief(act['design_brief'])
            if not session.brief:
                raise ValueError('真实模型未给出完整方案')
            notes=[]
            wrote=agent.do_writes(cfg,task,act.get('write'),seen,notes)
            if notes or not wrote:
                raise ValueError('样例写入未通过：'+str(notes))
            session.capture({'entry':'web/index.html','steps':[{'action':'click','selector':'button[aria-label="展开导航"]'}]},A.is_dangerous,threading.Event())
            report['browser']=session.evidence
            if not session.evidence['ok']:
                verdict={'pass':False,'summary':'浏览器渲染检查未通过','findings':[{'severity':'high','issue':str(session.evidence['issues']),'fix':'修复渲染问题'}]}
            else:
                review_messages=session.review_messages(task)
                report['calls']+=1
                response,finish=A.llm_chat(acfg,review_messages,max_tokens=8000,deadline=180,tries=1)
                if finish=='length':
                    raise ValueError('真实视觉审阅被截断')
                verdict=json.loads(response.strip().removeprefix('```json').removeprefix('```').removesuffix('```').strip())
                session.record_review(verdict)
            report['reviews'].append(verdict)
            print(json.dumps({'attempt':attempt+1,'calls':report['calls'],'render_ok':session.evidence['ok'],'visual_pass':verdict['pass'],'summary':verdict['summary']},ensure_ascii=False),flush=True)
            if not session.completion_problems():
                report['ok']=True
                break
            messages.append({'role':'assistant','content':text})
            messages.append({'role':'user','content':[{'type':'text','text':'按以下实际审阅意见修正，返回完整write字段即可，不要重新定方案：'+json.dumps(verdict,ensure_ascii=False)}]+session.image_parts()})
        for path in session.evidence['images'] if session.evidence else []:
            shutil.copy2(path,OUT/Path(path).name)
        report['completion_problems']=session.completion_problems()
    except Exception as e:
        report['error']=str(e)[:500]
        print(json.dumps({'ok':False,'error':report['error']},ensure_ascii=False),flush=True)
    finally:
        (OUT/'verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'ok':report['ok'],'real_model_called':True,'calls':report['calls'],'model':report['model']},ensure_ascii=False))


if __name__=='__main__':main()
