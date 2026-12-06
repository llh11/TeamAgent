// 第 25 步：样式底座整合的截图基线。三种角色（所有者 / 管理员 / 普通成员）、研发和科研项目、
// 1440 / 1024 / 390 三种宽度、空状态和有数据两种情况，共 21 张。
// 生成基线：npm --prefix hub/web run e2e -- visual.spec.ts --update-snapshots
// 对比：npm --prefix hub/web run e2e -- visual.spec.ts（差异超过阈值即失败；有意的调整要在汇报中说明后更新基线）
import { randomUUID } from 'node:crypto'
import { expect, test, type APIRequestContext, type Browser, type Page } from '@playwright/test'

const BASE = 'http://127.0.0.1:38240'
const WIDTHS = { wide: { width: 1440, height: 900 }, mid: { width: 1024, height: 800 }, phone: { width: 390, height: 844 } } as const
const PASSWORD = 'playwright-local-genuine-password'
// 时间、编号等每次运行都会变化的内容遮住，只比较版式
const VOLATILE = ['time', '.ts', '.sub time', '[data-time]', '.notify-count', '#project-picker', '.mono']

async function ok(res: Awaited<ReturnType<APIRequestContext['post']>>) {
  expect(res.ok(), await res.text()).toBeTruthy()
  return res.json()
}

async function account(browser: Browser, name: string) {
  const ctx = await browser.newContext({ baseURL: BASE })
  const username = 'v' + randomUUID().slice(0, 10).replace(/-/g, '')
  await ok(await ctx.request.post('/api/accounts/register', { data: { agree: true, username, name, password: PASSWORD } }))
  return ctx
}

async function shot(page: Page, name: string) {
  await page.waitForLoadState('networkidle')
  await page.addStyleTag({ content: '*,*::before,*::after{animation:none!important;transition:none!important;caret-color:transparent!important}' })
  await expect(page).toHaveScreenshot(name + '.png', {
    fullPage: false, maxDiffPixelRatio: 0.01, mask: VOLATILE.map(s => page.locator(s)),
  })
}

test.describe.configure({ mode: 'serial' })

test('visual baseline: roles × project kinds × widths × empty/data', async ({ browser }) => {
  test.setTimeout(600_000)
  const owner = await account(browser, '所有者')
  const team = await ok(await owner.request.post('/api/accounts/teams', { data: { name: '截图团队', kind: 'dev' } }))
  const auth = { Authorization: 'Bearer ' + team.token }
  const joinAs = async (name: string) => {
    const ctx = await account(browser, name)
    const inv = await ok(await owner.request.post('/api/team/invitations', { headers: auth, data: { label: name } }))
    const joined = await ok(await ctx.request.post('/api/accounts/join', { data: { code: inv.code } }))
    const me = await ok(await ctx.request.get('/api/overview', { headers: { Authorization: 'Bearer ' + joined.token } }))
    return { ctx, token: joined.token as string, id: me.me.id as number }
  }
  const admin = await joinAs('管理员')
  const member = await joinAs('普通成员')
  await ok(await owner.request.post(`/api/team/members/${admin.id}`, { headers: auth, data: { name: '管理员', role: 'admin' } }))
  const dev = (await ok(await owner.request.post('/api/projects', { headers: auth, data: { name: '研发项目', kind: 'dev' } }))).id
  const research = (await ok(await owner.request.post('/api/projects', { headers: auth, data: { name: '科研项目', kind: 'research' } }))).id

  const open = async (ctx: typeof owner, token: string, project: string, size: keyof typeof WIDTHS) => {
    const page = await ctx.newPage()
    await page.setViewportSize(WIDTHS[size])
    await page.goto(`/app?project=${project}#t=${token}`)
    await expect.poll(() => page.evaluate(() => Boolean((window as unknown as { TeamAgentWorkspace?: unknown }).TeamAgentWorkspace))).toBeTruthy()
    return page
  }
  // 空状态：所有者，研发与科研，各三种宽度
  for (const [kind, project] of [['dev', dev], ['research', research]] as const) {
    for (const size of Object.keys(WIDTHS) as (keyof typeof WIDTHS)[]) {
      const page = await open(owner, team.token, project, size)
      await shot(page, `empty-owner-${kind}-${size}`)
      await page.close()
    }
  }
  // 有数据：研发项目里加几个不同状态的任务
  const devHeaders = { ...auth, 'X-Project-ID': dev }
  for (const [title, who] of [['登录接口', admin.id], ['支付回调', member.id], ['订单列表页面', member.id], ['数据导出', admin.id]] as const) {
    await ok(await owner.request.post('/api/tasks', { headers: devHeaders, data: { title, accept: '接口返回正确\n有单元测试', assignee: who } }))
  }
  const roles = [['owner', owner, team.token], ['admin', admin.ctx, admin.token], ['member', member.ctx, member.token]] as const
  for (const [role, ctx, token] of roles) {
    for (const size of Object.keys(WIDTHS) as (keyof typeof WIDTHS)[]) {
      const page = await open(ctx, token, dev, size)
      await shot(page, `data-${role}-dev-${size}`)
      await page.close()
    }
  }
  for (const [role, ctx, token] of [roles[0], roles[2]]) {
    for (const size of ['wide', 'phone'] as const) {
      const page = await open(ctx, token, research, size)
      await shot(page, `data-${role}-research-${size}`)
      await page.close()
    }
  }
  // 组织页（第 19 步起）
  const org = await ok(await owner.request.post('/api/orgs', { data: { name: '截图组织' } }))
  for (const size of ['wide', 'phone'] as const) {
    const page = await owner.newPage()
    await page.setViewportSize(WIDTHS[size])
    await page.goto('/org?org=' + org.org.id)
    await shot(page, `org-owner-${size}`)
    await page.close()
  }
})
