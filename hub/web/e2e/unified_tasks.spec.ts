import { randomUUID } from 'node:crypto'
import { expect, test, type APIRequestContext, type APIResponse, type Page } from '@playwright/test'

// 第 03 段：AI 执行与由人完成的任务共用默认列表和顶部进度；提供 全部 / 我的 / 待我审核 筛选
const password = 'Unified-' + randomUUID().slice(0, 8) + '!a1'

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

// 链接里的长期令牌（#t=）已不再被接受（app.js），这里在页面加载前写入成员令牌，等同用令牌登录
async function enter(page: Page, token: string) {
  await page.addInitScript(t => {
    if (!sessionStorage.getItem('e2e_entered')) {
      localStorage.setItem('tm_token', t); localStorage.setItem('tm_entry', 'token')
      sessionStorage.setItem('e2e_entered', '1')
    }
  }, token)
  await page.goto('/app?unified=' + randomUUID())
  await expect(page.locator('#project-picker')).toBeVisible()
}

const list = (page: Page) => page.locator('#cols .unified-list')

test('人工任务立即可见、刷新仍在、与 AI 任务共用进度，被分配人在「我的」里看到', async ({ page, browser }) => {
  const member = await browser.newContext({ baseURL: 'http://127.0.0.1:38240' })
  try {
    await account(page.request, 'unified_owner')
    await account(member.request, 'unified_member')
    const team = await json(await page.request.post('/api/accounts/teams', { data: { name: '统一列表验收', kind: 'dev' } }))
    const auth = headers(team.token)
    const code = (await json(await page.request.post('/api/team/invitations', { headers: auth, data: { label: '成员' } }))).code
    const joined = await json(await member.request.post('/api/accounts/join', { data: { code } }))
    const memberId = (await json(await member.request.get('/api/overview', { headers: headers(joined.token) }))).me.id

    // 1. 跳过模型配置，直接建一项人工任务：立即出现在默认列表，进度 0 / 1
    await enter(page, team.token)
    await expect(page.locator('#ssProgress')).toHaveText('0 / 0')
    await json(await page.request.post('/api/human/tasks', {
      headers: auth, data: { request_id: randomUUID(), title: '整理活动报名表', criteria: '表格包含全部报名人', assignee: memberId },
    }))
    await page.reload()
    await expect(page.locator('#project-picker')).toBeVisible()
    await expect(list(page)).toContainText('整理活动报名表')
    await expect(list(page).locator('.kind-human').first()).toHaveText('人完成')
    await expect(page.locator('#ssProgress')).toHaveText('0 / 1')
    await expect(page.locator('[data-task-view=humans]')).toHaveCount(0)

    // 刷新后仍在
    await page.reload()
    await expect(list(page)).toContainText('整理活动报名表')
    await expect(page.locator('#ssProgress')).toHaveText('0 / 1')

    // 2. AI 执行的任务进入同一列表，进度分母同步增加（e2e 环境没有模型，由负责人直接建 AI 任务代替 AI 规划）
    for (const title of ['生成报名统计页', '写活动通知草稿']) {
      await json(await page.request.post('/api/tasks', {
        headers: auth, data: { request_id: randomUUID(), title, detail: title, accept: '负责人确认', owns: ['deliver/' + randomUUID().slice(0, 6) + '/'], est_min: 30, priority: 5 },
      }))
    }
    await page.reload()
    await expect(list(page)).toContainText('生成报名统计页')
    await expect(list(page).locator('.kind-agent').first()).toHaveText('AI 执行')
    await expect(page.locator('#ssProgress')).toHaveText('0 / 3')
    await page.screenshot({ path: 'test-results/unified-tasks-desktop.png', fullPage: true })

    // 3. 被分配的成员登录后，默认就是「我的」筛选，能看到这项任务
    const mp = await member.newPage()
    await mp.setViewportSize({ width: 390, height: 844 })
    await enter(mp, joined.token)
    await expect(mp.locator('[data-task-filter=mine]')).toHaveAttribute('aria-pressed', 'true')
    await expect(list(mp)).toContainText('整理活动报名表')
    await expect(list(mp)).not.toContainText('生成报名统计页')
    await expect(mp.locator('#ssProgress')).toHaveText('0 / 3')
    await mp.screenshot({ path: 'test-results/unified-tasks-mobile-390.png', fullPage: true })

    // 切到「全部」能看到两类任务
    await mp.locator('[data-task-filter=all]').click()
    await expect(list(mp)).toContainText('生成报名统计页')
  } finally {
    await member.close()
  }
})
