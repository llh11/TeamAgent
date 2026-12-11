import { randomUUID } from 'node:crypto'
import { expect, test, type APIRequestContext, type APIResponse, type Page } from '@playwright/test'

// 第 10 段：390px 手机端只填标题建任务 → 被分配人直接打开未开始任务一次提交 → 负责人退回 → 重新提交通过
const password = 'Mobile-' + randomUUID().slice(0, 8) + '!a1'

async function json(response: APIResponse) {
  expect(response.ok(), await response.text()).toBeTruthy()
  return response.json()
}

async function register(request: APIRequestContext, role: string) {
  return json(await request.post('/api/accounts/register', {
    data: { agree: true, username: role + '_' + randomUUID().slice(0, 8), name: role, password },
  }))
}

async function enter(page: Page, token: string) {
  await page.addInitScript(t => {
    if (!sessionStorage.getItem('e2e_entered')) {
      localStorage.setItem('tm_token', t)
      localStorage.setItem('tm_entry', 'token')
      sessionStorage.setItem('e2e_entered', '1')
    }
  }, token)
  await page.goto('/app?mobile_task=' + randomUUID())
  await expect(page.locator('#project-picker')).toBeVisible({ timeout: 30000 })
}

test('390px 手机端：只填标题建任务、未开始直接提交、退回后重新提交', async ({ browser }) => {
  const ownerCtx = await browser.newContext({ baseURL: 'http://127.0.0.1:38240', viewport: { width: 390, height: 844 } })
  const memberCtx = await browser.newContext({ baseURL: 'http://127.0.0.1:38240', viewport: { width: 390, height: 844 } })
  try {
    await register(ownerCtx.request, 'mob_owner')
    await register(memberCtx.request, 'mob_member')
    const team = await json(await ownerCtx.request.post('/api/accounts/teams', { data: { name: '手机端任务验收', kind: 'general' } }))
    const auth = { Authorization: 'Bearer ' + team.token, 'X-Project-ID': 'default' }
    const inv = await json(await ownerCtx.request.post('/api/team/invitations', { headers: auth, data: { label: '成员' } }))
    const joined = await json(await memberCtx.request.post('/api/accounts/join', { data: { code: inv.code } }))
    const memberId = (await json(await memberCtx.request.get('/api/overview', {
      headers: { Authorization: 'Bearer ' + joined.token, 'X-Project-ID': 'default' },
    }))).me.id

    // 1. 负责人只填标题建任务（验证默认表单精简：更多设置折叠、无外露验收条件）
    const ownerPage = await ownerCtx.newPage()
    await enter(ownerPage, team.token)
    await ownerPage.locator('#firstSteps [data-fs=invite]').click({ timeout: 2000 }).catch(() => {})
    await ownerPage.locator('#newTask').click()
    const dlg = ownerPage.locator('dialog:has(form.tv-new)')
    await expect(dlg).toBeVisible()
    await expect(dlg.locator('textarea[name=criteria]')).toHaveCount(0)
    await expect(dlg.locator('details.tv-more')).not.toHaveAttribute('open', '')
    await dlg.locator('input[name=title]').fill('起草活动预算表')
    // 展开更多设置指定给成员（也可不展开直接保存）
    await dlg.locator('details.tv-more summary').click()
    await dlg.locator('select[name=assignee]').selectOption(String(memberId))
    await dlg.locator('button[type=submit]').click()
    await expect(dlg).toBeHidden({ timeout: 15000 })
    await expect(ownerPage.locator('#cols .unified-list')).toContainText('起草活动预算表', { timeout: 15000 })

    // 2. 成员在 390px 手机端直接打开未开始的任务，无需先点“开始执行”，直接看到“提交成果”并一次提交
    const memberPage = await memberCtx.newPage()
    await enter(memberPage, joined.token)
    await expect(memberPage.locator('#cols .unified-list')).toContainText('起草活动预算表', { timeout: 15000 })
    await memberPage.locator('#cols .unified-list .task-open', { hasText: '起草活动预算表' }).click()
    const detail = memberPage.locator('dialog[open]').last()
    await expect(detail).toContainText('下一步')
    await expect(detail.locator('[data-todo-submit]')).toBeVisible()
    await detail.locator('[data-todo-submit]').click({ timeout: 8000 })
    const subDlg = memberPage.locator('dialog[open]:has(textarea[name=note])')
    await expect(subDlg).toBeVisible({ timeout: 8000 })
    await subDlg.locator('textarea[name=note]').fill('第一版活动预算表已整理并核对完成')
    for (const cb of await subDlg.locator('input[data-check]').all()) await cb.check()
    await subDlg.locator('button[type=submit]').click({ timeout: 8000 })
    await expect(subDlg).toBeHidden({ timeout: 15000 })

    // 3. 负责人退回修改（通过接口审核退回），成员在详情看到原因并直接重新提交
    const tasks = await json(await ownerCtx.request.get('/api/human/tasks', { headers: auth }))
    const ht = tasks.tasks.find((x: { title: string }) => x.title === '起草活动预算表')
    expect(ht).toBeTruthy()
    const td = await json(await ownerCtx.request.get(`/api/human/tasks/${ht.id}`, { headers: auth }))
    const sid = td.submissions[0].id
    await json(await ownerCtx.request.post(`/api/human/submissions/${sid}/review`, {
      headers: auth, data: { decision: 'rework', comment: '请补充场地押金明细', items: [] },
    }))

    await memberPage.reload()
    await expect(memberPage.locator('#cols .unified-list')).toContainText('起草活动预算表', { timeout: 15000 })
    await memberPage.locator('#cols .unified-list .task-open', { hasText: '起草活动预算表' }).click()
    const reworkDetail = memberPage.locator('dialog[open]').last()
    await expect(reworkDetail).toContainText('请补充场地押金明细')
    await reworkDetail.locator('[data-todo-submit]').click()
    const resubDlg = memberPage.locator('dialog[open]').last()
    await resubDlg.locator('textarea[name=note]').fill('已补充场地押金明细并重新核对完成')
    for (const cb of await resubDlg.locator('input[data-check]').all()) await cb.check()
    await resubDlg.locator('button[type=submit]').click()
    await expect(resubDlg).toBeHidden({ timeout: 15000 })
  } finally {
    await ownerCtx.close()
    await memberCtx.close()
  }
})
