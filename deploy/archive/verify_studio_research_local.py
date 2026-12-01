"""本地验收 Studio 2.0 的科研 · 论文项目: 临时 hub + 临时本机主目录启动真实的 Studio 本机服务, 浏览器操作工作台。
检查论文工作区位于团队页上方、任务面板列出写作任务与需要人处理的事项、经白名单代理编辑与保存章节、开发项目不显示论文模块。
不读写真实的 ~/.teamhub 与下载目录。"""
import base64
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
OUT = ROOT / 'deploy' / 'backups' / '20261103' / 'studio20'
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

for name, role, token, skills in (('组长', 'admin', 'tm_lead', '统稿, 评审'), ('李四', 'member', 'tm_li', '引言, 文献综述, 背景')):
    store.run('INSERT INTO members(name,role,token,skills,created_at) VALUES(?,?,?,?,?)', (name, role, token, skills, time.time()))
store.set_cfg('project_name', '交通流预测论文')
store.set_cfg('project_kind', 'research')
hub = make_server('127.0.0.1', 8794, app.app, threaded=True)
threading.Thread(target=hub.serve_forever, daemon=True).start()
H = {'Authorization': 'Bearer tm_lead'}
with app.app.test_client() as c:
    pid = c.post('/api/papers', json={'title': '基于时空图网络的交通流预测', 'template': True, 'goal': 'PEMS04'}, headers=H).get_json()['paper_id']
    c.post(f'/api/papers/{pid}/dispatch-writing', json={}, headers=H)
    # 李四的本地 Agent 已为“引言”推送初稿
    t = store.row("SELECT * FROM tasks WHERE title LIKE '%起草「引言」%'")
    c.post('/api/repo/push', json={'task_id': t['id'], 'files': [{'path': json.loads(t['owns'])[0] + 'draft.md', 'base_rev': 0,
           'content_b64': base64.b64encode('交通流预测是智能交通系统的基础问题。本文提出时空图模型以提升长时预测精度。'.encode()).decode()}]},
           headers={'Authorization': 'Bearer tm_li'})

home = TMP / 'home'; home.mkdir()
(home / 'config.json').write_text(json.dumps({'hub': 'http://127.0.0.1:8794', 'token': 'tm_li', 'dir': str(TMP / 'team')}))
fake_user = TMP / 'user'
report, errors = {}, []
with patch.object(C, 'HOME', str(home)), patch.object(C, 'CFG', str(home / 'config.json')), patch.object(A, 'ACFG', str(home / 'agent.json')), \
        patch.object(S.Path, 'home', classmethod(lambda cls: fake_user)), patch.object(subprocess, 'Popen', lambda *a, **k: None):
    studio = S.Studio(home)
    srv = ThreadingHTTPServer(('127.0.0.1', 0), S.Handler); srv.daemon_threads = True; srv.studio = studio; studio.server = srv
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        p = b.new_page(viewport={'width': 1440, 'height': 1000})
        p.on('pageerror', lambda e: errors.append(str(e)))
        p.on('console', lambda m: m.type == 'error' and not any(f'status of {x}' in m.text for x in (409, 423)) and errors.append(m.text))
        p.goto(f'http://127.0.0.1:{srv.server_port}/#{studio.token}')
        report['version'] = studio.handle_get('/api/state')['version'] if hasattr(studio, 'handle_get') else A.AGENT_VERSION
        p.wait_for_selector('#paper-root .px-sections tbody tr', timeout=40000)
        report['sections'] = p.locator('#paper-root .px-sections tbody tr').count()
        report['paper_tab'] = p.locator('.tool-tab[data-tool="papers"]').count()
        p.wait_for_selector('.research-item')
        report['writing_tasks_in_list'] = p.locator('#tasks-scroll .team-task-title', has_text='论文·写作').count()
        report['human_item'] = p.locator('.research-item', has_text='引言').first.inner_text().split('\n')[0]
        p.screenshot(path=str(OUT / 'studio-research.png'))
        p.locator('.research-item button', has_text='核改 AI 初稿：引言').click()
        p.wait_for_selector('.px-dialog[open] .px-text')
        report['editor_has_agent_draft'] = '时空图模型' in p.locator('.px-dialog .px-text').input_value()
        report['editor_lock'] = p.locator('.px-dialog .px-lockok').inner_text()
        p.locator('.px-dialog .px-text').fill('交通流预测是智能交通系统的基础问题。本文提出时空图模型，提升 60 分钟预测精度。')
        p.locator('.px-dialog [data-ed="save"]').click()
        p.locator('.px-dialog [data-status]', has_text='已保存').wait_for()
        p.screenshot(path=str(OUT / 'studio-editor.png'))
        p.locator('.px-dialog [data-px-close]').click()
        with store.project_scope('default'):
            report['saved_origin'] = store.row('SELECT origin FROM paper_revisions WHERE section_id=(SELECT id FROM paper_sections WHERE title=?) ORDER BY rev DESC', ('引言',))['origin']
        # 改为开发项目后, 论文模块不再出现
        store.set_cfg('project_kind', 'dev')
        p.wait_for_timeout(5500)   # Studio 团队快照缓存 5 秒; 通过“项目调控”修改时会立即清空
        p.reload(); p.wait_for_selector('#tasks-scroll', timeout=40000)
        p.locator('#paper-root').wait_for(state='detached', timeout=20000)
        report['dev_paper_root'] = p.locator('#paper-root').count()
        report['dev_research_items'] = p.locator('.research-item').count()
        p.screenshot(path=str(OUT / 'studio-dev.png'))
        b.close()
report['agent_version'] = A.AGENT_VERSION
report['errors'] = errors
(OUT / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
print(json.dumps(report, ensure_ascii=False, indent=1))
hub.shutdown()
