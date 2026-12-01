"""Real model + real Agent loop/browser, with an isolated local hub boundary."""
import json
from pathlib import Path
import shutil
import sys
import time
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
OUT=HERE/'backups/20261027/design-agent/real-model'
sys.path[:0]=[str(ROOT/'client'),str(HERE)]
from verify_design_model import credentials
import teamagent as A
import teamctl as C


def main():
    work=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else OUT/time.strftime('agent-sample-%H%M%S')
    assert work.resolve().is_relative_to(OUT.resolve())
    work.mkdir(parents=True,exist_ok=True)
    cfg={'dir':str(work)}
    acfg=dict(credentials(),max_steps=16,allow_run=False)
    report={'real_model_called':True,'model':acfg['model'],'actual_agent_work_loop':True,
            'fixture_data':'simulated','production_tasks_modified':False,
            'hub_and_submission_boundary':'local_test_double','workspace':str(work),'ok':False}
    logs=[]
    def log(message):
        logs.append(message)
        print(message,flush=True)
    agent=A.Agent(acfg,log)
    snapshots={}
    def submit(cfg,task,message,touched=()):
        paths=C.local_files(str(work))
        count=0
        for rel,path in paths.items():
            if A.in_owns(rel,task['owns']):
                data=Path(path).read_bytes()
                count+=snapshots.get(rel)!=data
                snapshots[rel]=data
        return count,[],bool(snapshots)
    def dirty(cfg,task):
        return [rel for rel,path in C.local_files(str(work)).items() if A.in_owns(rel,task['owns']) and snapshots.get(rel)!=Path(path).read_bytes()]
    reports=[]
    def hub(cfg,path,body=None,**kw):
        if path.endswith('/progress'):reports.append(body)
        return {'ok':True}
    task={'id':1,'title':'完成有审美的中文团队协作工作台','assignee':1,'owns':['web/'],
          'detail':'面向学生创作团队的工作台，有辨识度、清晰留白和字级、今日任务与协作信息。必须写明所有数据是模拟数据。不用外部图片/字体/CDN。布局保持简洁，支持1440桌面和390手机，手机有可展开菜单。只在隔离目录开发，不执行命令。',
          'accept':'双端无溢出；关键按钮和手机菜单可点击；有空状态或错误提示入口及键盘焦点；真实截图和视觉审阅通过。'}
    if len(sys.argv)>1:
        task.update(retry=True,last_note='页面、样式和交互已完成，双端预览正常。上次视觉审阅因DeepSeek纯推理耗尽预算失败；执行器已为该模型的独立审阅接入非思考模式。请直接preview+design_review，修正真实发现后done。不要重写已有说明文件，说明不等于实际验收。')
    architecture='纯静态前端：web/index.html、web/styles.css、web/app.js。所有文件由本任务负责。每个文件控制在4000字符内，每步最多写1个文件，不要把全站放一个大文件。preview entry=web/index.html，附手机菜单点击步骤。先design_brief再编码，最后preview与design_review。测试为模拟数据，不调用外部API。'
    try:
        with patch.object(A,'hub',side_effect=hub),patch.object(agent,'pull'),patch.object(agent,'still_assigned',return_value=True),patch.object(agent,'push',side_effect=submit),patch.object(agent,'dirty_files',side_effect=dirty),patch.object(agent,'report_done',return_value=True):
            agent.work(cfg,task,architecture)
        report.update(ok=agent.stats['done']==1,calls=agent.stats['calls'],progress_reports=reports)
        folder=work/'.teamhub/design/1'
        latest=folder/'latest.json'
        review=folder/'review.json'
        if latest.exists():
            report['browser']=json.loads(latest.read_text(encoding='utf-8'))
            for name in report['browser']['images']:
                shutil.copy2(name,OUT/Path(name).name)
        if review.exists():report['review']=json.loads(review.read_text(encoding='utf-8'))
    except Exception as e:
        report['error']=str(e)[:500]
    report['logs']=logs
    (OUT/'agent-verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:report.get(k) for k in ('ok','calls','error','model')},ensure_ascii=False))


if __name__=='__main__':main()
