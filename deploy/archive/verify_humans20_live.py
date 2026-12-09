# 历史脚本，旧地址已停用（199.7.140.112 / 199.7.140.33 已退役，现用 https://www.teamagents.top）。
"""线上只读验收 humans20: 新接口、客户端更新清单、网页分页与浏览器错误。不创建任务或文件。令牌只在内存中使用。"""
import hashlib
import json
from pathlib import Path
import sys
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / 'backups' / '20261030' / 'humans-release'
BASE = sys.argv[1] if len(sys.argv) > 1 else 'http://199.7.140.112:8024'
members = json.loads((HERE / 'team_credentials.json').read_text(encoding='utf-8'))['members']
admin = next(m for m in members if m['role'] == 'admin')['token']


def get(path, token=admin):
    req = urllib.request.Request(BASE + path, headers={'Authorization': 'Bearer ' + token} if token else {})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


report = {'base': BASE}
tasks = json.loads(get('/api/human/tasks'))
report['human_tasks'] = {'ok': tasks['ok'], 'count': len(tasks['tasks']), 'members': len(tasks['members']), 'ai_ready': tasks['ai_ready']}
lib = json.loads(get('/api/assets'))
report['assets'] = {'ok': lib['ok'], 'count': len(lib['assets']), 'quota_mb': lib['quota_mb'], 'max_file_mb': lib['max_file_mb']}
audit = json.loads(get('/api/human/audit'))
report['audit_chain'] = audit['chain']
report['inbox_ok'] = json.loads(get('/api/assets/inbox'))['ok']
manifest = json.loads(get('/client/manifest', None))['files']
report['client_manifest_matches_local'] = {n: manifest.get(n) == hashlib.sha256((ROOT / 'client' / n).read_bytes()).hexdigest()
                                           for n in ('teamctl.py', 'agent_studio.py', 'agent-studio.ui.zip')}
report['static_matches_local'] = {n: hashlib.sha256(get('/s/' + n, None)).hexdigest() == hashlib.sha256((ROOT / 'hub/web' / n).read_bytes()).hexdigest()
                                  for n in ('human-views.js', 'human-views.css', 'humans.js', 'workspace.js', 'index.html')}
report['manual_has_human_section'] = '三点六、需要人来完成的工作' in get('/manual', None).decode('utf-8')

from playwright.sync_api import sync_playwright  # noqa: E402
errors = []
with sync_playwright() as pw:
    b = pw.chromium.launch()
    for name, size in (('desktop', (1440, 1000)), ('mobile', (390, 844))):
        p = b.new_page(viewport={'width': size[0], 'height': size[1]})
        p.on('pageerror', lambda e: errors.append(str(e)))
        p.on('console', lambda m: m.type == 'error' and errors.append(m.text))
        p.goto(BASE + '/?t=' + admin)
        p.wait_for_selector('#app:not([hidden])', timeout=30000)
        p.click('.tool-tab[data-tool="humans"]'); p.wait_for_selector('.hx-head', timeout=20000)
        report[name + '_tabs'] = [t.strip() for t in p.locator('.tool-tab').all_inner_texts()]
        p.locator('#management-page').screenshot(path=str(OUT / f'live-{name}-humans.png'))
        p.click('.tool-tab[data-tool="library"]'); p.wait_for_selector('.hx-upload', timeout=20000)
        p.locator('#management-page').screenshot(path=str(OUT / f'live-{name}-library.png'))
        p.close()
    b.close()
report['browser_errors'] = errors
(OUT / 'live-verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
print(json.dumps(report, ensure_ascii=False, indent=1))
