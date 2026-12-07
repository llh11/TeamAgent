import { randomUUID } from 'node:crypto'
import { expect, test, type APIRequestContext, type APIResponse, type Page } from '@playwright/test'

const auth = (token: string, project = 'default') => ({Authorization: 'Bearer ' + token, 'X-Project-ID': project})
async function json(r: APIResponse) {
  expect(r.ok(), await r.text()).toBeTruthy()
  return r.json()
}
async function register(request: APIRequestContext, name: string) {
  await json(await request.post('/api/accounts/register', {data: { agree: true,
    username: name + '_' + randomUUID().slice(0, 8), password: 'phase-three-synthetic-password', name,
  }}))
}
async function team(request: APIRequestContext, name: string) {
  await register(request, name)
  const t = await json(await request.post('/api/accounts/teams', {data: {name: name + '团队', kind: 'dev', brief: '合成的开发目标'}}))
  const h = auth(t.token)
  const me = (await json(await request.get('/api/overview', {headers: h}))).me.id as number
  return {token: t.token as string, h, me}
}
async function createTask(request: APIRequestContext, h: ReturnType<typeof auth>, assignee: number, title: string, deps: number[] = []) {
  const r = await json(await request.post('/api/tasks', {headers: h, data: {
    request_id: randomUUID(), title, accept: '校验结果一致', assignee, deps, owns: [`src/${randomUUID().slice(0, 8)}/`],
  }}))
  return Number(r.task_id)
}
async function enter(page: Page, token: string) {
  await page.goto('/app?phase3=' + randomUUID() + '#t=' + token)
  await expect(page.locator('#project-picker')).toBeVisible()
}
const dialog = (page: Page) => page.locator('dialog.task-dialog')

test('admin creates exactly one task even when the first response is lost', async ({page}) => {
  const {token, h} = await team(page.request, 'stage3_admin')
  await enter(page, token)
  await expect(page.locator('#newTask')).toHaveText('新建任务')
  await page.locator('#newTask').click()
  await expect(dialog(page).getByRole('heading', {name: '新建任务'})).toBeVisible()
  await expect(dialog(page).locator('details.tv-more')).not.toHaveAttribute('open', '')
  await expect(dialog(page).locator('[name=mode]:checked')).toHaveValue('agent')
  await dialog(page).getByRole('button', {name: '创建任务'}).click()
  await expect(dialog(page).locator('[data-tv-err]')).toHaveText('请填写任务目标')
  await dialog(page).locator('[name=title]').fill('核对报价单合计')
  await dialog(page).locator('[name=criteria]').fill('合计与明细一致')
  let posts = 0, dropped = false
  await page.route('**/api/tasks', async route => {
    posts++
    if (!dropped) { dropped = true; await route.fetch(); await route.abort('failed'); return }
    await route.continue()
  })
  await dialog(page).getByRole('button', {name: '创建任务'}).click()
  await expect(dialog(page).locator('[data-tv-err]')).toContainText('重试不会重复创建')
  await expect(dialog(page).locator('[name=title]')).toHaveValue('核对报价单合计')
  await dialog(page).getByRole('button', {name: '创建任务'}).click()
  await expect(dialog(page)).toBeHidden()
  expect(posts).toBe(2)
  const tasks = (await json(await page.request.get('/api/overview', {headers: h}))).overview.tasks.filter((t: {title: string}) => t.title === '核对报价单合计')
  expect(tasks).toHaveLength(1)
  await expect(page.locator('#cols .task-open', {hasText: '核对报价单合计'})).toBeVisible()
})

test('member sees request-help entry without admin-only scheduling', async ({page, browser}) => {
  const admin = await team(page.request, 'stage3_owner')
  const member = await browser.newContext({baseURL: 'http://127.0.0.1:38240'})
  try {
    await register(member.request, 'stage3_member')
    const invite = await json(await page.request.post('/api/team/invitations', {headers: admin.h, data: {label: '阶段三成员'}}))
    const joined = await json(await member.request.post('/api/accounts/join', {data: {code: invite.code}}))
    const p = await member.newPage()
    await enter(p, joined.token)
    await expect(p.locator('#newTask')).toHaveText('发起协助')
    await expect(p.locator('#adjustPlan')).toBeHidden()
    await p.locator('#newTask').click()
    const d = dialog(p)
    await expect(d.getByRole('heading', {name: '发起协助请求'})).toBeVisible()
    await expect(d.locator('[name=mode]:checked')).toHaveValue('human')
    await expect(d.locator('[name=assignee]')).toBeDisabled()
    await d.locator('[name=title]').fill('帮忙准备演示数据')
    await d.locator('[name=criteria]').fill('提供 20 条样例')
    await d.getByRole('button', {name: '创建任务'}).click()
    await expect(d).toBeHidden()
    const humans = await json(await member.request.get('/api/human/tasks?all=1', {headers: auth(joined.token)}))
    expect(JSON.stringify(humans)).toContain('帮忙准备演示数据')
  } finally { await member.close() }
})

