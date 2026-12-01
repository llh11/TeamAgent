"""本地验收：团队对话“提问题”。临时 hub + 临时本机主目录，网页与 Studio 两端浏览器操作，不读写真实的 ~/.teamhub。
流程：组长提问题(含截图) -> 张三处理并标记已解决 -> 组长退回 -> 张三再解决 -> 组长确认关闭；
消息转为问题、提给离线 Agent 时转给本人、列表筛选、详情记录、多问题提示；Studio 端提问题、卡片与列表。"""
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'deploy' / 'backups' / '20261031' / 'issues'
OUT.mkdir(parents=True, exist_ok=True)
TMP = Path(tempfile.mkdtemp())
os.environ['CLOUDPIVOT_STORAGE'] = str(TMP / 'hub'); (TMP / 'hub').mkdir()
sys.path[:0] = [str(ROOT / 'client'), str(ROOT / 'hub'), str(ROOT), str(ROOT / 'shared')]
import app, store  # noqa: E402
import agent_studio as S, teamagent as A, teamctl as C  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402
logging.getLogger('werkzeug').setLevel(logging.ERROR)

lead = store.run("INSERT INTO members(name,role,token,skills,created_at) VALUES('组长','admin','tm_lead','管理',?)", (time.time(),))
zhang = store.run("INSERT INTO members(name,role,token,skills,activity,created_at) VALUES('张三','member','tm_zhang','后端','正在联调登录接口',?)", (time.time(),))
store.set_cfg('project_name', '路演筹备')
tid = store.run("INSERT INTO tasks(title,assignee,status,progress,created_at,owns,last_note) VALUES('登录接口',?,'doing',60,?,'[\"api/\"]','token 校验待联调')", (zhang, time.time()))
with app.app.test_client() as c:
    c.post('/api/chat', json={'text': '登录页在手机上按钮被遮住了'}, headers={'Authorization': 'Bearer tm_zhang'})
hub = make_server('127.0.0.1', 8795, app.app, threaded=True)
threading.Thread(target=hub.serve_forever, daemon=True).start()
BASE = 'http://127.0.0.1:8795'
report, errors = {}, []
shot = ROOT / 'm1.png'


def watch(p, tag):
    p.on('pageerror', lambda e: errors.append(f'{tag}: {e}'))
    p.on('console', lambda m: m.type == 'error' and errors.append(f'{tag}: {m.text}'))


def card_state(p, iid):
    return p.locator(f'#msgs [data-ix-card="{iid}"] .ix-state').first.inner_text()


