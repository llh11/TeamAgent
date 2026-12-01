"""本地验收新用户上手: 注册 -> 欢迎页上手说明 -> 选择科研项目并写目标 -> 新手引导(含上手清单与论文工作区) -> 上手清单状态。
平台额度为 0 与已设定两种情况各看一次。记录截图与浏览器错误。"""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'deploy' / 'backups' / '20261103' / 'newuser'
OUT.mkdir(parents=True, exist_ok=True)
TMP = tempfile.mkdtemp()
os.environ['CLOUDPIVOT_STORAGE'] = TMP
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT), str(ROOT / 'shared')]
import app, store, admin  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402
import logging; logging.getLogger('werkzeug').setLevel(logging.ERROR)
from playwright.sync_api import sync_playwright  # noqa: E402

store.run("INSERT INTO members(name,role,token,relay_key,budget_cny,created_at) VALUES('原管理员','admin','tm_old','rk_old',100,?)", (time.time(),))
store.set_cfg('relay_url', 'http://relay.example'); store.set_cfg('relay_secret', 'platform-secret')
admin.relay_call = lambda path, body=None: {}
srv = make_server('127.0.0.1', 8796, app.app, threaded=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = 'http://127.0.0.1:8796'
errors, report = [], {}
with sync_playwright() as pw:
    b = pw.chromium.launch()
    p = b.new_page(viewport={'width': 1440, 'height': 1000})
    p.on('pageerror', lambda e: errors.append(str(e)))
    p.on('console', lambda m: m.type == 'error' and not any(f'status of {x}' in m.text for x in (401, 403)) and errors.append(m.text))
    p.goto(BASE + '/app'); p.wait_for_selector('#login:not([hidden])')
    p.click('[data-auth="signup"]'); p.fill('#accountUser', 'newbie'); p.fill('#accountName', '小李'); p.fill('#accountPass', 'password1234'); p.click('#accountSubmit')
    p.wait_for_selector('#welcome:not([hidden]) .wl-guide')
    report['welcome_steps'] = p.locator('.wl-steps li').count()
    report['guide_items'] = p.locator('.wl-guide li').count()
    p.wait_for_timeout(2500)
    p.screenshot(path=str(OUT / 'welcome.png'), full_page=True)
    f = p.locator('[data-wl="create"]')
    f.locator('[name=name]').fill('交通流预测课题组')
    f.locator('input[name=kind][value=research]').check()
    f.locator('[name=brief]').fill('研究时空图模型在交通流预测上的效果，投稿 IEEE TITS')
    f.locator('button').click()
    p.wait_for_selector('.tour.in')
    titles = []
    for i in range(20):
        p.wait_for_timeout(500)
        if not p.locator('.tour #tourTitle').count():
            break
        titles.append(p.locator('#tourTitle').inner_text())
        if titles[-1] == '论文工作区':
            p.screenshot(path=str(OUT / 'tour-research.png'))
        p.click('.tour-next')
    report['tour'] = titles
    p.wait_for_selector('#getting-started li')
    report['checklist_zero_quota'] = p.locator('#getting-started').inner_text().replace('\n', ' | ')[:400]
    report['research_workspace_visible'] = p.locator('#research-workspace').is_visible()
    report['sections'] = p.locator('#research-workspace .px-sections tbody tr').count()
    p.screenshot(path=str(OUT / 'dashboard.png'))
    # 网站管理员设定试用额度后, 清单显示平台模型可用
    store.set_cfg('platform_trial_cny', 20)
    p.reload(); p.wait_for_selector('#getting-started li')
    p.wait_for_function("document.getElementById('getting-started').textContent.includes('剩余额度')", timeout=40000)
    report['checklist_with_quota'] = p.locator('#getting-started li').first.inner_text().replace('\n', ' | ')
    p.locator('#getting-started').screenshot(path=str(OUT / 'checklist.png'))
    m = b.new_page(viewport={'width': 390, 'height': 844})
    m.on('pageerror', lambda e: errors.append(str(e)))
    m.context.add_cookies(p.context.cookies())
    m.goto(BASE + '/app'); m.wait_for_timeout(2500)
    m.screenshot(path=str(OUT / 'mobile.png'))
    b.close()
report['errors'] = errors
(OUT / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
print(json.dumps(report, ensure_ascii=False, indent=1))
srv.shutdown()
