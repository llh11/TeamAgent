"""A bounded paid-model sample through the actual personal Agent + design loop."""
import json
from pathlib import Path
import sys
import time
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'client'),str(ROOT/'deploy')]
from verify_design_model import credentials
from agent_local import Projects,PersonalAgent
from agent_memory import clean
import teamctl as C
import teamagent as A

OUT=ROOT/'deploy/backups/20261027/studio-upgrade/real-model'
def main():
    OUT.mkdir(parents=True,exist_ok=True)
    work=OUT/time.strftime('personal-%H%M%S');home=work/'private-home';home.mkdir(parents=True)
    acfg=dict(credentials(),max_steps=10,allow_run=False,design_preferences='编辑式排版与清楚的操作层级，避免花哨装饰。')
    report={'real_model_called':True,'model':acfg['model'],'actual_personal_agent':True,'synthetic_data':True,'production_tasks_modified':False,'team_messages_sent':False,'ok':False,'workspace':str(work/'project')}
    logs=[]
    def log(x):logs.append(clean(x));print(clean(x),flush=True)
    with patch.object(C,'HOME',str(home)),patch.object(C,'CFG',str(home/'config.json')):
        projects=Projects(home);pid=projects.create('设计样例',str(work/'project'))
        ident=projects.add_task(pid,'设计个人阅读清单网页界面',
            '做一个精致但简洁的中文阅读清单单页，三条模拟书目，标题、作者、进度与一个清晰主操作。支持筛选未读/全部；当筛选没有结果时显示空状态。所有数据明确标注模拟。只写index.html一个自包含文件（内嵌CSS/JS），不要外部图片或字体，不运行命令。先ls/read现有文件，design_brief后写实现；preview entry=index.html，用steps点击过滤按钮，最后独立design_review。不要把页面变成多层大卡片面板，主内容是好排版的阅读列表。',
            '桌面和手机无溢出；过滤按钮实际改变列表或呈现空状态；字级、留白和焦点清晰；真实双端预览、交互和视觉审阅通过；最终保存本地快照。')
        agent=PersonalAgent(acfg,log,projects,ident)
        agent.execute()
        report.update(ok=projects.task(ident)['status']=='done',task=projects.task(ident),calls=agent.stats['calls'],logs=logs)
        folder=work/'project/.teamhub/design'/str(ident)
        for name,key in [('latest.json','browser'),('review.json','review')]:
            if (folder/name).is_file():report[key]=json.loads((folder/name).read_text(encoding='utf-8'))
    (OUT/'verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:report.get(k) for k in ('ok','calls','model')},ensure_ascii=False))
if __name__=='__main__':main()