with sync_playwright() as pw:
    b = pw.chromium.launch()
    L = b.new_page(viewport={'width': 1440, 'height': 1100}); watch(L, 'web-lead')
    L.goto(f'{BASE}/?t=tm_lead'); L.wait_for_selector('#app:not([hidden])'); L.wait_for_selector('#msgs .ml.chat')
    # ---- 1. 提问题：向张三，范围为 Agent 任务，附截图；先触发“多个问题”提示 ----
    L.click('#issueAsk'); L.wait_for_selector('dialog.hx-dialog[open] .ix-form')
    L.select_option('.ix-form select[name=to]', 'm%d' % zhang)
    L.select_option('.ix-form select[name=scope_kind]', 'task')
    L.select_option('.ix-form select[name=task_id]', str(tid))
    L.fill('.ix-form textarea[name=body]', '1. 登录接口空密码返回 500\n2. 另外注册页也报错')
    L.set_input_files('.ix-form input[type=file]', str(shot))
    L.click('.ix-form button[type=submit]')
    report['multi_warning'] = L.inner_text('.ix-form [data-multi]')
    L.fill('.ix-form textarea[name=body]', '登录接口空密码时返回 500\n\n复现：登录页不填密码直接提交，见截图。')
    L.locator('dialog.hx-dialog').screenshot(path=str(OUT / 'web-ask-dialog.png'))
    L.click('.ix-form button[type=submit]')
    L.wait_for_selector('#msgs .ix-card')
    iid = int(L.get_attribute('#msgs .ix-card', 'data-ix-card'))
    L.wait_for_selector(f'#msgs [data-ix-card="{iid}"] .ix-thumb img[src^="blob:"]')
    report['card_after_ask'] = {'state': card_state(L, iid), 'route': L.inner_text(f'#msgs [data-ix-card="{iid}"] .ix-route')}
    L.locator('.conv').screenshot(path=str(OUT / 'web-card-open.png'))
    # ---- 2. 把张三的消息转为问题，提给张三的 Agent（离线、未配置模型 -> 转给本人） ----
    L.locator('#msgs .ml.chat').first.hover(); L.locator('#msgs .ml.chat .ix-from').first.click()
    L.wait_for_selector('dialog.hx-dialog[open] .ix-form')
    report['from_msg_prefill'] = {'to': L.eval_on_selector('.ix-form select[name=to]', 'e=>e.value'), 'body': L.input_value('.ix-form textarea[name=body]')}
    L.select_option('.ix-form select[name=to]', 'a%d' % zhang)
    report['agent_hint'] = L.inner_text('.ix-form [data-hint]')
    L.click('.ix-form button[type=submit]')
    L.wait_for_function("document.querySelectorAll('#msgs .ix-card').length>=2")
    L.wait_for_function("[...document.querySelectorAll('#msgs .ix-ev')].some(e=>e.textContent.includes('转交给 张三'))", timeout=10000)
    # ---- 3. 张三收到并处理 ----
    Z = b.new_page(viewport={'width': 1440, 'height': 1100}); watch(Z, 'web-zhang')
    Z.goto(f'{BASE}/?t=tm_zhang'); Z.wait_for_selector('#app:not([hidden])'); Z.wait_for_selector(f'#msgs [data-ix-card="{iid}"]')
    Z.wait_for_selector('#issueList .hx-bd', timeout=10000)
    report['zhang_badge'] = Z.inner_text('#issueList .hx-bd')
    Z.click(f'#msgs [data-ix-card="{iid}"] [data-ix=resolve]'); Z.wait_for_selector('dialog.hx-dialog[open] textarea[name=note]')
    Z.click('dialog.hx-dialog[open] button[type=submit]')
    report['resolve_requires_note'] = Z.eval_on_selector('dialog.hx-dialog[open] textarea[name=note]', 'e=>e.validity.valueMissing')
    Z.fill('dialog.hx-dialog[open] textarea[name=note]', '已在 `api/login.py` 加空密码校验，返回 400 和提示文字。')
    Z.click('dialog.hx-dialog[open] button[type=submit]')
    Z.wait_for_function(f"document.querySelector('#msgs [data-ix-card=\"{iid}\"] .ix-state').textContent.includes('已解决')")
    # ---- 4. 组长端卡片自动刷新为已解决，退回 ----
    L.wait_for_function(f"document.querySelector('#msgs [data-ix-card=\"{iid}\"] .ix-state').textContent.includes('已解决')", timeout=15000)
    report['lead_sees_resolved'] = card_state(L, iid)
    L.locator('.conv').screenshot(path=str(OUT / 'web-card-resolved.png'))
    L.click(f'#msgs [data-ix-card="{iid}"] [data-ix=reopen]')
    L.fill('dialog.hx-dialog[open] textarea[name=note]', '空密码好了，但只有空格的密码还是 500')
    L.click('dialog.hx-dialog[open] button[type=submit]')
    L.wait_for_function(f"document.querySelector('#msgs [data-ix-card=\"{iid}\"] .ix-state').textContent.includes('退回')")
    Z.wait_for_function(f"document.querySelector('#msgs [data-ix-card=\"{iid}\"] .ix-state').textContent.includes('退回')", timeout=15000)
    Z.click(f'#msgs [data-ix-card="{iid}"] [data-ix=resolve]')
    Z.fill('dialog.hx-dialog[open] textarea[name=note]', '密码先 strip 再校验，已补测试。')
    Z.click('dialog.hx-dialog[open] button[type=submit]')
    L.wait_for_function(f"document.querySelector('#msgs [data-ix-card=\"{iid}\"] [data-ix=close]')", timeout=15000)
    L.click(f'#msgs [data-ix-card="{iid}"] [data-ix=close]'); L.click('dialog.hx-dialog[open] button[type=submit]')
    L.wait_for_function(f"document.querySelector('#msgs [data-ix-card=\"{iid}\"] .ix-state').textContent.includes('已关闭')")
    report['final_state'] = card_state(L, iid)
    report['chat_progress_lines'] = L.locator('#msgs .ix-ev').count()
    # ---- 5. 列表筛选与详情记录 ----
    L.click('#issueList'); L.wait_for_selector('dialog.hx-dialog[open] .ix-list')
    counts = {}
    for box in ('in', 'out', 'open', 'all'):
        L.click(f'dialog.hx-dialog[open] [data-ix-box={box}]'); L.wait_for_selector(f'dialog.hx-dialog[open] [data-ix-box={box}].on')
        counts[box] = L.locator('dialog.hx-dialog[open] .ix-list .ix-card').count()
    report['list_counts_lead'] = counts
    L.locator('dialog.hx-dialog').screenshot(path=str(OUT / 'web-list.png'))
    L.click(f'dialog.hx-dialog[open] [data-ix-card="{iid}"] [data-ix=detail]'); L.wait_for_selector('dialog.hx-dialog[open] .ix-timeline')
    report['timeline'] = [x.inner_text().split('\n')[2] if len(x.inner_text().split('\n')) > 2 else x.inner_text() for x in L.locator('dialog.hx-dialog[open] .ix-log').all()]
    L.locator('dialog.hx-dialog').screenshot(path=str(OUT / 'web-detail.png'))
    L.click('dialog.hx-dialog[open] [data-hx-close]')
    # ---- 6. 手机布局 ----
    M = b.new_page(viewport={'width': 390, 'height': 844}); watch(M, 'web-mobile')
    M.goto(f'{BASE}/?t=tm_zhang'); M.wait_for_selector(f'#msgs [data-ix-card="{iid}"]')
    M.locator(f'#msgs [data-ix-card="{iid}"]').scroll_into_view_if_needed()
    report['mobile_overflow'] = M.evaluate('document.documentElement.scrollWidth>innerWidth+1')
    M.locator('.conv').screenshot(path=str(OUT / 'web-mobile.png'))
    M.close(); Z.close(); L.close()
    # ---- 7. Studio（张三）：卡片、提问题、列表 ----
    home = TMP / 'home'; home.mkdir()
    (home / 'config.json').write_text(json.dumps({'hub': BASE, 'token': 'tm_zhang', 'dir': str(TMP / 'team')}))
    with patch.object(C, 'HOME', str(home)), patch.object(C, 'CFG', str(home / 'config.json')), patch.object(A, 'ACFG', str(home / 'agent.json')):
        studio = S.Studio(home)
        srv = ThreadingHTTPServer(('127.0.0.1', 0), S.Handler); srv.daemon_threads = True; srv.studio = studio; studio.server = srv
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        s = b.new_page(viewport={'width': 1440, 'height': 1100}); watch(s, 'studio')
        s.goto(f'http://127.0.0.1:{srv.server_port}/#{studio.token}')
        s.wait_for_selector(f'#chat-scroll [data-ix-card="{iid}"]', timeout=30000)
        report['studio_card_state'] = s.locator(f'#chat-scroll [data-ix-card="{iid}"] .ix-state').first.inner_text()
        s.click('#team-chat-form [data-ix=ask]'); s.wait_for_selector('dialog.hx-dialog[open] .ix-form')
        s.select_option('.ix-form select[name=to]', 'm%d' % lead)
        s.select_option('.ix-form select[name=scope_kind]', 'doc')
        s.fill('.ix-form input[name=scope]', '路演 PPT 第 3 页')
        s.fill('.ix-form textarea[name=body]', '第 3 页的用户数据用哪一版？')
        s.set_input_files('.ix-form input[type=file]', str(shot))
        s.click('.ix-form button[type=submit]')
        s.locator('#chat-scroll .ix-card .ix-title', has_text='第 3 页').wait_for(timeout=30000)  # Studio 的 CSP 不允许 wait_for_function
        s.wait_for_selector('#chat-scroll .ix-card .ix-thumb img[src^="data:image"]', timeout=15000)
        report['studio_new_card'] = s.locator('#chat-scroll .ix-card').last.inner_text()[:160]
        s.locator('#chat-scroll').evaluate('e=>e.scrollTop=e.scrollHeight')
        s.locator('.team-messages').locator('..').screenshot(path=str(OUT / 'studio-chat.png'))
        s.click('#issue-list'); s.wait_for_selector('dialog.hx-dialog[open] .ix-list')
        s.click('dialog.hx-dialog[open] [data-ix-box=out]'); s.wait_for_selector('dialog.hx-dialog[open] [data-ix-box=out].on')
        report['studio_out_count'] = s.locator('dialog.hx-dialog[open] .ix-list .ix-card').count()
        s.locator('dialog.hx-dialog').screenshot(path=str(OUT / 'studio-list.png'))
        srv.shutdown()
    b.close()
hub.shutdown()
report['errors'] = errors
(OUT / 'verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
print(json.dumps(report, ensure_ascii=False, indent=1))
