"""本地验收网站管理后台与宣传页: 临时 hub, 中转调用打桩; 浏览器走完 登录 -> 认领网站管理员 -> 设置平台额度 -> 调整团队 ->
新团队设置页显示平台模型状态 -> 宣传页科研板块与常见问题。记录截图与浏览器错误。"""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'deploy' / 'backups' / '20261103' / 'platform'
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
store.set_cfg('prices', {'gpt-x': {'input': 2, 'output': 8, 'enabled': True}})
calls = []
admin.relay_call = lambda path, body=None: calls.append((path, body)) or {'upstream_url': 'https://api.platform.example/v1', 'has_key': True, 'key_tail': 'abcd',
                                                                        'models': ['gpt-x'], 'default_model': 'gpt-x', 'billing_pending': 0}
srv = make_server('127.0.0.1', 8795, app.app, threaded=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = 'http://127.0.0.1:8795'
c = app.app.test_client()
c.post('/api/accounts/register', json=dict(username='alice', name='甲', password='test-password-long'))
team = c.post('/api/accounts/teams', json=dict(name='量子课题组')).json
c.post('/api/accounts/register', json=dict(username='siteop', name='网站运维', password='test-password-long'))
Path(TMP, 'site-admin.code').write_text('claim-2026')
errors, report = [], {}
with sync_playwright() as pw:
    b = pw.chromium.launch()
    p = b.new_page(viewport={'width': 1440, 'height': 1000})
    p.on('pageerror', lambda e: errors.append(str(e)))
    p.on('console', lambda m: m.type == 'error' and not any(f'status of {x}' in m.text for x in (401, 403)) and errors.append(m.text))
    p.goto(BASE + '/platform')
    p.wait_for_selector('#pf-login:not([hidden])')
    p.fill('#pf-login-form [name=username]', 'siteop'); p.fill('#pf-login-form [name=password]', 'test-password-long')
    p.click('#pf-login-form button')
    p.wait_for_selector('#pf-claim:not([hidden])')
    p.fill('#pf-claim-form [name=code]', 'claim-2026'); p.click('#pf-claim-form button')
    p.wait_for_selector('#pf-admin:not([hidden]) #pf-teams tr[data-id]')
    report['teams'] = p.locator('#pf-teams tr[data-id]').count()
    report['relay_line'] = p.locator('#pf-relay').inner_text()
    p.fill('#pf-policy [name=trial_cny]', '20'); p.click('#pf-policy button')
    p.wait_for_function("document.querySelector('#pf-teams tr[data-id] input[name=quota]').placeholder.includes('20')")
    row = p.locator('#pf-teams tr[data-id]').first
    row.locator('[name=quota]').fill('50'); row.locator('[name=note]').fill('课题组试用')
    row.locator('[data-save]').click()
    p.wait_for_function("document.querySelector('#pf-teams tr[data-id] td:nth-child(4)').textContent.includes('¥50.00')")
    report['team_row'] = p.locator('#pf-teams tr[data-id]').first.inner_text().replace('\n', ' ')[:160]
    p.screenshot(path=str(OUT / 'platform-admin.png'), full_page=True)
    report['claim_file_removed'] = not Path(TMP, 'site-admin.code').exists()
    # 团队管理员的设置页: 显示平台模型状态与平台额度
    q = b.new_page(viewport={'width': 1440, 'height': 1000})
    q.on('pageerror', lambda e: errors.append(str(e)))
    q.goto(BASE + '/app?t=' + team['token']); q.wait_for_selector('#app:not([hidden])')
    q.click('.tool-tab[data-tool="settings"]'); q.wait_for_selector('#s_platform:not([hidden])')
    report['team_settings'] = q.locator('#s_platform').inner_text()
    q.locator('#manage-settings').screenshot(path=str(OUT / 'team-settings.png'))
    # 宣传页
    r = b.new_page(viewport={'width': 1440, 'height': 1000})
    r.on('pageerror', lambda e: errors.append(str(e)))
    r.goto(BASE + '/'); r.wait_for_selector('#research')
    r.locator('#research').scroll_into_view_if_needed(); r.wait_for_timeout(1200)
    report['landing_research_cards'] = r.locator('#research .card').count()
    report['landing_nav'] = r.locator('#nav .links').inner_text()
    r.locator('#research').screenshot(path=str(OUT / 'landing-research.png'))
    report['faq'] = [x.inner_text() for x in r.locator('#faq summary').all()]
    b.close()
report['relay_calls'] = [x[0] for x in calls]
report['errors'] = errors
(OUT / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
print(json.dumps(report, ensure_ascii=False, indent=1))
srv.shutdown()