test('the same task detail opens from list, timeline and orchestration', async ({page}) => {
  const {token, h, me} = await team(page.request, 'stage3_detail')
  const up = await createTask(page.request, h, me, '上游接口约定')
  const down = await createTask(page.request, h, me, '下游页面联调' + '很长的任务名称'.repeat(6), [up])
  await enter(page, token)
  await page.locator(`#cols .task-open[data-task-detail="agent:${down}"]`).click()
  const d = dialog(page)
  await expect(d.getByRole('heading', {name: new RegExp(`#${down}`)})).toBeVisible()
  for (const text of ['验收标准', '负责人', '执行方式', '依赖', '上游接口约定']) await expect(d).toContainText(text)
  const listText = (await d.locator('.tv-fields').textContent()) || ''
  await page.keyboard.press('Escape')
  await expect(d).toBeHidden()
  await expect(page.locator(`#cols .task-open[data-task-detail="agent:${down}"]`)).toBeFocused()
  // 第 08 步起执行时间轴在任务面板的「时间轴」视图里
  await page.locator('[data-task-view=activity]').click()
  await page.locator(`#tl .blk[data-id="${down}"]`).click()
  await expect(d.getByRole('heading', {name: new RegExp(`#${down}`)})).toBeVisible()
  await expect(d.locator('.tv-fields')).toHaveText(listText)
  await page.keyboard.press('Escape')
  await page.locator('[data-task-view=orch]').click()
  const chip = page.locator(`.ox-chip[data-task-detail="agent:${down}"]`).first()
  await chip.scrollIntoViewIfNeeded()
  await chip.click()
  await expect(d.locator('.tv-fields')).toHaveText(listText)
  await page.keyboard.press('Escape')
})

test('message menu turns a message into a task or issue keeping the source', async ({page}) => {
  const {token, h} = await team(page.request, 'stage3_msg')
  await json(await page.request.post('/api/chat', {headers: h, data: {text: '需要有人整理接口错误码表\n至少覆盖登录和支付'}}))
  await enter(page, token)
  const msg = page.locator('.ml', {hasText: '需要有人整理接口错误码表'}).first()
  await msg.locator('.msg-menu > summary').click()
  await expect(msg.getByRole('button', {name: '创建需回复的问题'})).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(msg.locator('.msg-menu')).not.toHaveAttribute('open', '')
  await msg.locator('.msg-menu > summary').click()
  await msg.getByRole('button', {name: '创建需验收的任务'}).click()
  const d = dialog(page)
  await expect(d.locator('.tv-source')).toContainText('的消息')
  await expect(d.locator('.tv-source')).toContainText('至少覆盖登录和支付')
  await expect(d.locator('[name=title]')).toHaveValue('需要有人整理接口错误码表')
  await page.keyboard.press('Escape')
  await msg.locator('.msg-menu > summary').click()
  await msg.getByRole('button', {name: '创建需回复的问题'}).click()
  await expect(page.locator('dialog[open]')).toContainText('需要有人整理接口错误码表')
})

test('plan adjustment previews without writing, applies once and reports failures', async ({page}) => {
  const {token, h, me} = await team(page.request, 'stage3_plan')
  const id = await createTask(page.request, h, me, '待排期任务')
  await enter(page, token)
  let writes = 0
  page.on('request', r => { if (r.url().endsWith('/api/schedules/apply') && !(r.postData() || '').includes('dry_run')) writes++ })
  await page.locator('#adjustPlan').click()
  const d = dialog(page)
  await expect(d.getByRole('heading', {name: '调整计划'})).toBeVisible()
  await expect(d.locator('[name=plan]:checked')).toHaveValue('schedule')
  await expect(d.locator('[data-plan-step]')).toContainText('还没有已保存的成员日程')
  expect(writes).toBe(0)
  await d.getByText('重排范围、顺序或依赖').click()
  await expect(d.locator('[data-plan-step]')).toContainText('调用模型')
  await d.locator('[name=plan][value=schedule]').check()
  await expect(d.getByRole('button', {name: '应用'})).toBeVisible()
  await page.route('**/api/schedules/apply', async route => {
    if ((route.request().postData() || '').includes('dry_run')) return route.continue()
    await route.fulfill({status: 500, contentType: 'application/json', body: JSON.stringify({ok: false, error: '合成故障'})})
  })
  await d.getByRole('button', {name: '应用'}).click()
  await expect(d.locator('[data-plan-step] [role=alert]')).toContainText('本次调整没有写入')
  await page.unroute('**/api/schedules/apply')
  await d.getByRole('button', {name: '应用'}).click()
  await expect(d).toBeHidden()
  expect(writes).toBe(2)
  const task = (await json(await page.request.get('/api/overview', {headers: h}))).overview.tasks.find((t: {id: number}) => t.id === id)
  expect(task.status).toBe('todo')
  expect(task.assignee).toBe(me)
})

test('new task and plan dialogs fit 390 and 320 px and work by keyboard', async ({page}) => {
  const {token, h, me} = await team(page.request, 'stage3_mobile')
  await createTask(page.request, h, me, '窄屏任务' + '超长名称'.repeat(10))
  for (const width of [390, 320]) {
    await page.setViewportSize({width, height: 844})
    await enter(page, token)
    await expect(page.locator('#newTask')).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0)
    await page.locator('#newTask').focus()
    await page.keyboard.press('Enter')
    const d = dialog(page)
    await expect(d.locator('[name=title]')).toBeVisible()
    const box = await d.boundingBox()
    expect(box!.x).toBeGreaterThanOrEqual(0)
    expect(box!.x + box!.width).toBeLessThanOrEqual(width)
    await page.screenshot({path: `../../../.teamagent-validation-cache/phase3/new-task-${width}.png`})
    await page.keyboard.press('Escape')
    await expect(page.locator('#newTask')).toBeFocused()
    await page.locator('#adjustPlan').click()
    await expect(d.locator('[data-plan-step]')).toContainText('成员日程')
    const plan = await d.boundingBox()
    expect(plan!.x + plan!.width).toBeLessThanOrEqual(width)
    await page.screenshot({path: `../../../.teamagent-validation-cache/phase3/plan-${width}.png`})
    await page.keyboard.press('Escape')
  }
})
