import { randomUUID } from 'node:crypto'
import { expect, test } from '@playwright/test'

// 第 09 段：官网主按钮 → 注册页；模板一键建团队；新手引导 4 步全部显示且不跳页
const password = 'Pw-' + randomUUID().slice(0, 8) + '!a1'

for (const [label, size] of [['desktop', { width: 1280, height: 860 }], ['mobile-390', { width: 390, height: 844 }]] as const) {
  test.describe(`官网与新手引导 · ${label}`, () => {
    test.use({ viewport: size })

    test('官网主按钮直接打开注册页', async ({ page }) => {
      await page.goto('/')
      await expect(page.locator('text=在网页上给团队分工、收成果、看进度')).toBeVisible()
      await page.locator('[data-signup]').first().click()
      await expect(page.locator('#accountSubmit')).toHaveText('注册账号')
      await expect(page).not.toHaveURL(/signup=1/)
      await page.screenshot({ path: `test-results/landing-signup-${label}.png`, fullPage: false })
    })

    test('模板一键建团队，示例任务可见，引导 4 步不跳页', async ({ page }) => {
      await page.request.post('/api/accounts/register', { data: { agree: true, username: 'tpl_' + randomUUID().slice(0, 8), name: '模板用户', password } })
      await page.goto('/app')
      await page.locator('[data-wl-tpl=event]').click()
      await expect(page.locator('[data-wl="create"] input[name=name]')).toHaveValue('活动筹备组')
      await page.locator('[data-wl="create"] button[type=submit]').click()
      await expect(page.locator('#project-picker')).toBeVisible({ timeout: 30000 })   // 建团队要初始化团队库，桌面环境下可能要 6–7 秒
      await page.locator('#firstSteps [data-fs=invite]').click({ timeout: 5000 }).catch(() => {})
      await expect(page.locator('.task-panel')).toContainText('写活动通知', { timeout: 15000 })
      const url = page.url()
      await page.locator('#tourStart').click({ force: true }).catch(async () => { await page.evaluate(() => (window as Window & { startTour?: () => void }).startTour?.()) })
      for (let i = 1; i <= 4; i++) {
        await expect(page.locator('.tour-count')).toHaveText(`${i} / 4`)
        await expect(page.locator('#tourTitle')).toContainText(`第 ${i} 步 / 共 4 步`)
        expect(page.url()).toBe(url)
        await page.keyboard.press('ArrowRight')
      }
      await page.screenshot({ path: `test-results/template-team-${label}.png`, fullPage: true })
    })
  })
}
