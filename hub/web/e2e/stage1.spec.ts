import { randomUUID } from 'node:crypto'
import { expect, test, type APIRequestContext, type APIResponse, type Page } from '@playwright/test'

const password = 'local-stage-one-test-password'

async function json(response: APIResponse) {
  expect(response.ok(), await response.text()).toBeTruthy()
  return response.json()
}

async function account(request: APIRequestContext, role: string) {
  return json(await request.post('/api/accounts/register', {
    data: { agree: true, username: role + '_' + randomUUID().slice(0, 8), name: role, password },
  }))
}

const headers = (token: string, project = 'default') => ({ Authorization: 'Bearer ' + token, 'X-Project-ID': project })

async function invite(request: APIRequestContext, member: APIRequestContext, auth: ReturnType<typeof headers>) {
  const invite = await json(await request.post('/api/team/invitations', { headers: auth, data: { label: '验收成员' } }))
  return json(await member.post('/api/accounts/join', { data: { code: invite.code } }))
}

async function enter(page: Page, token: string) {
  await page.goto('/app?stage1=' + randomUUID() + '#t=' + token)
  await expect(page.locator('#project-picker')).toBeVisible()
}

// 第 03 步起新团队须先连接模型账户才能用 AI 规划；端到端环境由网站开关开放平台试用额度，所有者在横幅里选择它
async function useTrial(page: Page) {
  await page.locator('#modelAccountConnect').click()
  await page.locator('#teamSetupTrial').click()
  await expect(page.locator('#teamSetup')).toBeHidden()
  await expect(page.locator('#modelAccountBar')).toBeHidden()
}

// 第 08 步起团队级工具集中到团队设置页（.ts-nav 分组）
async function settingsGroup(page: Page, group: string) {
  if (await page.locator('#team-settings').isHidden()) await page.locator('header.top [data-team-settings]').click()
  await page.locator(`.ts-nav [data-ts-group=${group}]`).click()
  await expect(page.locator(`.ts-nav [data-ts-group=${group}]`)).toHaveAttribute('aria-current', 'page')
}

// 第 08 步起人员任务、日程等在任务面板的视图页签里
async function taskView(page: Page, view: string) {
  if (await page.locator('#team-settings').isVisible()) await page.locator('[data-team-settings-back]').click()
  await page.locator(`[data-task-view=${view}]`).click()
  await expect(page.locator(`[data-task-view=${view}]`)).toHaveAttribute('aria-selected', 'true')
}

async function choose(page: Page, selector: string, value: string) {
  await Promise.all([page.waitForEvent('load'), page.locator(selector).selectOption(value)])
  await expect(page.locator(selector)).toHaveValue(value)
}

