# 历史脚本，旧地址已停用（199.7.140.112 / 199.7.140.33 已退役，现用 https://www.teamagents.top）。
"""线上只读验收 chat21：静态文件与客户端包、对话接口字段、两端组件加载。不发送消息、不上传文件。令牌只在内存中使用。"""
import hashlib
import json
from pathlib import Path
import sys
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / 'backups' / '20261030' / 'chat21-release'
BASE = sys.argv[1] if len(sys.argv) > 1 else 'http://199.7.140.112:8024'
admin = next(m for m in json.loads((HERE / 'team_credentials.json').read_text(encoding='utf-8'))['members'] if m['role'] == 'admin')['token']


def get(path, token=admin):
    req = urllib.request.Request(BASE + path, headers={'Authorization': 'Bearer ' + token} if token else {})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


sha = lambda b: hashlib.sha256(b).hexdigest()
report = {'base': BASE}
report['static_matches_local'] = {n: sha(get('/s/' + n, None)) == sha((ROOT / 'hub/web' / n).read_bytes())
                                  for n in ('chat-markdown.js', 'chat-markdown.css', 'chat.js', 'human-views.js', 'human-views.css', 'index.html', 'refresh.css')}
manifest = json.loads(get('/client/manifest', None))['files']
report['client_matches_local'] = {n: manifest.get(n) == sha((ROOT / 'client' / n).read_bytes()) for n in ('agent_studio.py', 'agent-studio.ui.zip', 'teamctl.py')}
chat = json.loads(get('/api/chat'))
report['chat_api'] = {'ok': chat['ok'], 'messages': len(chat['messages']), 'has_target_fields': all('target_name' in m for m in chat['messages'])}

from playwright.sync_api import sync_playwright  # noqa: E402
errors = []
with sync_playwright() as pw:
    b = pw.chromium.launch()
    p = b.new_page(viewport={'width': 1440, 'height': 1000})
    p.on('pageerror', lambda e: errors.append(str(e)))
    p.on('console', lambda m: m.type == 'error' and errors.append(m.text))
    p.goto(BASE + '/?t=' + admin)
    p.wait_for_selector('#app:not([hidden])', timeout=30000)
    p.wait_for_function("document.querySelectorAll('#askwho option').length>1", timeout=20000)
    report['ask_targets'] = p.locator('#askwho option').all_inner_texts()
    report['markdown_loaded'] = p.evaluate("typeof chatMarkdown==='function' && chatMarkdown('**a**').includes('<b>a</b>')")
    if chat['messages']:
        p.wait_for_selector('#msgs .cg .md', timeout=20000)
        report['rendered_messages'] = p.locator('#msgs .md').count()
    p.locator('.conv').screenshot(path=str(OUT / 'live-chat.png'))
    p.click('.tool-tab[data-tool="library"]'); p.wait_for_selector('.hx-filepick', timeout=20000)
    p.locator('.hx-upload').screenshot(path=str(OUT / 'live-picker.png'))
    b.close()
report['browser_errors'] = errors
(OUT / 'live-verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
print(json.dumps(report, ensure_ascii=False, indent=1))
