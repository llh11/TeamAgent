// 第 25 步：样式整合的计算样式对比。把工作台每个元素的计算样式写成 JSON，整合前后各跑一次再比较，
// 比截图更细（隐藏的设置面板、弹窗里的元素也会比较）。
// 用法：STYLE_SNAPSHOT=before.json npm --prefix hub/web run e2e -- style_snapshot.spec.ts
//       python scripts/style_diff.py before.json after.json
// 审计模式：python scripts/css_important_audit.py list hub/web/refresh.css decls.json
//       IMPORTANT_AUDIT=decls.json STYLE_SNAPSHOT=result.json npm --prefix hub/web run e2e -- style_snapshot.spec.ts
//       python scripts/css_important_audit.py apply hub/web/refresh.css result.json
import { randomUUID } from 'node:crypto'
import { readFileSync, writeFileSync } from 'node:fs'
import { expect, test, type APIResponse, type Browser, type Page } from '@playwright/test'

const OUT = process.env.STYLE_SNAPSHOT || ''
const AUDIT = process.env.IMPORTANT_AUDIT || ''
const PASSWORD = 'playwright-local-genuine-password'
const WIDTHS = { wide: { width: 1440, height: 900 }, phone: { width: 390, height: 844 } } as const
const PROPS = ['display', 'position', 'visibility', 'opacity', 'color', 'background-color', 'background-image', 'border-top-width', 'border-top-style',
  'border-top-color', 'border-bottom-width', 'border-left-width', 'border-radius', 'box-shadow', 'font-size', 'font-weight', 'font-family', 'line-height',
  'text-align', 'text-transform', 'letter-spacing', 'white-space', 'padding-top', 'padding-right', 'padding-bottom', 'padding-left', 'margin-top',
  'margin-right', 'margin-bottom', 'margin-left', 'width', 'height', 'min-height', 'max-width', 'gap', 'flex-direction', 'flex-wrap', 'justify-content',
  'align-items', 'grid-template-columns', 'overflow-x', 'overflow-y', 'z-index', 'top', 'left', 'cursor', 'outline-style', 'text-decoration-line']

async function ok(res: APIResponse) {
  expect(res.ok(), await res.text()).toBeTruthy()
  return res.json()
}

async function account(browser: Browser, name: string) {
  const ctx = await browser.newContext({ baseURL: 'http://127.0.0.1:38240' })
  const username = 's' + randomUUID().slice(0, 10).replace(/-/g, '')
  await ok(await ctx.request.post('/api/accounts/register', { data: { agree: true, username, name, password: PASSWORD } }))
  return ctx
}

function dump(page: Page, props: string[]) {
  return page.evaluate((props) => {
    const key = (el: Element): string => {
      const parts: string[] = []
      for (let e: Element | null = el; e && e !== document.documentElement; e = e.parentElement) {
        if (e.id && !/\d{3,}/.test(e.id)) { parts.unshift('#' + e.id); break }
        const cls = Array.from(e.classList).filter(c => !/\d{3,}/.test(c)).sort().join('.')
        const same = e.parentElement ? Array.from(e.parentElement.children).filter(s => s.tagName === e!.tagName) : [e]
        parts.unshift(e.tagName.toLowerCase() + (cls ? '.' + cls : '') + (same.length > 1 ? `:${same.indexOf(e)}` : ''))
      }
      return parts.join('>')
    }
    const out: Record<string, Record<string, string>> = {}
    for (const el of Array.from(document.body.querySelectorAll('*'))) {
      if (['SCRIPT', 'STYLE', 'TEMPLATE', 'svg', 'path'].includes(el.tagName)) continue
      const cs = getComputedStyle(el), row: Record<string, string> = {}
      for (const p of props) row[p] = cs.getPropertyValue(p)
      out[key(el)] = row
    }
    return out
  }, props)
}

type Decl = { id: number, selector: string, media: string, prop: string, start: number, end: number, conservative: boolean }