test('first planning, private submission retries, execution status, and task focus', async ({ page, browser }) => {
  const member = await browser.newContext({ baseURL: 'http://127.0.0.1:38240' })
  try {
    await account(page.request, 'phase_owner')
    await account(member.request, 'phase_author')
    const team = await json(await page.request.post('/api/accounts/teams', { data: { name: '空目标验收', kind: 'dev' } }))
    const auth = headers(team.token)
    const joined = await invite(page.request, member.request, auth)
    const assigneeAuth = headers(joined.token)
    const me = (await json(await member.request.get('/api/overview', { headers: assigneeAuth }))).me.id
    const owner = (await json(await page.request.get('/api/overview', { headers: auth }))).me.id
    await enter(page, team.token)
    await page.setViewportSize({ width: 390, height: 844 })
    await useTrial(page)
    let planningPosts = 0
    let accepted: { request_id: string; goal: string } | undefined
    await page.route('**/api/admin/plan', async route => {
      if (++planningPosts === 1) {
        return route.fulfill({ status: 409, json: { ok: false, error: '模拟保存失败，请重试' } })
      }
      accepted = route.request().postDataJSON()
      await route.continue()
    })
    await page.locator('#plan').click()
    const goalForm = page.locator('#project-goal-form')
    const goal = '为校园二手交易提供发布、查询和联系卖家的入口。'
    await expect(goalForm.getByRole('textbox', { name: '项目目标' })).toBeFocused()
    await goalForm.getByRole('textbox').fill(goal)
    await goalForm.getByRole('button', { name: '保存目标并规划' }).click()
    await expect(goalForm.getByRole('alert')).toHaveText('模拟保存失败，请重试')
    await expect(goalForm.getByRole('textbox')).toHaveValue(goal)
    expect((await json(await page.request.get('/api/overview', { headers: auth }))).overview.brief).toBe('')
    const planning = page.waitForResponse(res => res.url().endsWith('/api/admin/plan') && res.request().method() === 'POST')
    await goalForm.getByRole('button', { name: '保存目标并规划' }).click()
    const result = await (await planning).json()
    expect(result).toMatchObject({ ok: true, goal_saved: true })
    await expect(goalForm).toBeHidden()
    expect(planningPosts).toBe(2)
    expect((await json(await page.request.get('/api/overview', { headers: auth }))).overview.brief).toBe(goal)
    expect((await json(await page.request.post('/api/admin/plan', { headers: auth, data: accepted }))).job_id).toBe(result.job_id)
    await page.unroute('**/api/admin/plan')
    const longName = '用于核对窄屏任务、项目选择器与键盘焦点的研发项目'.repeat(3)
    const second = await json(await page.request.post('/api/projects', { headers: auth, data: { name: longName, brief: goal } }))
    await page.reload()
    await expect(page.locator('#project-picker option', { hasText: longName }).first()).toBeAttached()
    await choose(page, '#project-picker', second.project_id)
    const secondAuth = headers(team.token, second.project_id)
    const direct = page.waitForResponse(res => res.url().endsWith('/api/admin/plan') && res.request().method() === 'POST')
    await page.locator('#plan').click()
    const directResponse = await direct
    expect(directResponse.request().postDataJSON()).toEqual({})
    expect(await directResponse.json()).toHaveProperty('job_id')
    await expect(goalForm).toBeHidden()

    let id = 0
    async function addTask(title: string) {
      const response = await json(await page.request.post('/a2a', { headers: secondAuth, data: {
        jsonrpc: '2.0', id: ++id, method: 'tasks/send',
        params: { message: { parts: [{ text: title }] }, metadata: { owns: [`src/${id}/`], accept: '核对验收项' } },
      } }))
      return response.result.id
    }
    const taskId = await addTask('待 Agent 接单的验收任务')
    await expect(page.locator('#status-strip')).toContainText('需要我处理')
    await expect(page.locator('#ssProgress')).toContainText(' / ')
    await expect(page.locator('#ssDeadline')).toBeHidden()
    await expect(page.locator('#ssTimer')).toBeHidden()
    // 第 07 步起「经验指导 / 确认分工」不再是任务行按钮，而在任务详情里；行上的焦点入口是任务标题
    const action = page.locator(`.task-open[data-task-focus="agent-${taskId}"]`)
    const row = page.locator('#cols .trow', { has: action })
    await action.focus()
    await addTask('轮询时插入的新任务')
    await expect(page.locator('#cols')).toContainText('轮询时插入的新任务', { timeout: 15_000 })
    await expect(action).toBeFocused()
    await page.keyboard.press('Enter')
    const taskDetail = page.locator('dialog.task-dialog')
    await expect(taskDetail.getByRole('heading', { name: new RegExp(`#${taskId}`) })).toBeVisible()
    await taskDetail.locator('[data-tv=confirm]').click()
    await expect(page.locator('#confirmDialog')).toBeVisible()
    await page.locator('#confirmClose').click()
    await action.focus()
    await json(await page.request.post(`/api/tasks/${taskId}/start`, { headers: secondAuth, data: {} }))
    await json(await page.request.post(`/api/tasks/${taskId}/progress`, { headers: secondAuth, data: { status: 'done' } }))
    await expect(row).toHaveClass(/\bst-done\b/, { timeout: 15_000 })
    // 轮询重绘后焦点留在同一任务的标题上；已完成任务的详情不再提供经验指导
    await expect(action).toBeFocused()
    await page.keyboard.press('Enter')
    await expect(taskDetail.getByRole('heading', { name: new RegExp(`#${taskId}`) })).toBeVisible()
    await expect(taskDetail.locator('[data-tv=confirm]')).toHaveCount(0)
    await page.keyboard.press('Escape')

    const human = await json(await page.request.post('/api/human/tasks', { headers: auth, data: {
      title: '核对验收文件', criteria: ['确认文件内容'], need_files: 1, assignee: me, reviewer: owner, execution_mode: 'human',
    } }))
    const path = '/api/human/tasks/' + human.task_id + '/submit'
    const author = await member.newPage()
    await enter(author, joined.token)
    await expect(author.locator('#plan')).toBeHidden()
    await taskView(author, 'humans')
    await author.locator(`[data-hx=submit][data-id="${human.task_id}"]`).click()
    const dialog = author.locator('dialog.hx-dialog:not(.ox-dialog):not(.px-dialog)')
    await dialog.locator('textarea[name=note]').fill('已经核对样稿的内容与交付说明。')
    await dialog.locator('input[type=file]').setInputFiles({ name: '合成送审附件.txt', mimeType: 'text/plain', buffer: Buffer.from('stage one test') })
    let uploads = 0
    author.on('request', request => { if (request.method() === 'POST' && request.url().endsWith('/api/assets')) uploads++ })
    const submit = dialog.getByRole('button', { name: '提交审核' })
    await submit.click()
    await expect(dialog.getByRole('alert')).toContainText('逐条确认')
    expect(uploads).toBe(0)
    await dialog.locator('[data-check]').check()
    let submissions = 0
    await author.route('**' + path, async route => {
      const payload = route.request().postDataJSON()
      submissions++
      if (submissions === 1) {
        const failure = await route.fetch({ postData: { ...payload, checks: [{ done: false }] } })
        expect(failure.status()).toBe(422)
        return route.fulfill({ response: failure })
      }
      if (submissions === 2) {
        expect((await route.fetch()).ok()).toBeTruthy()
        return route.abort('failed')
      }
      return route.continue()
    })
    await submit.click()
    await expect(dialog.getByRole('status')).toContainText('已上传 1 个草稿文件')
    expect((await json(await page.request.get('/api/assets', { headers: auth }))).assets).toHaveLength(0)
    await submit.click()
    await expect(dialog.getByRole('alert')).toContainText('网络异常')
    await submit.click()
    await expect(dialog).toBeHidden()
    expect(uploads).toBe(1)
    expect(submissions).toBe(3)
    const detail = await json(await page.request.get('/api/human/tasks/' + human.task_id, { headers: auth }))
    expect(detail.submissions).toHaveLength(1)
    expect((await json(await page.request.get('/api/assets', { headers: auth }))).assets[0].state).toBe('pending')
  } finally { await member.close() }
})

