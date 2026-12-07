import { randomUUID } from 'node:crypto'
import { mkdir, readFile } from 'node:fs/promises'
import { expect, test, type APIRequestContext, type APIResponse, type Page } from '@playwright/test'

const SHOTS = '../../../.teamagent-validation-cache/phase4/'
const auth = (token: string, project = 'default') => ({Authorization: 'Bearer ' + token, 'X-Project-ID': project})
async function json(r: APIResponse) {
  expect(r.ok(), await r.text()).toBeTruthy()
  return r.json()
}
async function team(request: APIRequestContext, name: string) {
  await json(await request.post('/api/accounts/register', {data: { agree: true,
    username: name + '_' + randomUUID().slice(0, 8), password: 'phase-four-synthetic-password', name,
  }}))
  const t = await json(await request.post('/api/accounts/teams', {data: {name: name + '团队', kind: 'dev', brief: '合成的阶段四目标'}}))
  const me = (await json(await request.get('/api/overview', {headers: auth(t.token)}))).me.id as number
  return {token: t.token as string, h: auth(t.token), me}
}
async function enter(page: Page, token: string, project?: string) {
  await page.addInitScript(() => {
    const w = window as unknown as {__copied: string[]}
    w.__copied = []
    Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {writeText: async (t: string) => { w.__copied.push(t) }}})
  })
  await page.goto('/app?phase4=' + randomUUID() + '#t=' + token)
  await expect(page.locator('#project-picker')).toBeVisible()
  if (project) {
    await page.locator('#project-picker').selectOption(project)
    await expect(page.locator('#project-picker option:checked')).toHaveAttribute('value', project)
  }
}
// 第 08 步起团队级工具集中到团队设置页（.ts-nav 分组），交付物在「交付」面板的页签里
async function settingsGroup(page: Page, group: string) {
  if (await page.locator('#team-settings').isHidden()) await page.locator('header.top [data-team-settings]').click()
  await page.locator(`.ts-nav [data-ts-group=${group}]`).click()
  await expect(page.locator(`.ts-nav [data-ts-group=${group}]`)).toHaveAttribute('aria-current', 'page')
}
const copied = (page: Page) => page.evaluate(() => (window as unknown as {__copied: string[]}).__copied.at(-1) || '')

test.beforeAll(async () => { await mkdir(SHOTS, {recursive: true}) })

