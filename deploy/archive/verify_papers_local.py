"""本地验收协同科研写作: 临时数据目录启动 hub, 模型打桩, 用浏览器走完
新建论文 -> 编辑锁 -> 保存与版本冲突 -> AI 起草建议与采纳 -> 提交审核 -> AI 分工提案确认 -> 导出, 记录截图与浏览器错误。"""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'deploy' / 'backups' / '20261103' / 'papers'
OUT.mkdir(parents=True, exist_ok=True)
TMP = tempfile.mkdtemp()
os.environ['CLOUDPIVOT_STORAGE'] = TMP
sys.path[:0] = [str(ROOT / 'hub'), str(ROOT), str(ROOT / 'shared')]
import app, store, llm  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402
import logging; logging.getLogger('werkzeug').setLevel(logging.ERROR)
from playwright.sync_api import sync_playwright  # noqa: E402

for name, role, token, skills in (('组长', 'admin', 'tm_lead', '统稿, 评审'), ('王五', 'member', 'tm_wang', '方法, 实验, 深度学习'),
                                  ('李四', 'member', 'tm_li', '文献综述, 引言, 背景')):
    store.run('INSERT INTO members(name,role,token,skills,created_at) VALUES(?,?,?,?,?)', (name, role, token, skills, time.time()))
store.set_cfg('project_name', '交通流预测论文')
store.set_cfg('relay_url', 'http://relay.invalid')
store.set_cfg('project_kind', 'research')   # 科研 · 论文项目: 论文工作区在页面上方


def fake_chat(messages, **kw):
    sysmsg = messages[0]['content']
    if '论文协调 AI' in sysmsg and 'sections' in sysmsg:
        return json.dumps({'sections': [
            {'key': 's1', 'title': '数据集与预处理', 'brief': '说明 PEMS04/08 的来源、清洗与划分', 'core': True, 'mode': 'ai', 'owner': '王五', 'reviewer': '组长', 'target_words': 600, 'due_days': 4},
            {'key': 's2', 'title': '局限性', 'brief': '方法与实验的局限', 'core': True, 'mode': 'human', 'owner': '李四', 'reviewer': '王五', 'deps': ['s1']}],
            'human_tasks': [],
            'work': [
                {'key': 'w1', 'type': 'data', 'title': '下载并预处理 PEMS04/08', 'executor': 'agent', 'assignee': '王五', 'est_hours': 1.5, 'sections': ['s1'],
                 'detail': '用公开下载脚本获取数据，按 6:2:2 划分'},
                {'key': 'w2', 'type': 'experiment', 'title': '运行主实验与 3 个基线', 'executor': 'agent', 'assignee': '王五', 'est_hours': 4, 'deps': ['w1'],
                 'sections': ['e5', 'e6'], 'detail': '输出 results.json：各方法 MAE/RMSE/MAPE'},
                {'key': 'w3', 'type': 'figure', 'title': '绘制 60 分钟预测误差曲线', 'executor': 'agent', 'est_hours': 1, 'deps': ['w2'], 'sections': ['e6']},
                {'key': 'w4', 'type': 'search', 'title': '检索 2020 年后的时空图预测文献', 'executor': 'agent', 'assignee': '李四', 'est_hours': 1, 'sections': ['e3']},
                {'key': 'w5', 'type': 'human', 'title': '确认研究假设与结论表述', 'executor': 'human', 'why_human': '研究判断由作者负责', 'assignee': '组长', 'est_hours': 2,
                 'deps': ['w2'], 'criteria': ['结论与 results.json 一致', '作者签字确认']},
                {'key': 'w6', 'type': 'analysis', 'title': '组织 5 名交警进行访谈', 'executor': 'agent', 'est_hours': 3}],
            'notes': '方法相关内容由作者撰写'}, ensure_ascii=False)
    if '科研检索助手' in sysmsg:
        return json.dumps({'queries': ['spatio-temporal graph neural network traffic forecasting']})
    if '文献筛选助手' in sysmsg:
        return json.dumps({'items': [{'index': 0, 'score': 92, 'reason': '代表性时空图方法'}, {'index': 1, 'score': 75, 'reason': '经典对比基线'}]}, ensure_ascii=False)
    time.sleep(0.6)
    return json.dumps({'content': '图神经网络 [@kipf2017] 已被用于交通路网建模。在公开数据集上，相关方法的误差降低了 12.3%。【待补：本文数据集的规模】',
                       'verify': ['核实 12.3% 的出处']}, ensure_ascii=False)


