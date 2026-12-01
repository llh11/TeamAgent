"""本地验收人员协同与资料库: 临时数据目录启动 hub, 用浏览器走完 下发 -> 执行 -> 提交 -> 审核 -> 分发, 记录截图与浏览器错误。"""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'deploy' / 'backups' / '20261030' / 'humans'
OUT.mkdir(parents=True, exist_ok=True)
TMP = tempfile.mkdtemp()
os.environ['CLOUDPIVOT_STORAGE'] = TMP
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT), str(ROOT / 'shared')]
import app, store  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402
import logging; logging.getLogger('werkzeug').setLevel(logging.ERROR)
from playwright.sync_api import sync_playwright  # noqa: E402

for name, role, token, skills in (('组长', 'admin', 'tm_lead', '项目管理, 评审'), ('设计师', 'member', 'tm_design', '设计, 海报'), ('运营', 'member', 'tm_ops', '运营, 调研')):
    store.run('INSERT INTO members(name,role,token,skills,created_at) VALUES(?,?,?,?,?)', (name, role, token, skills, time.time()))
store.set_cfg('project_name', '路演筹备')
srv = make_server('127.0.0.1', 8791, app.app, threaded=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = 'http://127.0.0.1:8791'
errors, report = [], {}
poster = Path(TMP) / 'poster.png'
poster.write_bytes(bytes.fromhex('89504e470d0a1a0a0000000d4948445200000001000000010806000000'
                                 '1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082'))


def page_for(browser, token, viewport=(1440, 1000)):
    ctx = browser.new_context(viewport={'width': viewport[0], 'height': viewport[1]}, accept_downloads=True)
    p = ctx.new_page()
    p.on('console', lambda m: m.type == 'error' and errors.append(f'{token}: {m.text}'))
    p.on('pageerror', lambda e: errors.append(f'{token}: {e}'))
    p.goto(f'{BASE}/?t={token}')
    p.wait_for_selector('#app:not([hidden])')
    p.click('.tool-tab[data-tool="humans"]')
    p.wait_for_selector('.hx-head')
    return p


with sync_playwright() as pw:
    b = pw.chromium.launch()
    lead = page_for(b, 'tm_lead')
    lead.click('[data-hx="create"]')
    f = lead.locator('.hx-dialog form')
    f.locator('[name=title]').fill('设计路演海报')
    f.locator('[name=role]').fill('设计')
    f.locator('[name=deliverable]').fill('PNG 海报 1 张')
    f.locator('[name=criteria]').fill('尺寸 1080x1920\n包含时间、地点和报名二维码')
    f.locator('[name=need_files]').fill('1')
    f.locator('[data-preview]').click()
    lead.wait_for_function("document.querySelector('[data-suggest]').textContent.includes('设计师')")
    report['suggest'] = f.locator('[data-suggest]').inner_text()
    f.locator('button[type=submit]').click()
    lead.wait_for_selector('.hx-task')
    lead.click('[data-hx-filter="all"]')
    lead.screenshot(path=str(OUT / 'lead-created.png'), full_page=False)

    design = page_for(b, 'tm_design')
    design.wait_for_selector('[data-hx="submit"]')
    design.click('[data-hx="start"]')
    design.wait_for_timeout(500)
    design.click('[data-hx="submit"]')
    s = design.locator('.hx-dialog form')
    s.locator('[name=note]').fill('海报做完了请审核一下')
    s.locator('button.btn.primary').click()
    design.wait_for_function("document.querySelector('.hx-dialog [data-err]').textContent.length>0")
    report['gate_message'] = s.locator('[data-err]').inner_text()
    s.locator('[name=note]').fill('海报已完成，尺寸 1080x1920，二维码在右下角')
    s.locator('[data-check="0"]').check(); s.locator('[data-check="1"]').check()
    s.locator('[data-evidence="1"]').fill('右下角')
    s.locator('[name=files]').set_input_files(str(poster))
    design.screenshot(path=str(OUT / 'member-submit.png'))
    s.locator('button.btn.primary').click()
    design.click('[data-hx-filter="all"]')
    design.wait_for_selector('.hx-task.st-submitted')

    lead.reload(); lead.wait_for_selector('#app:not([hidden])'); lead.click('.tool-tab[data-tool="humans"]')
    lead.click('[data-hx-filter="review"]')
    lead.wait_for_selector('[data-hx="review"]')
    lead.click('[data-hx="review"]')
    r = lead.locator('.hx-dialog form:last-of-type')
    r.locator('[data-decision="approve"]').click()
    lead.wait_for_function("document.querySelector('.hx-dialog [data-err]').textContent.length>0")
    report['approve_guard'] = r.locator('[data-err]').inner_text()
    r.locator('[data-pass="0"]').check(); r.locator('[data-pass="1"]').check()
    r.locator('[name=share_team]').check()
    lead.screenshot(path=str(OUT / 'lead-review.png'))
    r.locator('[data-decision="approve"]').click()
    lead.wait_for_timeout(800)
    lead.click('[data-hx-filter="all"]')
    lead.wait_for_selector('.hx-task.st-approved')
    lead.click('.hx-audit>summary'); lead.wait_for_selector('.hx-audit-row')
    report['audit_summary'] = lead.locator('.hx-audit>summary').inner_text()
    lead.screenshot(path=str(OUT / 'lead-approved.png'), full_page=False)

    design.reload(); design.wait_for_selector('#app:not([hidden])')
    design.click('.tool-tab[data-tool="library"]')
    design.wait_for_selector('.hx-lib tbody tr')
    design.click('[data-lib="send"]')
    design.locator('.hx-dialog input[name=m][value="3"]').check()
    design.locator('.hx-dialog button.btn:not(.ghost)').click()
    design.wait_for_timeout(800)
    report['library_rows'] = design.locator('.hx-lib tbody tr').count()
    design.screenshot(path=str(OUT / 'library.png'))

    ops = b.new_context(viewport={'width': 390, 'height': 844}).new_page()
    ops.on('pageerror', lambda e: errors.append(f'ops: {e}'))
    ops.goto(f'{BASE}/?t=tm_ops'); ops.wait_for_selector('#app:not([hidden])')
    ops.click('.tool-tab[data-tool="library"]')
    ops.wait_for_selector('.hx-inbox')
    report['inbox_before'] = ops.locator('.hx-inbox h3').inner_text()
    ops.locator('.hx-in [data-lib="ack"]').click(); ops.wait_for_timeout(800)
    report['inbox_after'] = ops.locator('.hx-inbox h3').inner_text()
    ops.locator('#management-page').screenshot(path=str(OUT / 'mobile-library.png'))
    ops.click('.tool-tab[data-tool="humans"]'); ops.wait_for_selector('.hx-head')
    ops.locator('#management-page').screenshot(path=str(OUT / 'mobile-humans.png'))
    b.close()

srv.shutdown()
report['chain'] = __import__('humans').verify_chain()
report['errors'] = errors
(OUT / 'verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
print(json.dumps(report, ensure_ascii=False, indent=1))
