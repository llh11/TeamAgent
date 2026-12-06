import { randomUUID } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import { expect, test, type APIResponse, type Page } from '@playwright/test'

async function json(response: APIResponse) {
  expect(response.ok(), await response.text()).toBeTruthy()
  return response.json()
}

async function createProject(page: Page, name: string, kind: 'dev' | 'research') {
  await expect(page.locator('#project-picker')).toBeVisible()
  await page.locator('header.top .compact-menu > summary').click()
  await page.locator('#new-team-project').click()
  const form = page.locator('#project-new')
  await form.locator('input[name=name]').fill(name)
  await form.locator('select[name=kind]').selectOption(kind)
  const created = page.waitForResponse(res => res.url().endsWith('/api/projects') && res.request().method() === 'POST')
  await form.getByRole('button', { name: '创建项目' }).click()
  const response = await created
  expect(response.ok()).toBeTruthy()
  const selected = page.locator('#project-picker option:checked')
  await expect(selected).toContainText(name)
  const id = await selected.getAttribute('value')
  if (!id || !/^[a-f0-9]{32}$/.test(id)) throw new Error('Expected the newly created project ID')
  return id
}

test('login, project creation, task completion, and independent paper review and export', async ({ page, browser }) => {
  const serverErrors: string[] = []
  page.on('response', response => {
    const path = new URL(response.url()).pathname
    if (response.status() >= 500 && path.startsWith('/api/')) serverErrors.push(path)
  })
  const authorContext = await browser.newContext({ baseURL: 'http://127.0.0.1:38240' })
  try {
    const suffix = randomUUID().slice(0, 8)
    const owner = { agree: true, username: 'owner_' + suffix, name: '科研审阅人', password: 'playwright-local-genuine-password' }
    const writer = { agree: true, username: 'writer_' + suffix, name: '独立作者', password: 'playwright-local-genuine-password' }
    await json(await page.request.post('/api/accounts/register', { data: owner }))
    await json(await page.request.post('/api/accounts/logout', { data: {} }))
    await page.goto('/app')
    await page.locator('#accountUser').fill(owner.username)
    await page.locator('#accountPass').fill(owner.password)
    const signingIn = page.waitForResponse(res => res.url().endsWith('/api/accounts/login') && res.request().method() === 'POST')
    await page.locator('#accountSubmit').click()
    expect((await signingIn).ok()).toBeTruthy()
    const team = await json(await page.request.post('/api/accounts/teams', { data: { name: 'E2E ' + suffix } }))
    const auth = { Authorization: 'Bearer ' + team.token }
    await page.goto('/app?e2e=' + suffix + '#t=' + team.token)
    await expect.poll(() => page.evaluate(() => Boolean(window.TeamAgentWorkspace))).toBeTruthy()
    const dev = await createProject(page, '可回归研发项目', 'dev')
    const devHeaders = { ...auth, 'X-Project-ID': dev }
    const delegated = await json(await page.request.post('/a2a', { headers: devHeaders, data: {
      jsonrpc: '2.0', id: 1, method: 'tasks/send',
      params: { message: { parts: [{ text: '编排工作区验收' }] }, metadata: { owns: ['src/'], accept: '检查项目文件' } },
    } }))
    const task = delegated.result.id
    await json(await page.request.post(`/api/tasks/${task}/start`, { headers: devHeaders, data: {} }))
    expect((await json(await page.request.post(`/api/tasks/${task}/progress`, {
      headers: devHeaders, data: { status: 'done' },
    }))).status).toBe('done')

    await json(await authorContext.request.post('/api/accounts/register', { data: writer }))
    const invite = await json(await page.request.post('/api/team/invitations', { headers: auth, data: { label: '作者' } }))
    const joined = await json(await authorContext.request.post('/api/accounts/join', { data: { code: invite.code } }))
    const research = await createProject(page, '科研回归项目', 'research')
    const adminHeaders = { ...auth, 'X-Project-ID': research }
    const writerHeaders = { Authorization: 'Bearer ' + joined.token, 'X-Project-ID': research }
    const writerOverview = await json(await authorContext.request.get('/api/overview', { headers: writerHeaders }))
    const listed = await json(await page.request.get('/api/papers', { headers: adminHeaders }))
    const paper = listed.papers[0].id
    const section = await json(await page.request.post(`/api/papers/${paper}/sections`, {
      headers: adminHeaders, data: { title: '材料和流程', mode: 'human', owner: writerOverview.me.id },
    }))
    const path = '/api/papers/sections/' + section.section_id
    const text = '本节记录实际的测试步骤、输入材料与可以复核的导出结果。'.repeat(6)
    const saved = await json(await authorContext.request.post(path + '/save', {
      headers: writerHeaders, data: { content: text, base_rev: 0 },
    }))
    const submitted = await json(await authorContext.request.post(path + '/submit', {
      headers: writerHeaders, data: { base_rev: saved.rev, confirm_ai: true },
    }))
    const decision = { decision: 'approve', rev: submitted.rev, comment: '已核对送审版本和导出材料。' }
    const selfReview = await authorContext.request.post(path + '/review', { headers: writerHeaders, data: decision })
    expect(selfReview.status()).toBe(403)
    await page.reload()
    const paperView = page.locator('#research-workspace')
    await expect(paperView).toBeVisible()
    await paperView.locator('[data-px=review][data-id="' + section.section_id + '"]').click()
    const review = page.getByRole('dialog').filter({ hasText: '审核章节：材料和流程' })
    await review.locator('textarea[name=comment]').fill(decision.comment)
    const approval = page.waitForResponse(res => res.url().endsWith(path + '/review') && res.request().method() === 'POST')
    await review.locator('button[value=approve]').click()
    const approved = await approval
    expect(approved.ok()).toBeTruthy()
    expect((await approved.json()).status).toBe('done')
    await expect(review).toBeHidden()
    await expect(paperView.locator('[data-px=review][data-id="' + section.section_id + '"]')).toHaveCount(0)
    await paperView.locator('[data-px="download"]').click({ timeout: 10_000 })
    const pick = page.getByRole('dialog').filter({ hasText: '下载稿件' })
    await expect(pick.locator('input[name=fmt][value=md]')).toBeChecked()
    const downloading = page.waitForEvent('download', { timeout: 10_000 })
    await pick.getByRole('button', { name: '下载', exact: true }).click({ timeout: 10_000 })
    const download = await downloading
    const markdown = await readFile(await download.path(), 'utf8')
    expect(markdown).toContain('材料和流程')
    expect(markdown).toContain(text)
    expect(serverErrors).toEqual([])
  } finally {
    await authorContext.close()
  }
})
