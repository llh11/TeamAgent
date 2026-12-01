"""本地验收 Studio 的人员协同与资料库: 临时 hub + 临时本机主目录启动真实的 Studio 本机服务, 浏览器操作工作台。
不读写真实的 ~/.teamhub 与下载目录。"""
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'deploy' / 'backups' / '20261030' / 'humans'
OUT.mkdir(parents=True, exist_ok=True)
TMP = Path(tempfile.mkdtemp())
os.environ['CLOUDPIVOT_STORAGE'] = str(TMP / 'hub')
(TMP / 'hub').mkdir()
sys.path[:0] = [str(ROOT / 'client'), str(ROOT / 'hub'), str(ROOT), str(ROOT / 'shared')]
import app, store  # noqa: E402
import agent_studio as S, teamagent as A, teamctl as C  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402
logging.getLogger('werkzeug').setLevel(logging.ERROR)

for name, role, token, skills in (('组长', 'admin', 'tm_lead', '项目管理, 评审'), ('设计师', 'member', 'tm_design', '设计, 海报')):
    store.run('INSERT INTO members(name,role,token,skills,created_at) VALUES(?,?,?,?,?)', (name, role, token, skills, time.time()))
store.set_cfg('project_name', '路演筹备')
hub = make_server('127.0.0.1', 8793, app.app, threaded=True)
threading.Thread(target=hub.serve_forever, daemon=True).start()
with app.app.test_client() as c:
    c.post('/api/human/tasks', json={'title': '整理嘉宾名单', 'role': '设计', 'criteria': ['不少于 10 人', '含联系方式'], 'need_files': 1},
           headers={'Authorization': 'Bearer tm_lead'})

home = TMP / 'home'; home.mkdir()
(home / 'config.json').write_text(json.dumps({'hub': 'http://127.0.0.1:8793', 'token': 'tm_design', 'dir': str(TMP / 'team')}))
fake_user = TMP / 'user'
report, errors, opened = {}, [], []
with patch.object(C, 'HOME', str(home)), patch.object(C, 'CFG', str(home / 'config.json')), patch.object(A, 'ACFG', str(home / 'agent.json')), \
        patch.object(S.Path, 'home', classmethod(lambda cls: fake_user)), patch.object(subprocess, 'Popen', lambda *a, **k: opened.append(a)):
    studio = S.Studio(home)
    srv = ThreadingHTTPServer(('127.0.0.1', 0), S.Handler); srv.daemon_threads = True; srv.studio = studio; studio.server = srv
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    names = TMP / 'guests.csv'; names.write_text('姓名,电话\n' + '\n'.join(f'嘉宾{i},1380000{i:04d}' for i in range(10)), encoding='utf-8')
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        p = b.new_page(viewport={'width': 1440, 'height': 1000})
        p.on('pageerror', lambda e: errors.append(str(e)))
        p.on('console', lambda m: m.type == 'error' and errors.append(m.text))
        p.goto(f'http://127.0.0.1:{srv.server_port}/#{studio.token}')
        p.wait_for_selector('.tool-tab[data-tool="humans"]', timeout=30000)
        p.click('.tool-tab[data-tool="humans"]')
        p.wait_for_selector('.hx-task')
        report['badge'] = p.locator('.tool-tab[data-tool="humans"] .hx-bd').inner_text()
        p.click('[data-hx="start"]'); p.wait_for_timeout(800)
        p.click('[data-hx="submit"]')
        f = p.locator('.hx-dialog form')
        f.locator('[name=note]').fill('已整理 10 位嘉宾名单，见附件 guests.csv')
        f.locator('[data-check="0"]').check(); f.locator('[data-check="1"]').check()
        f.locator('[name=files]').set_input_files(str(names))
        f.locator('button.btn.primary').click()
        p.wait_for_selector('.hx-dialog', state='hidden')
        p.click('[data-hx-filter="all"]'); p.wait_for_selector('.hx-task.st-submitted')
        p.screenshot(path=str(OUT / 'studio-humans.png'))
        p.click('.tool-tab[data-tool="library"]'); p.wait_for_selector('.hx-lib tbody tr')
        report['library_first_row'] = p.locator('.hx-lib tbody tr').first.inner_text().split('\n')[0]
        p.click('[data-lib="preview"]'); p.wait_for_selector('.hx-pre')
        report['preview'] = p.locator('.hx-pre').inner_text()[:20]
        p.click('[data-hx-close]')
        p.locator('.hx-lib [data-hx-download]').first.click(); p.wait_for_timeout(1200)
        p.screenshot(path=str(OUT / 'studio-library.png'))
        b.close()
    saved = list((fake_user / 'Downloads' / 'TeamAgent').glob('*'))
    report['saved'] = [x.name for x in saved]
    report['saved_matches'] = bool(saved) and saved[0].read_bytes() == names.read_bytes()
    report['explorer_opened'] = len(opened)
    srv.shutdown()
hub.shutdown()
with store.project_scope('default'):
    sub = store.row('SELECT * FROM human_submissions')
report['submission_assets'] = json.loads(sub['assets']) if sub else None
report['errors'] = errors
(OUT / 'studio-verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
print(json.dumps(report, ensure_ascii=False, indent=1))
