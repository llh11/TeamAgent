import { randomUUID } from 'node:crypto'
import { expect, test, type APIRequestContext, type APIResponse, type Page } from '@playwright/test'

// 第 04 段：邀请落地页。新账号、已有账号、已登录、刷新、过期、重复使用、已是成员，桌面与 390px 手机
const BASE = 'http://127.0.0.1:38240'
const password = 'Invite-e2e-' + randomUUID().slice(0, 8) + '!a1'

async function json(r: APIResponse) { expect(r.ok(), await r.text()).toBeTruthy(); return r.json() }
async function register(request: APIRequestContext, role: string) {
  const username = role + '_' + randomUUID().slice(0, 8)
  await json(await request.post('/api/accounts/register', { data: { agree: true, username, name: role, password } }))
  return username
}
async function ownerTeam(request: APIRequestContext) {
  await register(request, 'inv_owner')
  const t = await json(await request.post('/api/accounts/teams', { data: { name: '活动筹备组', kind: 'dev' } }))
  return { Authorization: 'Bearer ' + t.token, 'X-Project-ID': 'default' }
}
async function newInvite(request: APIRequestContext, h: Record<string, string>) {
  return json(await request.post('/api/team/invitations', { headers: h, data: { label: 'e2e' } }))
}
const open = (page: Page, code: string) => page.goto('/app?invite=' + encodeURIComponent(code))

async function fillAuth(page: Page, username: string, signup: boolean) {
  await page.locator('#accountUser').fill(username)
  if (signup) { await page.locator('#accountName').fill(username); await page.locator('#accountAgree').check() }
  await page.locator('#accountPass').fill(password)
  await page.locator('#accountSubmit').click()
}
async function confirmJoin(page: Page) {
  const join = page.locator('#welcome [data-wl="join"]')
  await expect(join).toContainText('活动筹备组')
  await expect(page.locator('#welcome [data-wl="create"]')).toHaveCount(0)
  await join.locator('button[type=submit]').click()
  await expect(page.locator('#project-picker')).toBeVisible()
}

for (const [label, size] of [['desktop', { width: 1280, height: 860 }], ['mobile-390', { width: 390, height: 844 }]] as const) {
  test.describe(`邀请落地页 · ${label}`, () => {
    test.use({ viewport: size })

    test('新账号：刷新不丢 → 注册并加入 → 确认后进入团队', async ({ page, browser }) => {
      const owner = await browser.newContext({ baseURL: BASE })
      const { code } = await newInvite(owner.request, await ownerTeam(owner.request))
      await open(page, code)
      const card = page.locator('#inviteLanding')
      await expect(card).toContainText('你被邀请加入「活动筹备组」')
      await expect(card).toContainText('inv_owner')
      await page.reload()
      await expect(card).toContainText('活动筹备组')
      await page.locator('[data-auth=signin]').click()
      await page.locator('[data-auth=signup]').click()
      await expect(card).toBeVisible()
      await page.screenshot({ path: `test-results/invite-landing-${label}.png`, fullPage: true })
      await card.locator('[data-invite-auth=signup]').click()
      await fillAuth(page, 'inv_new_' + randomUUID().slice(0, 6), true)
      await confirmJoin(page)
      await owner.close()
    })

    test('已有账号：登录并加入', async ({ page, browser }) => {
      const owner = await browser.newContext({ baseURL: BASE })
      const { code } = await newInvite(owner.request, await ownerTeam(owner.request))
      const other = await browser.newContext({ baseURL: BASE })
      const username = await register(other.request, 'inv_old')
      await other.close()
      await open(page, code)
      await page.locator('#inviteLanding [data-invite-auth=signin]').click()
      await fillAuth(page, username, false)
      await confirmJoin(page)
      await owner.close()
    })

    test('已登录、已是成员、重复使用、过期', async ({ page, browser }) => {
      const owner = await browser.newContext({ baseURL: BASE })
      const h = await ownerTeam(owner.request)
      const { code } = await newInvite(owner.request, h)
      await register(page.request, 'inv_logged')
      // 已登录：直接显示确认加入
      await open(page, code)
      await confirmJoin(page)
      // 已是成员：提示并直接进入
      await page.evaluate(() => { localStorage.removeItem('tm_token') })
      await open(page, code)
      await expect(page.locator('#project-picker')).toBeVisible()
      // 重复使用：别人打开已用过的链接
      const third = await browser.newContext({ baseURL: BASE })
      const tp = await third.newPage()
      await open(tp, code)
      await expect(tp.locator('#inviteLanding')).toContainText('已经有人用过')
      await expect(tp.locator('#inviteLanding')).toContainText('inv_owner')
      // 已撤销（与过期同一路径，后端单测覆盖过期错误码）
      const inv = await newInvite(owner.request, h)
      await owner.request.post(`/api/team/invitations/${inv.id}/revoke`, { headers: h, data: {} })
      await open(tp, inv.code)
      await expect(tp.locator('#inviteLanding')).toContainText('请联系邀请你的人重新发一个链接')
      await third.close(); await owner.close()
    })
  })
}