test('research: one download entry, formats, delivery page with repro bundle, chapter title entry', async ({page}) => {
  const serverErrors: string[] = []
  page.on('response', r => { if (r.status() >= 500 && new URL(r.url()).pathname.startsWith('/api/')) serverErrors.push(r.url()) })
  const t = await team(page.request, 'stage4_research')
  const longName = '阶段四科研交付与复现核对项目'.repeat(3)
  const p = await json(await page.request.post('/api/projects', {headers: t.h, data: {kind: 'research', name: longName, brief: '核对下载与交付'}}))
  const rh = auth(t.token, p.project_id)
  const paper = (await json(await page.request.get('/api/papers', {headers: rh}))).papers[0].id
  const sec = await json(await page.request.post(`/api/papers/${paper}/sections`, {headers: rh, data: {title: '实验方法', mode: 'human', owner: t.me}}))
  const body = '本节给出合成实验的步骤、输入与可以复核的输出。'.repeat(5)
  await json(await page.request.post(`/api/papers/sections/${sec.section_id}/save`, {headers: rh, data: {content: body, base_rev: 0}}))

  await enter(page, t.token, p.project_id)
  const view = page.locator('#research-workspace')
  await expect(view).toBeVisible()
  // F10: the chapter title is the only open entry and says whether it is editable
  const title = view.locator(`.px-title[data-id="${sec.section_id}"]`)
  await expect(title).toHaveAttribute('title', '打开并编辑本章')
  await expect(title.locator('xpath=following-sibling::span[1]')).toHaveText('可编辑')
  await expect(view.locator(`[data-px=open][data-id="${sec.section_id}"]`)).toHaveCount(1)
  await expect(view.locator(`[data-px=section][data-id="${sec.section_id}"]`)).toHaveCount(0)
  await title.click()
  const editor = page.getByRole('dialog').filter({has: page.locator('[data-ed=settings]')})
  await expect(editor.locator('[data-ed=settings]')).toHaveText('章节设置')
  await editor.locator('[data-ed=settings]').click()
  const settings = page.getByRole('dialog').filter({hasText: '写作要点'})
  await expect(settings.locator('input[name=title]')).toHaveValue('实验方法')
  await page.keyboard.press('Escape')

  // F09: header entry → format choice
  await view.locator('[data-px=download]').click()
  const dl = page.getByRole('dialog').filter({hasText: '下载稿件'})
  await expect(dl.locator('input[name=fmt]')).toHaveCount(5)
  await page.screenshot({path: SHOTS + 'research-download-desktop.png'})
  for (const fmt of ['md', 'tex', 'bib']) {
    await dl.locator(`input[name=fmt][value=${fmt}]`).check()
    const d = page.waitForEvent('download')
    await dl.getByRole('button', {name: '下载', exact: true}).click()
    const file = await d
    expect(file.suggestedFilename()).toMatch(new RegExp('\\.' + fmt + '$'))
    if (fmt === 'md') expect(await readFile(await file.path(), 'utf8')).toContain(body)
    await expect(dl).toBeHidden()
    await view.locator('[data-px=download]').click()
  }
  // failure keeps the dialog and says how to recover
  await page.route('**/export', route => route.fulfill({status: 409, contentType: 'application/json', body: '{"ok":false,"error":"合成导出失败"}'}))
  await dl.locator('input[name=fmt][value=library]').check()
  await dl.getByRole('button', {name: '下载', exact: true}).click()
  await expect(dl.locator('[data-err]')).toContainText('可以换一种格式重试')
  await page.unroute('**/export')
  const saved = page.waitForResponse(r => r.url().endsWith(`/api/papers/${paper}/export`) && r.request().method() === 'POST')
  await dl.getByRole('button', {name: '下载', exact: true}).click()
  expect((await (await saved).json()).ok).toBeTruthy()
  await expect(dl).toBeHidden()

  // delivery page: current paper, snapshot state, repro bundle
  await view.locator('[data-px=download]').click()
  await dl.getByRole('button', {name: /打开科研交付/}).click()
  const pkg = page.getByRole('dialog').filter({hasText: '科研交付'}).last()
  await expect(pkg.locator('[data-repro-bundle]')).toContainText('尚未冻结')
  const repro = page.waitForResponse(r => r.url().includes(`/api/papers/${paper}/repro-bundle`))
  const reproFile = page.waitForEvent('download')
  await pkg.locator('[data-pkg-repro]').click()
  expect((await repro).status()).toBe(200)
  expect((await reproFile).suggestedFilename()).toBe(`paper-${paper}-repro.zip`)
  await page.screenshot({path: SHOTS + 'research-delivery-desktop.png'})
  await page.keyboard.press('Escape')

  for (const [w, h] of [[390, 844], [320, 640]]) {
    await page.setViewportSize({width: w, height: h})
    await view.locator('[data-px=download]').click()
    const box = await dl.boundingBox()
    expect(box && box.x >= 0 && box.x + box.width <= w + 1).toBeTruthy()
    await page.screenshot({path: SHOTS + `research-download-${w}.png`})
    await page.keyboard.press('Escape')
  }
  expect(serverErrors).toEqual([])
})

