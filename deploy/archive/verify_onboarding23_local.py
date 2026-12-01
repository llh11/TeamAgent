"""本地验收新用户欢迎页与新手引导：桌面与手机，各一个新账号。检查空仪表盘不再出现、引导每一步卡片和聚光框都在视口内。"""
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'deploy' / 'backups' / '20261030' / 'onboarding23'
OUT.mkdir(parents=True, exist_ok=True)
os.environ['CLOUDPIVOT_STORAGE'] = tempfile.mkdtemp()
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT), str(ROOT / 'shared')]
import app  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402
logging.getLogger('werkzeug').setLevel(logging.ERROR)
srv = make_server('127.0.0.1', 8800, app.app, threaded=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
B = 'http://127.0.0.1:8800'
report, errors = {}, []
IN_VIEW = """() => { const c = document.querySelector('.tour-card').getBoundingClientRect(), s = document.querySelector('.tour-spot').getBoundingClientRect();
  return {card: c.left >= 0 && c.top >= 0 && c.right <= innerWidth + 1 && c.bottom <= innerHeight + 1, spot: [Math.round(s.width), Math.round(s.height)],
          title: document.getElementById('tourTitle').textContent, count: document.querySelector('.tour-count').textContent,
          overlap: !(c.bottom <= s.top || c.top >= s.bottom || c.right <= s.left || c.left >= s.right)}; }"""

with sync_playwright() as pw:
    b = pw.chromium.launch()
    for tag, size, user in (('desktop', (1440, 960), 'newbie_d'), ('mobile', (390, 844), 'newbie_m')):
        p = b.new_page(viewport={'width': size[0], 'height': size[1]})
        p.on('pageerror', lambda e, t=tag: errors.append(f'{t}: {e}'))
        p.on('console', lambda m, t=tag: m.type == 'error' and '401' not in m.text and errors.append(f'{t}: {m.text}'))
        r = report[tag] = {}
        p.goto(B + '/app'); p.wait_for_selector('#login:not([hidden])')
        p.click('[data-auth="signup"]'); p.fill('#accountUser', user); p.fill('#accountName', '小王'); p.fill('#accountPass', 'password1234'); p.click('#accountSubmit')
        p.wait_for_selector('#welcome:not([hidden]) .wl-card'); p.wait_for_timeout(1200)
        r['welcome'] = {'hub_main_visible': p.is_visible('#hub-main'), 'skeletons_visible': p.locator('.sk:visible').count(),
                        'title': p.inner_text('#welcomeTitle'), 'kicker': p.inner_text('.wl-kicker')}
        p.screenshot(path=str(OUT / f'{tag}-welcome.png'), full_page=True)
        p.click('[data-wl="create"] button'); p.wait_for_timeout(300)
        r['empty_name_blocked'] = p.is_visible('#welcome')
        p.fill('[data-wl="create"] input[name=name]', '路演项目组'); p.click('[data-wl="create"] button')
        p.wait_for_selector('.tour.in', timeout=20000); p.wait_for_timeout(900)
        steps = []
        while True:
            p.wait_for_timeout(700); p.wait_for_function('() => !document.querySelector(".tour-card.swap")'); p.wait_for_timeout(900)
            info = p.evaluate(IN_VIEW); steps.append(info)
            if len(steps) in (1, 2, 4, 5, 9) or tag == 'mobile' and len(steps) in (4, 9):
                p.screenshot(path=str(OUT / f'{tag}-tour-{len(steps)}.png'))
            if p.inner_text('.tour-next') == '完成':
                break
            p.keyboard.press('ArrowRight') if len(steps) % 2 else p.click('.tour-next')
            if len(steps) > 15:
                break
        p.keyboard.press('ArrowLeft'); p.wait_for_timeout(600)
        r['back_title'] = p.inner_text('#tourTitle')
        p.click('.tour-next'); p.wait_for_timeout(600); p.click('.tour-next'); p.wait_for_timeout(600)
        r['steps'] = steps
        r['all_cards_in_view'] = all(s['card'] for s in steps)
        r['cards_not_covering_spot'] = [s['title'] for s in steps if s['overlap'] and s['spot'][0] > 0]  
        r['after_finish'] = {'tour_gone': p.locator('.tour').count() == 0, 'stored': p.evaluate("localStorage.getItem('tm_tour')")}
        p.reload(); p.wait_for_selector('#app:not([hidden])'); p.wait_for_timeout(2500)
        r['no_repeat_after_reload'] = p.locator('.tour').count() == 0
        p.click('.top .compact-menu>summary'); p.click('#tourStart'); p.wait_for_selector('.tour.in'); p.wait_for_timeout(600)
        r['menu_reopen'] = p.inner_text('#tourTitle'); p.keyboard.press('Escape'); p.wait_for_timeout(500)
        r['escape_closes'] = p.locator('.tour').count() == 0
        p.close()
    # 邀请链接进入：加入卡片为主操作且已填好邀请码
    b.close()
srv.shutdown()
report['errors'] = errors
(OUT / 'verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
print(json.dumps(report, ensure_ascii=False, indent=1))