// 逐条去掉 !important，比较匹配元素的计算样式；覆盖层规则移到紧跟 app-bundle.css 的 <style> 里，层叠顺序不变
function audit(page: Page, text: string, decls: Decl[]) {
  return page.evaluate(({ text, decls }) => {
    const link = Array.from(document.querySelectorAll<HTMLLinkElement>('link[rel=stylesheet]')).find(l => l.href.includes('app-bundle.css'))
    const sheet = link?.sheet
    if (!link || !sheet) throw new Error('app-bundle.css 未加载')
    const probe = new CSSStyleSheet()
    probe.replaceSync(text)
    const n = probe.cssRules.length, total = sheet.cssRules.length
    for (let k = 0; k < n; k++) {
      if (sheet.cssRules[total - n + k].cssText !== probe.cssRules[k].cssText) throw new Error('覆盖层规则与打包文件末尾不一致：' + k)
    }
    for (let k = 0; k < n; k++) sheet.deleteRule(sheet.cssRules.length - 1)
    const style = document.createElement('style')
    style.textContent = text
    link.after(style)
    const longhands = (prop: string) => {
      const s = document.createElement('div').style
      s.setProperty(prop, 'inherit')
      return s.length ? [...Array(s.length).keys()].map(i => s.item(i)) : [prop]
    }
    const needed: number[] = [], matched: number[] = []
    for (const d of decls) {
      if (d.conservative || (d.media && !matchMedia(d.media).matches)) continue
      let els: Element[]
      try { els = Array.from(document.querySelectorAll(d.selector)) } catch { needed.push(d.id); continue }
      if (!els.length) continue
      matched.push(d.id)
      const props = longhands(d.prop)
      const read = () => els.map(e => { const cs = getComputedStyle(e); return props.map(p => cs.getPropertyValue(p)).join('|') }).join('\n')
      const before = read()
      style.textContent = text.slice(0, d.start) + text.slice(d.end)
      const after = read()
      style.textContent = text
      if (before !== after) needed.push(d.id)
    }
    return { needed, matched }
  }, { text, decls })
}

test('computed style snapshot of the workspace', async ({ browser }) => {
  test.skip(!OUT, '只在样式整合对比时运行（设置 STYLE_SNAPSHOT）')
  test.setTimeout(1_200_000)
  const decls: Decl[] = AUDIT ? JSON.parse(readFileSync(AUDIT, 'utf8')).declarations : []
  const refresh = AUDIT ? readFileSync(JSON.parse(readFileSync(AUDIT, 'utf8')).file, 'utf8') : ''
  const needed = new Set<number>(), matched = new Set<number>()
  const owner = await account(browser, '所有者')
  const team = await ok(await owner.request.post('/api/accounts/teams', { data: { name: '样式团队', kind: 'dev' } }))
  const auth = { Authorization: 'Bearer ' + team.token }
  const ctx = await account(browser, '普通成员')
  const inv = await ok(await owner.request.post('/api/team/invitations', { headers: auth, data: { label: '普通成员' } }))
  const joined = await ok(await ctx.request.post('/api/accounts/join', { data: { code: inv.code } }))
  const me = await ok(await ctx.request.get('/api/overview', { headers: { Authorization: 'Bearer ' + joined.token } }))
  const dev = (await ok(await owner.request.post('/api/projects', { headers: auth, data: { name: '研发项目', kind: 'dev' } }))).id
  const research = (await ok(await owner.request.post('/api/projects', { headers: auth, data: { name: '科研项目', kind: 'research' } }))).id
  for (const title of ['登录接口', '支付回调', '订单列表页面']) {
    await ok(await owner.request.post('/api/tasks', { headers: { ...auth, 'X-Project-ID': dev }, data: { title, accept: '接口返回正确', assignee: me.me.id } }))
  }
  const result: Record<string, Record<string, Record<string, string>>> = {}
  const record = async (page: Page, name: string) => {
    if (AUDIT) {
      const r = await audit(page, refresh, decls)
      r.needed.forEach(x => needed.add(x))
      r.matched.forEach(x => matched.add(x))
      await page.reload()
      await page.waitForLoadState('networkidle')
    } else {
      result[name] = await dump(page, PROPS)
    }
  }
  const cases = [['owner', owner, team.token as string], ['member', ctx, joined.token as string]] as const
  for (const [role, c, token] of cases) {
    for (const [kind, project] of [['dev', dev], ['research', research]] as const) {
      for (const size of Object.keys(WIDTHS) as (keyof typeof WIDTHS)[]) {
        const page = await c.newPage()
        await page.setViewportSize(WIDTHS[size])
        await page.goto(`/app?project=${project}#t=${token}`)
        await expect.poll(() => page.evaluate(() => Boolean((window as unknown as { TeamAgentWorkspace?: unknown }).TeamAgentWorkspace))).toBeTruthy()
        await page.waitForLoadState('networkidle')
        const base = `${role}-${kind}-${size}`
        await record(page, base)
        if (size === 'wide') {   // 依次切到各个视图（任务视图、设置），每个状态记一次
          for (const sel of ['[data-task-view]', '[data-hub-view]', '[data-model-view]', '[data-go-settings]']) {
            const n = await page.locator(sel).count()
            for (let i = 0; i < n; i++) {
              const el = page.locator(sel).nth(i)
              if (!(await el.isVisible())) continue
              const label = (await el.getAttribute(sel.slice(1, -1))) || String(i)
              if (await el.click({ timeout: 3000 }).then(() => true, () => false)) {
                await page.waitForTimeout(300)
                await record(page, `${base}:${sel.slice(6, -1)}=${label}`)
              }
            }
          }
        }
        await page.close()
      }
    }
  }
  writeFileSync(OUT, JSON.stringify(AUDIT ? { needed: [...needed], matched: [...matched] } : result))
})