test('personal access: client → token → copy parseable config → check → revoke, token never shown', async ({page}) => {
  const t = await team(page.request, 'stage4_access')
  await enter(page, t.token)
  await settingsGroup(page, 'connection')
  await expect(page.locator('#access-title')).toHaveText('外部工具接入（MCP）')
  const flow = page.locator('#access-flow')
  await expect(flow).toBeVisible()
  await expect(page.locator('#mcp_scope')).toHaveValue('read')
  await expect(page.locator('#mcp_client option')).not.toHaveCount(0)
  await page.locator('#mcp_check').click()
  await expect(page.locator('#mcp_check_result')).toContainText('还没有可用的个人 Token')
  await page.locator('#mcp_client').selectOption('claude_code')
  await expect(page.locator('#mcp_config_out')).toContainText('<YOUR_TEAMAGENT_MCP_TOKEN>')

  const gen = page.waitForResponse(r => r.url().endsWith('/api/me/mcp-token/refresh'))
  await page.locator('#mcp_generate').click()
  const token = (await (await gen).json()).token as string
  expect(token).toMatch(/^mcp_/)
  await expect(page.locator('#mcp_new')).toBeVisible()
  await expect(page.locator('#mcp_value')).toHaveAttribute('type', 'password')
  expect(await page.locator('body').innerText()).not.toContain(token)
  await expect(page.locator('#mcp_config_out')).toContainText('复制时自动填入')

  await page.locator('#mcp_copy_config').click()
  const cfg = JSON.parse(await copied(page))
  expect(JSON.stringify(cfg)).toContain(token)
  expect(Object.keys(cfg.mcpServers)).toContain('teamagent')
  await page.locator('#mcp_client').selectOption('codex')
  await expect(page.locator('#mcp_config_title')).toContainText('TOML')
  await page.locator('#mcp_copy_config').click()
  const toml = await copied(page)
  expect(toml).toContain('bearer_token_env_var')
  expect(toml).not.toContain(token)
  // commands and A2A examples sit apart from the config, collapsed
  await expect(page.locator('#mcp_debug')).not.toHaveAttribute('open', '')

  await page.locator('#mcp_check').click()
  await expect(page.locator('#mcp_check_result')).toContainText('连接正常')
  await expect(page.locator('#mcp_check_result')).toContainText('4 个工具')
  await page.screenshot({path: SHOTS + 'access-flow-desktop.png', fullPage: true})

  page.once('dialog', d => d.accept())
  await page.locator('#mcp_revoke').click()
  await expect(page.locator('#mcp_status')).toContainText('尚未启用')
  const denied = await page.request.post('/mcp', {headers: {Authorization: 'Bearer ' + token, Accept: 'application/json'},
    data: {jsonrpc: '2.0', id: 1, method: 'tools/list', params: {}}})
  expect(denied.status()).toBe(401)
  await page.locator('#mcp_check').click()
  await expect(page.locator('#mcp_check_result')).toContainText('还没有可用的个人 Token')

  // client choice survives a reload; the team-settings address (#team-settings/connection) is the deep link
  await page.reload()
  await expect(page).toHaveURL(/#team-settings\/connection$/)
  await expect(page.locator('.ts-nav [data-ts-group=connection]')).toHaveAttribute('aria-current', 'page')
  await expect(page.locator('#access-flow')).toBeVisible()
  await expect(page.locator('#mcp_client')).toHaveValue('codex')
  await page.setViewportSize({width: 390, height: 844})
  await page.screenshot({path: SHOTS + 'access-flow-390.png', fullPage: true})
})

test('settings cards save only their own fields; quota lives in usage; tool groups keep last tool', async ({page, browser}) => {
  const t = await team(page.request, 'stage4_settings')
  await json(await page.request.post('/api/admin/settings', {headers: t.h, data: {
    default_model: 'stage4-default', planner_model: 'stage4-plan', total_budget: 321, prices: {}}}))
  const before = (await json(await page.request.get('/api/admin/settings', {headers: t.h}))).config
  await enter(page, t.token)
  const ph = auth(t.token, (await page.locator('#project-picker').inputValue()) || 'default')
  // groups：第 08 步起工具分到三处——任务视图页签、交付页签、团队设置分组
  await expect(page.locator('.place-tabs[role=tablist]')).toHaveCount(2)
  await expect(page.locator('.task-views [data-task-view]')).toHaveCount(5)
  await expect(page.locator('.delivery-tabs [data-delivery-tab]')).toHaveCount(4)
  await expect(page.locator('.ts-nav [data-ts-group]')).toHaveCount(7)
  await expect(page.locator('.ts-nav [data-ts-group=connection]')).toHaveText('外部工具接入')
  await settingsGroup(page, 'project')
  await expect(page.locator('#set-project .set-scope')).toContainText('当前项目')
  await expect(page.locator('#s_test')).toBeEnabled()
  // 赛道与时长已收进项目参数的「高级」
  await page.locator('#s_project_adv > summary').click()
  await page.locator('#s_track').fill('阶段四新赛道')
  const save = page.waitForRequest(r => r.url().endsWith('/api/admin/settings') && r.method() === 'POST')
  await page.locator('#s_project_save').click()
  const sent = (await save).postDataJSON()
  // 第 06 步起项目参数卡片多了「限时项目」开关（timed），仍只提交项目参数字段
  expect(Object.keys(sent).sort()).toEqual(['deploy_site', 'duration_min', 'timed', 'track'])
  expect(sent.track).toBe('阶段四新赛道')
  await expect(page.locator('#s_project_result')).toHaveText('项目参数已保存，模型与定价未改变。')
  const after = (await json(await page.request.get('/api/admin/settings', {headers: ph}))).config
  expect(after.track).toBe('阶段四新赛道')
  for (const k of ['default_model', 'planner_model', 'total_budget', 'prices', 'downgrade']) expect(after[k]).toEqual(before[k])

  await settingsGroup(page, 'model')
  await page.locator('#s_budget_save').click()
  await expect(page.locator('#s_budget_result')).toContainText('成员个人额度未改变')
  await page.locator('#set-budget [data-go-usage]').click()
  await expect(page.locator('.ts-nav [data-ts-group=usage]')).toHaveAttribute('aria-current', 'page')
  await expect(page.locator('#my-quota')).toBeVisible()
  await page.locator('#m_budget').fill('42')
  await page.locator('#m_save').click()
  await expect(page.locator('#m_result')).toContainText('团队预算与单价未改变')
  const final = (await json(await page.request.get('/api/admin/settings', {headers: t.h}))).config
  expect(final.total_budget).toEqual(before.total_budget)
  await page.locator('[data-go-settings="set-budget"]').click()
  await expect(page.locator('.ts-nav [data-ts-group=model]')).toHaveAttribute('aria-current', 'page')
  await expect(page.locator('#set-budget')).toBeVisible()
  await page.screenshot({path: SHOTS + 'settings-split-desktop.png', fullPage: true})

  // keyboard between delivery tabs, last delivery tab restored after reload
  await page.locator('[data-team-settings-back]').click()
  await expect(page.locator('#team-settings')).toBeHidden()
  await page.locator('.workspace-nav').getByRole('link', {name: '交付'}).click()
  const order = await page.locator('.delivery-tabs [role=tab]:visible').evaluateAll(els => els.map(e => (e as HTMLElement).dataset.deliveryTab))
  await page.locator('[data-delivery-tab=engine]').click()
  await page.locator('[data-delivery-tab=engine]').focus()
  await page.keyboard.press('ArrowLeft')
  await expect(page.locator(`[data-delivery-tab=${order[order.indexOf('engine') - 1]}]`)).toHaveAttribute('aria-selected', 'true')
  await page.locator('[data-delivery-tab=engine]').click()
  await expect(page.locator('#manage-engine .engine-find')).toBeVisible()
  // statistics, when present, stay folded below the search
  expect(await page.locator('#manage-engine .forge-insights').evaluateAll(els => els.every(e => e.closest('details.engine-stats:not([open])')))).toBeTruthy()
  await expect(page.locator('#manage-engine details#forge-eval')).toBeAttached()
  await page.reload()
  await expect(page.locator('[data-delivery-tab=engine]')).toHaveAttribute('aria-selected', 'true')
  await page.goBack()
  await page.goForward()
  await expect(page.locator('#project-picker')).toBeVisible()

  // member: usage with own quota, no settings or budget card
  const memberCtx = await browser.newContext({baseURL: 'http://127.0.0.1:38240'})
  try {
    await json(await memberCtx.request.post('/api/accounts/register', {data: { agree: true,username: 's4m_' + randomUUID().slice(0, 8), password: 'phase-four-synthetic-password', name: '阶段四成员'}}))
    const invite = await json(await page.request.post('/api/team/invitations', {headers: t.h, data: {label: '阶段四成员'}}))
    const joined = await json(await memberCtx.request.post('/api/accounts/join', {data: {code: invite.code}}))
    const mp = await memberCtx.newPage()
    await enter(mp, joined.token)
    await mp.locator('header.top [data-team-settings]').click()
    await expect(mp.locator('.ts-nav [data-ts-group=model]')).toBeHidden()
    await expect(mp.locator('.ts-nav [data-ts-group=features]')).toBeHidden()
    await settingsGroup(mp, 'usage')
    await expect(mp.locator('#my-quota')).toBeVisible()
    await expect(mp.locator('[data-go-settings="set-budget"]')).toBeHidden()
    await settingsGroup(mp, 'connection')
    await expect(mp.locator('#access-flow')).toBeVisible()
    await mp.setViewportSize({width: 320, height: 640})
    await mp.screenshot({path: SHOTS + 'member-toolbox-320.png', fullPage: true})
  } finally { await memberCtx.close() }
})
