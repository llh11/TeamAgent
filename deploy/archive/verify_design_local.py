"""Real browser/tool-loop evidence; model verdicts in tests are explicitly stubbed."""
import json
from pathlib import Path
import shutil
import sys
import threading

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'client'),str(ROOT/'tests')]
import agent_design as design
import teamagent
from test_agent_design import BRIEF


def main():
    output=ROOT/'deploy/backups/20261027/design-agent'
    work=output/'preview-fixture'
    (work/'web').mkdir(parents=True,exist_ok=True)
    shutil.copy2(ROOT/'tests/fixtures/design-review.html',work/'web/index.html')
    task={'id':1,'title':'本地视觉工具验收样例','owns':['web/']}
    session=design.DesignSession(work,task)
    session.save_brief(BRIEF)
    session.capture({'entry':'web/index.html','steps':[{'action':'click','selector':'button[aria-label="展开导航"]'}]},teamagent.is_dangerous,threading.Event())
    report={**session.evidence,'fixture_is_simulated':True,'paid_model_called':False,'visual_model_verdict':'not_run','screenshot_alone_does_not_pass_gate':bool(session.completion_problems())}
    for path in report['images']:
        shutil.copy2(path,output/Path(path).name)
    report['images']=[str(output/Path(path).name) for path in report['images']]
    (output/'local-visual-verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:report[k] for k in ('ok','issues','fixture_is_simulated','paid_model_called','visual_model_verdict','screenshot_alone_does_not_pass_gate')},ensure_ascii=False))
    assert report['ok'] and report['screenshot_alone_does_not_pass_gate']


if __name__=='__main__':main()
