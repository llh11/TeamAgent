"""One bounded, real image review of the actual personal-Agent sample."""
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'client'),str(ROOT/'deploy')]
import teamagent as A
import agent_design as D
from verify_studio_model import OUT
from verify_design_model import credentials

if __name__=='__main__':
    report=json.loads((OUT/'verification.json').read_text(encoding='utf-8'))
    task=report['task'];task['accept']=task.get('accept','桌面手机排版清晰、过滤与空状态正常')
    session=D.DesignSession(report['workspace'],task);session.evidence=report['browser']
    result={'actual_model':True,'sample_agent_status':task['status'],'ok':False}
    try:
        text,finish=A.llm_chat(dict(credentials(),_design_review=True),session.review_messages(task),max_tokens=8000,deadline=150,tries=1)
        if finish=='length':raise ValueError('视觉审阅被截断')
        value=json.loads(text.strip().removeprefix('```json').removeprefix('```').removesuffix('```').strip());session.record_review(value)
        result.update(ok=value['pass'],review=value)
    except Exception as e:result['error']=str(e)[:400]
    (OUT/'independent-review.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False))
