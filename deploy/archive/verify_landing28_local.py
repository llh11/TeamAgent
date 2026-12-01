"""本地验收：宣传页 / 工作台 /app / Claude Code 技能下载与 teamctl skill。临时 hub + 临时主目录，桌面与手机截图。"""
import io
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'deploy' / 'backups' / '20261031' / 'landing28'
OUT.mkdir(parents=True, exist_ok=True)
TMP = Path(tempfile.mkdtemp())
os.environ['CLOUDPIVOT_STORAGE'] = str(TMP / 'hub'); (TMP / 'hub').mkdir()
sys.path[:0] = [str(ROOT / 'client'), str(ROOT / 'hub'), str(ROOT), str(ROOT / 'shared')]
import app, store  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402
logging.getLogger('werkzeug').setLevel(logging.ERROR)

store.run("INSERT INTO members(name,role,token,skills,created_at) VALUES('组长','admin','tm_lead','管理',?)", (time.time(),))
hub = make_server('127.0.0.1', 8795, app.app, threaded=True)
threading.Thread(target=hub.serve_forever, daemon=True).start()
BASE = 'http://127.0.0.1:8795'
report, errors = {}, []

with app.app.test_client() as c:
    r = c.get('/'); assert r.status_code == 200 and b'landing.css' in r.data; r.close()
    r = c.get('/app'); assert r.status_code == 200 and b'id="login"' in r.data; r.close()
    r = c.get('/skill/teamctl/SKILL.md'); md = r.data; r.close()
    assert md.startswith(b'---\nname: teamctl\n') and b'description:' in md[:600]
    z = zipfile.ZipFile(io.BytesIO(c.get('/skill/teamctl.zip').data)); assert z.namelist() == ['teamctl/SKILL.md'] and z.read('teamctl/SKILL.md') == md
    for f in ('landing.css', 'landing.js', 'brand.svg'):
        r = c.get('/s/' + f); assert r.status_code == 200, f; r.close()
    ua = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130.0 Safari/537.36'}
    for ip in ('1.1.1.1', '1.1.1.1', '1.0.0.1', '8.8.8.8'):
        c.get('/', headers=ua, environ_base={'REMOTE_ADDR': ip}).close()
    assert c.post('/api/accounts/register', json=dict(username='alice', name='甲', password='test-password-long')).status_code == 200
    s = c.get('/api/public/stats').json
    assert (s['views'], s['visitors'], s['accounts']) == (4, 3, 1), s
report['routes'] = 'ok'

# teamctl skill：装进临时工作目录，重复安装提示已是最新，保留他人自定义技能
import teamctl as C  # noqa: E402
C.HOME = str(TMP / '.teamhub'); C.CFG = str(TMP / '.teamhub' / 'config.json')
work = TMP / 'work'; work.mkdir()
C.save({'hub': BASE, 'token': 'tm_lead', 'dir': str(work)})
class A: glob = False; force = False
C.cmd_skill(A)
dest = work / '.claude' / 'skills' / 'teamctl' / 'SKILL.md'
assert dest.read_bytes() == md
C.cmd_skill(A)
dest.write_text('---\nname: mine\n---\n', encoding='utf-8')
try:
    C.cmd_skill(A); raise AssertionError('应保留自定义技能')
except SystemExit:
    pass
A.force = True; C.cmd_skill(A); assert dest.read_bytes() == md
report['teamctl_skill'] = 'ok'

with sync_playwright() as p:
    b = p.chromium.launch()
    for name, vp in (('desktop', {'width': 1440, 'height': 960}), ('mobile', {'width': 390, 'height': 844})):
        pg = b.new_page(viewport=vp, device_scale_factor=1)
        pg.on('pageerror', lambda e: errors.append(str(e)))
        pg.on('console', lambda m: m.type == 'error' and errors.append(m.text))
        pg.goto(BASE + '/'); pg.wait_for_timeout(1200)
        pg.screenshot(path=str(OUT / f'{name}-hero.png'))
        h = pg.evaluate('document.documentElement.scrollHeight')
        for y in range(0, h, 500):  # 逐段滚动触发进场动画
            pg.evaluate(f'scrollTo(0,{y})'); pg.wait_for_timeout(120)
        pg.wait_for_timeout(1500)
        over = pg.evaluate('document.documentElement.scrollWidth - innerWidth')
        assert over <= 0, f'{name} 横向溢出 {over}px'
        hidden = pg.evaluate("[...document.querySelectorAll('.reveal')].filter(e=>!e.hidden&&!e.classList.contains('in')).length")
        assert hidden == 0, f'{name} 有 {hidden} 个区块未显示'
        pg.evaluate('scrollTo(0,0)'); pg.wait_for_timeout(600)
        pg.screenshot(path=str(OUT / f'{name}-full.png'), full_page=True)
        assert pg.is_visible('#liveLine') and pg.inner_text('#community [data-k="views"]') == '4', pg.inner_text('#community')
        pg.evaluate("document.getElementById('start').scrollIntoView()"); pg.wait_for_timeout(2600)
        pg.screenshot(path=str(OUT / f'{name}-start-admin.png'))
        for r in ('member', 'claude'):
            pg.click(f'[data-role="{r}"]'); pg.wait_for_timeout(300); pg.click('#steps li:nth-child(2)'); pg.wait_for_timeout(1800)
            pg.screenshot(path=str(OUT / f'{name}-start-{r}.png'))
        assert pg.locator('#steps li.on').count() == 1
        pg.click('#faq details:first-child summary'); pg.wait_for_timeout(500)
        for sec in ('features', 'forge', 'skill', 'community', 'faq'):
            pg.evaluate(f"document.getElementById('{sec}').scrollIntoView()"); pg.wait_for_timeout(2600 if sec == 'skill' else 700)
            pg.screenshot(path=str(OUT / f'{name}-{sec}.png'))
        report[name] = {'height': h}
        pg.close()
    # 旧链接兼容：邀请与登录链接转到工作台
    pg = b.new_page()
    pg.goto(BASE + '/#invite=abc'); pg.wait_for_url('**/app**'); assert pg.url.endswith('/app')  # 工作台读取后清掉邀请参数
    pg.goto(BASE + '/?t=tm_lead'); pg.wait_for_url('**/app**'); pg.wait_for_timeout(1500)
    assert pg.evaluate("localStorage.getItem('tm_token')") == 'tm_lead'
    pg.goto(BASE + '/'); pg.wait_for_timeout(300)
    assert '我的工作台' in pg.inner_text('#nav')
    report['legacy_links'] = 'ok'
    b.close()

report['errors'] = errors
(OUT / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
print(json.dumps(report, ensure_ascii=False, indent=1))
assert not errors, errors
hub.shutdown()