llm.chat = fake_chat
import paper_work  # noqa: E402
CROSSREF = json.dumps({'message': {'items': [{'DOI': '10.24963/ijcai.2018/505', 'title': ['Spatio-Temporal Graph Convolutional Networks: A Deep Learning Framework for Traffic Forecasting'],
                                               'author': [{'family': 'Yu', 'given': 'Bing'}, {'family': 'Yin', 'given': 'Haoteng'}], 'issued': {'date-parts': [[2018]]},
                                               'container-title': ['IJCAI'], 'type': 'proceedings-article'}]}}).encode()
ARXIV = (b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/1707.01926v3</id><title>Diffusion Convolutional Recurrent Neural Network: '
         b'Data-Driven Traffic Forecasting</title><published>2017-07-06</published><summary>Spatiotemporal forecasting on road networks.</summary>'
         b'<author><name>Yaguang Li</name></author></entry></feed>')
paper_work._get = lambda url, timeout=20: CROSSREF if 'crossref' in url else ARXIV
srv = make_server('127.0.0.1', 8792, app.app, threaded=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = 'http://127.0.0.1:8792'
errors, report = [], {}


def page_for(browser, token, viewport=(1440, 1000)):
    ctx = browser.new_context(viewport={'width': viewport[0], 'height': viewport[1]}, accept_downloads=True)
    p = ctx.new_page()
    # 423 编辑锁与 409 版本冲突是本次要验证的预期响应, 浏览器会把它们记为资源错误
    p.on('console', lambda m: m.type == 'error' and not any(f'status of {c}' in m.text for c in (409, 422, 423)) and errors.append(f'{token}: {m.text}'))
    p.on('pageerror', lambda e: errors.append(f'{token}: {e}'))
    p.on('dialog', lambda d: d.accept())
    p.goto(f'{BASE}/?t={token}')
    p.wait_for_selector('#app:not([hidden])')
    p.wait_for_selector('#research-workspace:not([hidden]) .paper-tool .hx-head')
    return p


def editor(p, title):
    p.locator('.px-sections button.px-title', has_text=title).click()
    p.wait_for_selector('.px-dialog[open] .px-text')
    return p.locator('.px-dialog[open]')


with sync_playwright() as pw:
    b = pw.chromium.launch()
    lead = page_for(b, 'tm_lead')
    lead.click('[data-px="new"]')
    f = lead.locator('.px-dialog form')
    f.locator('[name=title]').fill('基于时空图网络的交通流预测')
    f.locator('[name=venue]').fill('IEEE TITS')
    f.locator('[name=goal]').fill('在 PEMS04/08 上验证模型，突出长时预测')
    f.locator('button.btn.primary').click()
    lead.wait_for_selector('.px-sections tbody tr:nth-child(7)')
    report['sections'] = lead.locator('.px-sections tbody tr').count()
    report['method_owner'] = lead.locator('.px-sections tr', has_text='研究方法').locator('td:nth-child(4)').inner_text()
    lead.screenshot(path=str(OUT / 'overview.png'))

    # 编辑锁: 王五打开“研究方法”后, 组长只能只读查看
    wang = page_for(b, 'tm_wang')
    wang.wait_for_selector('.px-sections tbody tr')
    ed = editor(wang, '研究方法')
    report['wang_lock'] = ed.locator('.px-lockok').inner_text()
    ed.locator('.px-text').fill('本文提出时空注意力图卷积网络。模型由空间图卷积与时间卷积交替堆叠组成。')
    ed.locator('.px-text').press('Control+s')
    wang.wait_for_function("document.querySelector('.px-dialog [data-status]').textContent.includes('已保存')")
    lead.reload(); lead.wait_for_selector('#research-workspace:not([hidden]) .hx-head'); lead.wait_for_selector('.px-flag.lock')
    report['lead_sees_lock'] = lead.locator('.px-flag.lock').first.inner_text()
    led = editor(lead, '研究方法')
    report['lead_readonly'] = led.locator('.px-text').get_attribute('readonly') is not None
    report['lead_lock_text'] = led.locator('.px-edmeta').inner_text()
    lead.screenshot(path=str(OUT / 'lock-readonly.png'))
    led.locator('[data-px-close]').click()

    # 版本冲突: 王五在第二个窗口保存后, 第一个窗口基于旧版本保存会显示差异与合并选项
    wang2 = page_for(b, 'tm_wang')
    ed2 = editor(wang2, '研究方法')
    ed2.locator('.px-text').fill('本文提出时空注意力图卷积网络（STAGCN）。')
    ed2.locator('[data-ed="save"]').click()
    wang2.wait_for_function("document.querySelector('.px-dialog [data-status]').textContent.includes('已保存')")
    ed.locator('.px-text').fill('本文提出时空注意力图卷积网络。空间模块采用自适应邻接矩阵。')
    ed.locator('[data-ed="save"]').click()
    wang.wait_for_selector('.px-dialog [data-conflict]:not([hidden]) .px-diff')
    report['conflict'] = wang.locator('.px-dialog [data-conflict] p').first.inner_text()
    wang.screenshot(path=str(OUT / 'conflict.png'))
    wang.locator('[data-cf="mine"]').click()
    wang.wait_for_function("document.querySelector('.px-dialog [data-rev]').textContent.includes('第 3 版')")
    report['after_merge'] = wang.locator('.px-dialog [data-rev]').inner_text()
    wang.locator('.px-dialog [data-px-close]').click()

    # AI 起草: 李四把“相关工作”改为 AI 起草, 生成建议、核对提醒、采纳、提交审核
    store.run("UPDATE paper_sections SET owner=(SELECT id FROM members WHERE name='李四'), reviewer=(SELECT id FROM members WHERE name='组长') WHERE title='相关工作'")
    li = page_for(b, 'tm_li')
    li.locator('.px-refs summary').click()
    li.locator('.px-refform [name=bibtex]').fill('@article{kipf2017, title={Semi-Supervised Classification with Graph Convolutional Networks}, author={Kipf, Thomas and Welling, Max}, year={2017}, journal={ICLR}}')
    li.locator('.px-refform button').click()
    li.wait_for_function("document.querySelector('.px-refs')?.textContent.includes('kipf2017')")
    li.locator('.px-sections tr', has_text='相关工作').locator('[data-px="section"]').click()
    sf = li.locator('.px-dialog form')
    sf.locator('input[name=mode][value=ai]').check()
    sf.locator('button.btn.primary').click()
    li.wait_for_selector('.px-sections tr:has-text("相关工作") .px-mode.m-ai')
    ed = editor(li, '相关工作')
    ed.locator('[data-ai="draft"]').click()
    # AI 优先: 章节尚无人工版本, 云端 AI 初稿直接成为正文(第 1 版), 负责人核改
    li.wait_for_function("document.querySelector('.px-dialog .px-text')?.value.includes('交通路网')")
    report['ai_draft_in_content'] = True
    li.locator('.px-dialog [data-tab="sug"]').click()
    report['ai_warnings'] = li.locator('.px-dialog .px-sug .px-warn').first.inner_text()
    li.screenshot(path=str(OUT / 'ai-draft.png'))
    li.locator('.px-dialog .px-text').fill('图神经网络 [@kipf2017] 已被用于交通路网建模，能够刻画路段之间的空间依赖。时间维度上，循环网络和时间卷积被用于捕捉周期性与趋势变化。')
    li.locator('.px-dialog [data-ed="save"]').click()
    li.wait_for_function("document.querySelector('.px-dialog [data-rev]')?.textContent.includes('第 2 版')")
    # 质量门槛: 处理 AI 初稿的核对批注, 运行引用核验并人工确认没有摘要的文献
    li.locator('.px-dialog [data-tab="com"]').click()
    for _ in range(li.locator('.px-dialog [data-resolve]').count()):
        li.locator('.px-dialog [data-resolve]').first.click(); li.wait_for_timeout(600)
    li.locator('.px-dialog [data-tab="qa"]').click()
    li.locator('.px-dialog [data-qa="cite"]').click()
    li.locator('.px-dialog [data-qa="confirm"]').first.wait_for()
    report['cite_check'] = li.locator('.px-dialog .px-cite').first.inner_text()[:80]
    li.screenshot(path=str(OUT / 'quality.png'))
    li.locator('.px-dialog [data-qa="confirm"]').first.click()
    li.locator('.px-dialog .px-lockok', has_text='质量检查全部通过').wait_for()
    li.locator('.px-dialog [data-ed="submit"]').click()
    li.wait_for_selector('.px-sections tr:has-text("相关工作") .px-st-review')
    report['submitted'] = True

    # 组长审核定稿; AI 规划提案确认; 导出
    lead.reload(); lead.wait_for_selector('#research-workspace:not([hidden]) .hx-head')
    lead.locator('.px-sections tr', has_text='相关工作').locator('[data-px="review"]').click()
    lead.locator('.px-dialog button[value=approve]').click()
    lead.wait_for_selector('.px-sections tr:has-text("相关工作") .px-st-done')
    store.run('UPDATE papers SET deadline_ts=?', (time.time() + 14 * 86400,))
    lead.click('[data-px="plan"]')
    lead.locator('.px-dialog form button.btn.primary').click()
    lead.wait_for_selector('.px-proposal')
    report['proposal_mode_for_core'] = lead.locator('.px-proposal tr[data-i="0"] select[name=mode]').input_value()
    report['interview_forced_human'] = lead.locator('.px-proposal tr[data-w]', has_text='访谈').locator('select[name=executor]').input_value()
    lead.locator('.px-proposal').screenshot(path=str(OUT / 'proposal.png'))
    lead.click('[data-px="apply"]')
    lead.wait_for_function("document.getElementById('toasts').textContent.includes('已采用')")
    lead.wait_for_selector('.px-sections tr:has-text("数据集与预处理")')
    lead.locator('.px-work summary').click()
    lead.wait_for_selector('.px-worktbl')
    report['agent_tasks'] = [r['title'] for r in store.rows("SELECT title FROM tasks ORDER BY id")]
    report['agent_owns'] = [json.loads(r['owns'])[0] for r in store.rows("SELECT owns FROM tasks ORDER BY id")]
    report['human_tasks'] = [r['title'] for r in store.rows("SELECT title FROM human_tasks WHERE source='paper'")]
    report['schedule'] = lead.locator('.px-sched').inner_text()
    lead.locator('.px-work').screenshot(path=str(OUT / 'work-breakdown.png'))
    report['writing_tasks'] = [r['title'] for r in store.rows("SELECT title FROM tasks WHERE title LIKE '[论文·写作]%' ORDER BY id")]
    intro = store.row("SELECT * FROM tasks WHERE title LIKE '%起草「引言」%'")
    import base64, urllib.request
    req = urllib.request.Request(BASE + '/api/repo/push', data=json.dumps({'task_id': intro['id'], 'files': [{'path': json.loads(intro['owns'])[0] + 'draft.md',
        'content_b64': base64.b64encode('智能交通系统需要准确的交通流预测。本文针对长时预测问题，提出时空图模型。【待补：本文的应用场景】'.encode()).decode(), 'base_rev': 0}]}).encode(),
        headers={'Authorization': 'Bearer ' + {'李四': 'tm_li', '王五': 'tm_wang', '组长': 'tm_lead'}[store.row('SELECT name FROM members WHERE id=?', (intro['assignee'],))['name']],
                 'Content-Type': 'application/json'}, method='POST')
    report['agent_push'] = json.loads(urllib.request.urlopen(req).read())['accepted'][0].get('paper')
    li.reload(); li.wait_for_selector('#research-workspace:not([hidden]) .hx-head')
    li.wait_for_selector('.task-panel .hrow:has-text("核改 AI 初稿：引言")')
    report['task_list_human_item'] = li.locator('.task-panel .hrow', has_text='引言').first.inner_text()
    li.screenshot(path=str(OUT / 'research-dashboard.png'))
    li.locator('.task-panel .hrow', has_text='核改 AI 初稿：引言').click()
    li.wait_for_selector('.px-dialog[open] .px-text')
    report['intro_from_agent'] = '时空图模型' in li.locator('.px-dialog .px-text').input_value()
    li.locator('.px-dialog [data-px-close]').click()

    # 模拟王五的本地 Agent 完成主实验并推送结果: 产出出现在论文工作区, 作者在“结果与讨论”插入表格
    main = store.row("SELECT * FROM tasks WHERE title LIKE '%主实验%'")
    out = json.loads(main['owns'])[0] + 'results.json'
    data = json.dumps({'HA': {'MAE': 38.03, 'RMSE': 59.24}, 'STGCN': {'MAE': 22.70, 'RMSE': 35.55}, 'Ours': {'MAE': 19.42, 'RMSE': 31.06}}).encode()
    import hashlib
    store.run('INSERT INTO files(path,rev,sha,size,author,task_id,updated_at,deleted,content) VALUES(?,?,?,?,?,?,?,0,?)',
              (out, 1, hashlib.sha256(data).hexdigest(), len(data), main['assignee'], main['id'], time.time(), data))
    store.run("UPDATE tasks SET status='done', progress=100 WHERE id=?", (main['id'],))
    # 王五的本地 Agent 完成时上报运行溯源(命令、退出码、产出哈希); 没有溯源的结果不能插入正文
    req = urllib.request.Request(BASE + '/api/papers/provenance', data=json.dumps({'task_id': main['id'], 'files': {out: {'sha': hashlib.sha256(data).hexdigest(), 'cmd': 'python run.py', 'exit': 0}},
        'commands': [{'cmd': 'python run.py', 'exit': 0, 'secs': 842}]}).encode(), headers={'Authorization': 'Bearer tm_wang', 'Content-Type': 'application/json'}, method='POST')
    report['provenance'] = json.loads(urllib.request.urlopen(req).read())['files']
    store.run("UPDATE paper_sections SET owner=(SELECT id FROM members WHERE name='王五') WHERE title='结果与讨论'")
    wang.reload(); wang.wait_for_selector('#research-workspace:not([hidden]) .hx-head'); wang.wait_for_selector('.px-work', state='attached')
    ed = editor(wang, '结果与讨论')
    ed.locator('[data-tab="res"]').click()
    ed.locator(f'[data-insert="{out}"]').click()
    wang.wait_for_function("document.querySelector('.px-dialog .px-text').value.includes('结果来源')")
    report['inserted_table'] = '| Ours | 19.42 | 31.06 |' in ed.locator('.px-text').input_value()
    ed.locator('[data-ed="save"]').click()
    wang.wait_for_function("document.querySelector('.px-dialog [data-status]').textContent.includes('已保存')")
    wang.screenshot(path=str(OUT / 'result-inserted.png'))
    wang.locator('.px-dialog [data-px-close]').click()

    # 文献检索: Crossref / arXiv 真实条目, AI 只排序; 勾选加入文献库
    li.reload(); li.wait_for_selector('#research-workspace:not([hidden]) .hx-head'); li.wait_for_selector('.px-sections')
    if li.locator('.px-refs').get_attribute('open') is None:
        li.locator('.px-refs summary').click()
    li.locator('.px-search-q button').click()
    li.wait_for_selector('.px-cand')
    li.locator('.px-cand input').first.check()
    li.locator('[data-px-form="search-add"] button').click()
    li.wait_for_function("document.querySelector('.px-refs table')?.textContent.includes('yu2018')")
    report['search_added'] = li.locator('.px-refs tr', has_text='yu2018').inner_text()
    li.locator('.px-refs').screenshot(path=str(OUT / 'search.png'))
    lead.locator('.px-menu summary').click()
    with lead.expect_download() as dl:
        lead.click('[data-px="export"][data-fmt="md"]')
    md = Path(dl.value.path()).read_text(encoding='utf-8')
    report['export_has_cite'] = '[1]' in md and 'Kipf, Thomas' in md
    report['export_has_statement'] = 'AI 使用声明' in md and '相关工作' in md
    lead.locator('.px-menu summary').click()
    lead.click('[data-px="statement"]')
    lead.wait_for_selector('.px-dialog [data-text]')
    report['statement'] = lead.locator('.px-dialog [data-text]').inner_text()[:200]
    lead.screenshot(path=str(OUT / 'statement.png'))
    lead.locator('.px-dialog [data-px-close]').click()

    mobile = page_for(b, 'tm_wang', (390, 844))
    mobile.wait_for_selector('.px-sections tbody tr')
    mobile.locator('.paper-tool').screenshot(path=str(OUT / 'mobile.png'))
    ed = editor(mobile, '研究方法')
    mobile.screenshot(path=str(OUT / 'mobile-editor.png'))
    b.close()

report['errors'] = errors
(OUT / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(report, ensure_ascii=False, indent=2))
srv.shutdown()