test('account, team and project draft boundaries, schedule restore, and saved model test', async ({ page, browser }) => {
  const teammate = await browser.newContext({ baseURL: 'http://127.0.0.1:38240' })
  try {
    await account(page.request, 'phase_drafts')
    const a = await json(await page.request.post('/api/accounts/teams', { data: { name: '草稿团队 A', kind: 'dev' } }))
    const b = await json(await page.request.post('/api/accounts/teams', { data: { name: '草稿团队 B', kind: 'dev' } }))
    const auth = headers(a.token)
    await account(teammate.request, 'phase_schedule')
    const joined = await invite(page.request, teammate.request, auth)
    const member = (await json(await teammate.request.get('/api/overview', { headers: headers(joined.token) }))).me.id
    const mismatched = await teammate.request.get('/api/overview', { headers: {...auth, 'X-TeamAgent-Entry': 'account'} })
    expect(mismatched.status()).toBe(401)
    const second = await json(await page.request.post('/api/projects', { headers: auth, data: { name: '独立草稿项目' } }))

    await page.goto('/app')
    await page.locator(`[data-wl-team="${a.team_id}"]`).click()
    const chat = page.locator('#chatin'), receiver = page.locator('#askwho')
    const draft = '项目 A 的未发送消息'
    await chat.fill(draft)
    await receiver.selectOption(String(member))
    await choose(page, '#project-picker', second.project_id)
    await expect(chat).toHaveValue('')
    await chat.fill('独立草稿项目的消息')
    await receiver.selectOption('cloud')
    await choose(page, '#team-picker', b.team_id)
    await expect(chat).toHaveValue('')
    await chat.fill('团队 B 的未发送消息')
    await choose(page, '#team-picker', a.team_id)
    await expect(chat).toHaveValue('独立草稿项目的消息')
    await expect(receiver).toHaveValue('cloud')
    await choose(page, '#project-picker', 'default')
    await expect(chat).toHaveValue(draft)
    await expect(receiver).toHaveValue(String(member))
    await receiver.selectOption('')
    await page.route('**/api/chat', async route => {
      if (route.request().method() === 'POST') return route.fulfill({ status: 503, json: { ok: false, error: '模拟发送失败' } })
      return route.continue()
    })
    await chat.press('Enter')
    await expect(page.locator('#toasts')).toContainText('模拟发送失败')
    await expect(chat).toHaveValue(draft)
    await page.unroute('**/api/chat')
    await chat.press('Enter')
    await expect(chat).toHaveValue('')
    await page.reload()
    await expect(page.locator('#msgs')).toContainText(draft)
    await expect(chat).toHaveValue('')

    await taskView(page, 'schedule')
    const memberPicker = page.locator('#scheduleMember')
    await expect(memberPicker.locator('option')).toHaveCount(2)
    const own = await memberPicker.inputValue()
    await page.locator('#scheduleAdd').click()
    await page.locator('[data-rule-start]').fill('09:35')
    const importText = page.locator('#scheduleText')
    await importText.fill('成员 A 日程输入草稿')
    await page.locator('#scheduleImage').setInputFiles({ name: '合成日程.png', mimeType: 'image/png', buffer: Buffer.from('stage one image') })
    await memberPicker.selectOption(String(member))
    await expect(importText).toHaveValue('')
    await memberPicker.selectOption(own)
    await expect(page.locator('[data-rule-start]')).toHaveValue('09:35')
    await expect(importText).toHaveValue('成员 A 日程输入草稿')
    await expect(page.locator('#scheduleImageHint')).toContainText('请重新选择')
    await settingsGroup(page, 'model')
    await expect(page.locator('#s_test')).toBeEnabled()
    // 第 09 步起模型账户按来源展开：上游地址在「自带上游」来源下
    const ownView = page.locator('#s_source [data-model-view=own]')
    if (await ownView.isVisible()) await ownView.click()
    await expect(page.locator('#s_own')).toBeVisible()
    if (!(await page.locator('#s_own').evaluate(e => (e as HTMLDetailsElement).open))) await page.locator('#s_own > summary').click()
    await page.locator('#s_url').fill('https://unsaved.example.invalid/v1')
    await expect(page.locator('#s_test_config')).toContainText('平台模型')
    await expect(page.locator('#s_test_config')).toContainText('表单有未保存的变更')
    const probing = page.waitForResponse(res => res.url().endsWith('/api/admin/test-llm') && res.request().method() === 'POST')
    await page.getByRole('button', { name: '测试已保存配置' }).click()
    const probe = await probing
    expect(probe.request().postDataJSON()).toEqual({})
    expect(await probe.json()).toMatchObject({ ok: true, model_connection: { source: 'platform' } })
    await expect(page.locator('#s_url')).toHaveValue('https://unsaved.example.invalid/v1')
    await expect(page.locator('#s_msg')).toContainText('已保存配置')
    await page.locator('#s_plan').fill('阶段一保存结果验收模型')
    await page.locator('#s_save').click()
    await expect(page.locator('#s_save_result')).toHaveClass(/\bbad\b/)
    await expect(page.locator('#s_url')).toHaveValue('https://unsaved.example.invalid/v1')
    const rejected = await json(await page.request.get('/api/admin/settings', { headers: auth }))
    expect(rejected.config.planner_model).not.toBe('阶段一保存结果验收模型')
    await page.locator('#s_url').fill('')
    await page.locator('#s_save').click()
    await expect(page.locator('#s_save_result')).toHaveText('设置已保存。')
    const settings = await json(await page.request.get('/api/admin/settings', { headers: auth }))
    expect(settings.config.planner_model).toBe('阶段一保存结果验收模型')
    expect(settings.relay.upstream_url).not.toBe('https://unsaved.example.invalid/v1')

    await taskView(page, 'schedule')
    await expect(page.locator('[data-rule-start]')).toHaveValue('09:35')
    await expect(importText).toHaveValue('成员 A 日程输入草稿')
    let showExtracted = false
    await page.route(/\/api\/schedules\/import(?:\?.*)?$/, route => route.fulfill({ json: { ok: true } }))
    const scheduleGet = /\/api\/schedules(?:\?.*)?$/
    await page.route(scheduleGet, async route => {
      if (!showExtracted || route.request().method() !== 'GET') return route.continue()
      const response = await route.fetch()
      const original = await response.json()
      await route.fulfill({ response, json: {
        ...original, draft: { state: 'done', result: {
          default_available: true, rules: [{ day: 'mon', start: '10:00', end: '11:00', kind: 'free' }],
        } },
      } })
    })
    await page.getByRole('button', { name: 'AI 提取时段' }).click()
    await expect(page.locator('#scheduleStatus')).toContainText('AI 正在提取')
    await page.locator('[data-rule-start]').fill('09:45')
    showExtracted = true
    await expect(page.locator('#scheduleUseImport')).toBeVisible()
    await expect(page.locator('[data-rule-start]')).toHaveValue('09:45')
    await page.unroute(scheduleGet)
    await page.locator('#scheduleEditor button[type=submit]').click()
    await expect(page.locator('#scheduleStatus')).toHaveText('日程已保存。')
    const saved = await json(await page.request.get('/api/schedules', { headers: auth }))
    expect(saved.calendar.rules[0].start).toBe('09:45')
    await choose(page, '#team-picker', b.team_id)
    await expect(chat).toHaveValue('团队 B 的未发送消息')
    await expect(importText).toHaveValue('')
    await settingsGroup(page, 'members')
    await page.locator('#accountLogout').click()
    await expect(page.locator('#login')).toBeVisible()
    const drafts = await page.evaluate(() => Object.keys(localStorage).filter(key => key.startsWith('tm_draft_v1/account/')))
    expect(drafts).toEqual([])
  } finally { await teammate.close() }
})
