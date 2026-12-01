"""本地验收项目性质: 开发项目不显示论文模块、任务清单展示编程任务; 科研项目显示论文工作区。截图与浏览器错误记录到报告。"""
import json, os, sys, tempfile, threading, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'deploy' / 'backups' / '20261103' / 'papers'
OUT.mkdir(parents=True, exist_ok=True)
os.environ['CLOUDPIVOT_STORAGE'] = tempfile.mkdtemp()
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT), str(ROOT / 'shared')]
import app, store  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402
import logging; logging.getLogger('werkzeug').setLevel(logging.ERROR)
from playwright.sync_api import sync_playwright  # noqa: E402

store.run('INSERT INTO members(name,role,token,skills,created_at) VALUES(?,?,?,?,?)', ('组长', 'admin', 'tm_lead', '后端', time.time()))
store.set_cfg('project_name', '主站开发')
store.run("INSERT INTO tasks(title,detail,assignee,est_min,deps,owns,accept,created_at) VALUES('实现登录接口','',1,30,'[]','[\"api/\"]','',?)", (time.time(),))
srv = make_server('127.0.0.1', 8793, app.app, threaded=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
errors, report = [], {}
with sync_playwright() as pw:
    b = pw.chromium.launch()
    p = b.new_page(viewport={'width': 1440, 'height': 1000})
    p.on('pageerror', lambda e: errors.append(str(e)))
    p.on('console', lambda m: m.type == 'error' and errors.append(m.text))
    p.goto('http://127.0.0.1:8793/?t=tm_lead'); p.wait_for_selector('#app:not([hidden]) .trow')
    report['dev_research_hidden'] = p.locator('#research-workspace').is_hidden()
    report['dev_paper_tab'] = p.locator('.tool-tab[data-tool="papers"]').count()
    report['dev_task'] = p.locator('.task-panel .trow').first.inner_text()
    report['dev_plan_button'] = p.locator('#plan').inner_text()
    p.screenshot(path=str(OUT / 'dev-project.png'))
    # 新建科研项目: 自带论文与章节模板
    p.locator('.top .compact-menu summary').click(); p.click('#new-team-project')
    f = p.locator('#project-new'); f.locator('[name=name]').fill('交通流预测论文'); f.locator('[name=kind]').select_option('research')
    f.locator('[name=brief]').fill('提出时空图模型，在 PEMS04 上验证')
    f.locator('button').click()
    p.wait_for_selector('#research-workspace:not([hidden]) .px-sections tbody tr')
    report['research_sections'] = p.locator('.px-sections tbody tr').count()
    report['research_plan_button'] = p.locator('#plan').inner_text()
    report['research_task_title'] = p.locator('.task-panel h2').inner_text()
    p.screenshot(path=str(OUT / 'research-project.png'))
    b.close()
report['errors'] = errors
print(json.dumps(report, ensure_ascii=False, indent=1))
(OUT / 'project-kinds.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
srv.shutdown()
