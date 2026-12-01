"""本地验收自主注销：所有者注销团队、从欢迎页注销账号；检查二次确认、错误提示、注销后的落点与令牌失效。"""
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'deploy' / 'backups' / '20261031' / 'closure25'
OUT.mkdir(parents=True, exist_ok=True)
os.environ['CLOUDPIVOT_STORAGE'] = tempfile.mkdtemp()
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT), str(ROOT / 'shared')]
import app  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402
logging.getLogger('werkzeug').setLevel(logging.ERROR)
srv = make_server('127.0.0.1', 8802, app.app, threaded=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
B = 'http://127.0.0.1:8802'
rep, errors = {}, []


def signup(p, user):
    p.goto(B); p.wait_for_selector('#login:not([hidden])')
    p.click('[data-auth="signup"]'); p.fill('#accountUser', user); p.fill('#accountName', user); p.fill('#accountPass', 'password1234'); p.click('#accountSubmit')
    p.wait_for_selector('#welcome:not([hidden]) .wl-card')


with sync_playwright() as pw:
    b = pw.chromium.launch()
    ctx = b.new_context(viewport={'width': 1280, 'height': 900}); p = ctx.new_page()
    p.on('pageerror', lambda e: errors.append(str(e))); p.on('console', lambda m: m.type == 'error' and '40' not in m.text and errors.append(m.text))
    signup(p, 'owner1')
    p.fill('[data-wl="create"] input[name=name]', '演示团队'); p.click('[data-wl="create"] button')
    try:
        p.wait_for_selector('.tour.in', timeout=20000)
    except Exception:
        print('NO TOUR', errors, p.evaluate("[localStorage.getItem('tm_tour'),localStorage.getItem('tm_token'),!!window.ME]")); raise
    p.keyboard.press('Escape'); p.wait_for_timeout(400)
    token = p.evaluate("localStorage.getItem('tm_token')")
    p.click('.tool-tab[data-tool="team"]'); p.wait_for_selector('#closureZone:not([hidden])')
    p.click('#closureZone>summary'); p.wait_for_timeout(300)
    rep['owner_rows'] = {'dissolve': p.is_visible('#dissolveTeam'), 'account': p.is_visible('#closeAccount')}
    p.locator('#closureZone').screenshot(path=str(OUT / 'zone.png'))
    p.click('#dissolveTeam'); p.wait_for_selector('.closure-dialog[open]')
    go = '.closure-dialog [type=submit]'
    p.fill('.closure-dialog [name=confirm]', '演示'); p.fill('.closure-dialog [name=password]', 'x')
    rep['wrong_name_disabled'] = p.is_disabled(go)
    p.fill('.closure-dialog [name=confirm]', '演示团队'); p.fill('.closure-dialog [name=password]', 'wrongpassword')
    rep['right_name_enabled'] = p.is_enabled(go)
    p.click(go); p.wait_for_function("document.querySelector('.closure-error').textContent.length>0")
    rep['wrong_password_error'] = p.inner_text('.closure-error')
    p.screenshot(path=str(OUT / 'dissolve-dialog.png'))
    p.fill('.closure-dialog [name=password]', 'password1234'); p.click(go)
    p.wait_for_selector('#welcome:not([hidden]) .wl-card', timeout=20000); p.wait_for_timeout(800)
    rep['after_dissolve'] = {'welcome': p.is_visible('#welcome'), 'teams_listed': p.locator('.wl-team').count(), 'token': p.evaluate("localStorage.getItem('tm_token')")}
    rep['old_token_status'] = p.evaluate(f"fetch('/api/overview',{{headers:{{Authorization:'Bearer {token}'}}}}).then(r=>r.status)")
    # 欢迎页注销账号
    p.click('[data-wl-close]'); p.wait_for_selector('.closure-dialog[open]')
    p.screenshot(path=str(OUT / 'account-dialog.png'))
    p.fill('.closure-dialog [name=confirm]', 'owner1'); p.fill('.closure-dialog [name=password]', 'password1234'); p.click(go)
    p.wait_for_selector('#login:not([hidden])', timeout=20000); p.wait_for_timeout(800)
    rep['after_account_close'] = {'login': p.is_visible('#login'), 'message': p.inner_text('#loginerr')}
    p.screenshot(path=str(OUT / 'closed-login.png'))
    p.fill('#accountUser', 'owner1'); p.fill('#accountPass', 'password1234'); p.click('#accountSubmit'); p.wait_for_timeout(1500)
    rep['relogin_error'] = p.inner_text('#loginerr')
    p.reload(); p.wait_for_timeout(2500)
    rep['after_reload_login'] = p.is_visible('#login')
    b.close()
srv.shutdown()
rep['errors'] = errors
(OUT / 'verification.json').write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding='utf-8')
print(json.dumps(rep, ensure_ascii=False, indent=1))
