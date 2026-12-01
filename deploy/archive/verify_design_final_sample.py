"""One bounded visual review of the existing real-model sample; no source edits."""
import json
from pathlib import Path
import shutil
import sys
import threading

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT/'client'), str(HERE)]
import agent_design as D
import teamagent as A
from verify_design_model import credentials


def main():
    out = HERE/'backups/20261027/design-agent/real-model'
    work = out/'agent-sample-124937'
    task = {'id': 1, 'title': '完成有审美的中文团队协作工作台',
            'detail': '面向学生创作团队，清晰留白和字级，有辨识度；今日任务、成员、动态均为模拟数据。',
            'accept': '桌面1440与手机390无溢出；任务筛选、完成态、手机菜单可操作；有错误入口、键盘焦点和一致品牌。'}
    report = {'ok': False, 'real_model_called': False, 'fixture_data': 'simulated',
              'production_tasks_modified': False, 'cloud_repository_submission': False,
              'scope': 'one final review of current sample source'}
    try:
        design = D.DesignSession(work, task)
        design.capture({'entry': 'web/index.html', 'steps': [
            {'action': 'click', 'selector': '#menu-btn'}]}, lambda *_: None, threading.Event())
        report['browser'] = design.evidence
        for name in design.evidence['images']:
            shutil.copy2(name, out/Path(name).name)
        cfg = dict(credentials(), _design_review=True)
        report.update(model=cfg['model'], real_model_called=True)
        result, finish = A.llm_chat(cfg, design.review_messages(task), max_tokens=8000, deadline=180, tries=1)
        if finish == 'length':
            raise ValueError('视觉审阅输出截断')
        value = json.loads(result.strip().removeprefix('```json').removeprefix('```').removesuffix('```').strip())
        design.record_review(value)
        problems = design.completion_problems()
        report.update(ok=not problems, review=design.review, completion_problems=problems)
    except Exception as exc:
        report['error'] = str(exc)[:500]
    (out/'final-visual-verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: report.get(k) for k in ('ok', 'model', 'error', 'review')}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
