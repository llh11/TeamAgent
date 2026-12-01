"""本地验收：团队对话 Markdown、问成员 Agent、文件选择按钮。临时 hub + 临时本机主目录，网页与 Studio 两端浏览器操作。
未配置模型时成员 Agent 按记录给出摘要，用来验证完整链路；不读写真实的 ~/.teamhub。"""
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
OUT = ROOT / 'deploy' / 'backups' / '20261030' / 'chat21'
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
store.run("INSERT INTO messages(ts,member_id,kind,text,task_id) VALUES(?,?,'log','已完成 JWT 签发，正在接数据库',?)", (time.time() - 300, zhang, tid))
SAMPLE = ('## 今日同步\n**结论**：#1 登录接口进度 60%，问题请找 @张三的Agent。\n- 已完成：`JWT` 签发\n  - 待办：联调 [接口文档](https://example.com/api)\n'
          '- [x] 数据库表\n- [ ] 前端对接\n\n| 模块 | 负责人 | 进度 |\n|---|---|--:|\n| 登录 | 张三 | 60% |\n\n> 注意：周三前完成\n\n```python\ndef login(user):\n    return issue_token(user)\n```')
with app.app.test_client() as c:
    c.post('/api/chat', json={'text': SAMPLE}, headers={'Authorization': 'Bearer tm_lead'})
hub = make_server('127.0.0.1', 8794, app.app, threaded=True)
threading.Thread(target=hub.serve_forever, daemon=True).start()
BASE = 'http://127.0.0.1:8794'
report, errors = {}, []
sample_file = TMP / '名单.csv'; sample_file.write_text('a,b\n1,2\n', encoding='utf-8')


def watch(p, tag):
    p.on('pageerror', lambda e: errors.append(f'{tag}: {e}'))
    p.on('console', lambda m: m.type == 'error' and errors.append(f'{tag}: {m.text}'))


with sync_playwright() as pw:
    b = pw.chromium.launch()
    # ---- 网页端 ----
    p = b.new_page(viewport={'width': 1440, 'height': 1100}); watch(p, 'web')
    p.goto(f'{BASE}/?t=tm_lead'); p.wait_for_selector('#app:not([hidden])')
    p.wait_for_selector('#msgs .md table')
    p.select_option('#askwho', str(zhang))
    report['web_button_label'] = p.inner_text('#askai')
    p.fill('#chatin', '你现在的进度和下一步安排？'); p.click('#askai')
    p.wait_for_function("[...document.querySelectorAll('#msgs .cg.ai b')].some(b=>b.textContent.includes('张三 的 Agent'))", timeout=20000)
    p.wait_for_selector('#msgs .ml.agent .md table')
    report['web_agent_reply'] = p.locator('#msgs .ml.agent').last.inner_text()[:200]
    report['web_ask_tag'] = p.locator('#msgs .ml.ask_agent .asktag').last.inner_text()
    p.locator('.conv').screenshot(path=str(OUT / 'web-chat.png'))
    p.click('.tool-tab[data-tool="library"]'); p.wait_for_selector('.hx-filepick')
    p.locator('.hx-upload').screenshot(path=str(OUT / 'web-picker-empty.png'))
    p.set_input_files('.hx-upload input[type=file]', str(sample_file))
    report['web_picker_text'] = p.inner_text('.hx-upload .hx-file-names')
    p.locator('.hx-upload').screenshot(path=str(OUT / 'web-picker-selected.png'))
    p.click('.hx-upload button.btn.primary'); p.wait_for_selector('.hx-lib tbody tr td b')
    report['web_uploaded'] = p.locator('.hx-lib tbody tr td b').first.inner_text()
    p.close()
    # ---- Studio ----
    home = TMP / 'home'; home.mkdir()
    (home / 'config.json').write_text(json.dumps({'hub': BASE, 'token': 'tm_lead', 'dir': str(TMP / 'team')}))
    with patch.object(C, 'HOME', str(home)), patch.object(C, 'CFG', str(home / 'config.json')), patch.object(A, 'ACFG', str(home / 'agent.json')):
        studio = S.Studio(home)
        srv = ThreadingHTTPServer(('127.0.0.1', 0), S.Handler); srv.daemon_threads = True; srv.studio = studio; studio.server = srv
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        s = b.new_page(viewport={'width': 1440, 'height': 1100}); watch(s, 'studio')
        s.goto(f'http://127.0.0.1:{srv.server_port}/#{studio.token}')
        s.wait_for_selector('#chat-scroll .md table', timeout=30000)
        report['studio_md'] = {k: s.locator('#chat-scroll ' + v).count() for k, v in
                               (('table', '.md table'), ('code', '.md-code'), ('list', '.md ul'), ('task', '.md-task'), ('quote', '.md-quote'), ('link', '.md-link'), ('mention', '.md-at'))}
        s.select_option('#team-chat-form select[name=ask]', str(zhang))
        s.fill('#team-chat-form textarea', '登录接口卡在哪里？')
        s.press('#team-chat-form textarea', 'Enter')
        s.wait_for_function("[...document.querySelectorAll('#chat-scroll .message.from-agent h3')].some(h=>h.textContent.includes('张三 的 Agent'))", timeout=30000)
        report['studio_agent_header'] = s.locator('#chat-scroll .message.from-agent h3').last.inner_text().split('\n')[0]
        report['studio_select_kept'] = s.eval_on_selector('#team-chat-form select[name=ask]', 'e=>e.value')
        s.locator('#chat-scroll').evaluate('e=>e.scrollTop=e.scrollHeight')
        s.locator('.team-messages').locator('..').screenshot(path=str(OUT / 'studio-chat.png'))
        s.click('.tool-tab[data-tool="library"]'); s.wait_for_selector('.hx-filepick')
        s.set_input_files('.hx-upload input[type=file]', str(sample_file))
        report['studio_picker_text'] = s.inner_text('.hx-upload .hx-file-names')
        s.locator('.hx-upload').screenshot(path=str(OUT / 'studio-picker.png'))
        srv.shutdown()
    b.close()
hub.shutdown()
report['errors'] = errors
(OUT / 'verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
print(json.dumps(report, ensure_ascii=False, indent=1))
