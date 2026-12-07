import { randomUUID } from 'node:crypto'
import { expect, test, type APIRequestContext, type APIResponse, type Page } from '@playwright/test'

const auth = (token: string, project = 'default') => ({Authorization: 'Bearer ' + token, 'X-Project-ID': project})
async function json(r: APIResponse) {
  expect(r.ok(), await r.text()).toBeTruthy()
  return r.json()
}
async function register(request: APIRequestContext, name: string) {
  await json(await request.post('/api/accounts/register', {data: { agree: true,
    username: name + '_' + randomUUID().slice(0, 8), password: 'phase-two-synthetic-password', name,
  }}))
}
async function task(request: APIRequestContext, headers: ReturnType<typeof auth>, title: string) {
  const r = await json(await request.post('/a2a', {headers, data: {
    jsonrpc: '2.0', id: 1, method: 'tasks/send',
    params: {message: {parts: [{text:title}]}, metadata: {owns: [`src/${randomUUID().slice(0,8)}/`], accept: '校验结果'}},
  }}))
  return Number(r.result.id)
}
async function enter(page: Page, token: string) {
  await page.goto('/app?phase2=' + randomUUID() + '#t=' + token)
  await expect(page.locator('#project-picker')).toBeVisible()
}
async function selectProject(page: Page, project: string) {
  await Promise.all([page.waitForEvent('load'), page.locator('#project-picker').selectOption(project)])
  await expect(page.locator('#project-picker')).toHaveValue(project)
}
async function firstScreen(page: Page) {
  const task = page.locator('#project-tasks-title')
  const row = page.locator('#cols .trow:visible').first()
  await expect(task).toBeInViewport()
  await expect(row).toBeInViewport()
}
async function visibleHeading(page: Page, id: string) {
  await expect(page.locator(id)).toBeInViewport()
  await expect.poll(()=>page.locator(id).evaluate(e =>
    e.getBoundingClientRect().top - document.querySelector('header.top')!.getBoundingClientRect().bottom)).toBeGreaterThanOrEqual(0)
}

test('desktop first screen, compact solo onboarding and navigation at 390 and 320 px', async ({page}) => {
  await page.setViewportSize({width:1440,height:900})
  await register(page.request, 'solo_stage2')
  const team = await json(await page.request.post('/api/accounts/teams', {data:{name:'单人成员验收团队',kind:'dev',brief:'合成的开发目标'}}))
  const h = auth(team.token)
  await task(page.request,h,'首屏研发执行任务')
  const longName = '科研工作区长名称样例用于校验任务论文和多个二级区域'.repeat(3)
  const p = await json(await page.request.post('/api/projects',{headers:h,data:{kind:'research',name:longName,brief:'核对科研布局'}}))
  const researchHeaders = auth(team.token,p.project_id)
  await task(page.request,researchHeaders,'首屏科研执行任务')
  const extras: string[] = []
  page.on('request',request=>{
    const path = new URL(request.url()).pathname
    if (/^\/api\/(?:git|pilot|runners)\//.test(path) || path === '/api/me/todo') extras.push(path)
  })
  await enter(page,team.token)
  await firstScreen(page)
  await expect(page.locator('#getting-started')).toContainText('/ 4')
  await expect(page.getByRole('button',{name:'邀请成员（可选）'})).toBeVisible()
  await page.getByRole('button',{name:'收起',exact:true}).click()
  await expect(page.getByRole('button',{name:'展开上手清单'})).toBeVisible()
  await page.reload()
  await expect(page.getByRole('button',{name:'展开上手清单'})).toBeVisible()
  await page.locator('header.top .compact-menu > summary').click()
  await page.getByRole('button',{name:'新手引导'}).click()
  await page.getByRole('button',{name:'开始了解'}).click()
  await expect(page.locator('#tourTitle')).toHaveText('上手清单（实时同步）')
  await page.getByRole('button',{name:'跳过引导'}).click()
  await expect(page.locator('.tour')).toHaveCount(0)
  await expect(page.getByRole('button',{name:'邀请成员（可选）'})).toBeVisible()
  await page.getByRole('button',{name:'我的待办'}).click()
  await expect(page.getByRole('dialog',{name:'我的待办'})).toContainText('暂无待办')
  await page.keyboard.press('Escape')
  expect(extras).toEqual(['/api/me/todo'])
  await selectProject(page,p.project_id)
  await firstScreen(page)
  expect(await page.locator('#project-picker').getAttribute('title')).toContain(longName + ' · 进行中')
  await expect(page.locator('#workspace-title')).toHaveCount(0)
  await expect(page.locator('.workspace-nav').getByRole('link',{name:'论文'})).toBeInViewport()
  await page.setViewportSize({width:1024,height:768})
  await firstScreen(page)
  await page.setViewportSize({width:390,height:844})
  const nav=page.locator('.workspace-nav')
  await expect(nav.getByRole('link',{name:'对话'})).toBeInViewport()
  await expect(nav.getByRole('link',{name:'任务'})).toBeInViewport()
  await nav.getByRole('link',{name:'对话'}).press('Enter')
  await visibleHeading(page,'#conversation-title')
  await expect(page.locator('#conversation-title')).toBeFocused()
  await nav.getByRole('link',{name:'任务'}).click()
  await visibleHeading(page,'#project-tasks-title')
  await page.goto('/app#conversation')
  await visibleHeading(page,'#conversation-title')
  await page.setViewportSize({width:320,height:800})
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBe(320)
  // 第 08 步起工具箱并入「交付」面板：复现、算力与试点在交付的「接入与算力」页签
  await nav.getByRole('link',{name:'交付'}).click()
  expect(extras).toEqual(['/api/me/todo'])
  await page.getByRole('tab',{name:'复现、算力与试点'}).click()
  await expect(page.locator('#sfPaperSel')).toBeVisible()
  await expect(page.locator('#sfPaperSel option')).not.toHaveCount(1)
  await expect.poll(()=>page.evaluate(()=>document.documentElement.scrollWidth)).toBe(320)
  await page.goto('/app?legacy=phase2#surface-research-panel')
  await expect(page.locator('#sfPaperSel')).toBeVisible()
  await expect(page.getByRole('heading',{name:'科研试点测量'})).toBeVisible()
  await expect(page.locator('#sfPilotSource')).toBeVisible()
  await expect.poll(()=>page.evaluate(()=>document.documentElement.scrollWidth)).toBe(320)
})

test('personal todo scope, cross-project review, and exact batch preview against the real Hub', async ({page,browser}) => {
  const member = await browser.newContext({baseURL:'http://127.0.0.1:38240'})
  try {
    await register(page.request,'owner_stage2')
    await register(member.request,'reviewer_stage2')
    const team=await json(await page.request.post('/api/accounts/teams',{data:{name:'待办验收团队',kind:'dev'}}))
    const h=auth(team.token)
    const invite=await json(await page.request.post('/api/team/invitations',{headers:h,data:{label:'独立审核人'}}))
    const joined=await json(await member.request.post('/api/accounts/join',{data:{code:invite.code}}))
    const mh=auth(joined.token)
    const reviewer=(await json(await member.request.get('/api/overview',{headers:mh}))).me.id
    const owner=(await json(await page.request.get('/api/overview',{headers:h}))).me.id
    await json(await page.request.post('/api/admin/settings',{headers:h,data:{require_owner_confirm:true}}))
    const a=await task(member.request,mh,'待确认任务一')
    const b=await task(member.request,mh,'待确认任务二')
    const privateTask=await task(page.request,h,'所有者自己的确认项')
    expect((await member.request.get('/api/me/todo?target=task_confirm:'+privateTask,{headers:mh})).status()).toBe(404)

    const research=await json(await page.request.post('/api/projects',{headers:h,data:{name:'审核所在科研项目',kind:'research'}}))
    const rh=auth(team.token,research.project_id), rrh=auth(joined.token,research.project_id)
    const list=await json(await page.request.get('/api/papers',{headers:rh}))
    const paper=list.papers[0].id
    const section=await json(await page.request.post('/api/papers/'+paper+'/sections',{headers:rh,data:{title:'材料和流程',mode:'human',owner,reviewer}}))
    const sp='/api/papers/sections/'+section.section_id
    const saved=await json(await page.request.post(sp+'/save',{headers:rh,data:{base_rev:0,content:'本节描述实验数据、执行步骤和可以复核的结果。'.repeat(8)}}))
    await json(await page.request.post(sp+'/submit',{headers:rh,data:{base_rev:saved.rev,confirm_ai:true}}))
    const human=await json(await page.request.post('/api/human/tasks',{headers:rh,data:{title:'人的独立审核成果',criteria:['核对内容'],assignee:owner,reviewer,execution_mode:'human'}}))
    const submitted=await json(await page.request.post('/api/human/tasks/'+human.task_id+'/submit',{headers:rh,
      data:{note:'这是已经检查过的合成验收文件说明',checks:[{done:true}]}}))
    await json(await page.request.post('/api/issues',{headers:rh,data:{title:'核对研究问题',body:'请核对合成的数据清单',to:reviewer,scope_kind:'project'}}))

    const reviewerPage=await member.newPage()
    await enter(reviewerPage,joined.token)
    const feed=reviewerPage.getByRole('dialog',{name:'我的待办'})
    const open=()=>reviewerPage.getByRole('button',{name:'我的待办'}).click()
    await open()
    await expect(feed).toContainText('材料和流程')
    await expect(feed).not.toContainText('所有者自己的确认项')
    await feed.getByRole('button',{name:'批量确认当前项目（2 项）'}).click()
    await expect(feed.getByRole('heading',{name:'确认放行 2 项分工'})).toBeVisible()
    await expect(feed).toContainText('待确认任务一')
    await expect(feed).toContainText('待确认任务二')
    const late=await task(member.request,mh,'展示预览后新增的任务')
    const write=reviewerPage.waitForResponse(r=>r.url().endsWith('/api/tasks/confirm-mine')&&r.request().method()==='POST')
    await feed.getByRole('button',{name:'确认放行'}).click()
    expect((await (await write).json()).task_ids.sort()).toEqual([a,b].sort())
    await expect(feed).toContainText('展示预览后新增的任务')
    expect((await json(await member.request.get('/api/me/todo?target=task_confirm:'+late,{headers:mh}))).item.id).toBe(late)
    await feed.getByRole('button',{name:/展示预览后新增的任务/}).click()
    await expect(reviewerPage.getByRole('dialog').getByText('展示预览后新增的任务',{exact:false})).toBeVisible()
    await reviewerPage.keyboard.press('Escape')
    await open()
    expect((await member.request.get('/api/me/todo?target=paper_review:'+section.section_id,{headers:mh})).status()).toBe(404)
    const lookup=reviewerPage.waitForResponse(r=>r.url().includes('/api/me/todo?target=paper_review'))
    await feed.getByRole('button',{name:/材料和流程/}).click()
    expect((await lookup).request().headers()['x-project-id']).toBe(research.project_id)
    await expect(reviewerPage.locator('dialog.px-dialog')).toContainText('审核章节：材料和流程')
    await reviewerPage.keyboard.press('Escape')

    await open()
    await feed.getByRole('button',{name:/核对研究问题/}).click()
    await expect(reviewerPage.locator('dialog.hx-dialog[open]')).toContainText('核对研究问题')
    await reviewerPage.keyboard.press('Escape')
    await open()
    await feed.getByRole('button',{name:/人的独立审核成果/}).click()
    await expect(reviewerPage.locator('dialog.hx-dialog[open]')).toContainText('逐条审核')
    await reviewerPage.keyboard.press('Escape')
    await open()
    await expect(feed).toContainText('人的独立审核成果')
    await json(await member.request.post('/api/human/submissions/'+submitted.submission_id+'/review',{
      headers:rrh,data:{decision:'approve',items:[{pass:true}]},
    }))
    await feed.getByRole('button',{name:/人的独立审核成果/}).click()
    await expect(reviewerPage.locator('#toasts')).toContainText('该待办已处理')
  } finally { await member.close() }
})
