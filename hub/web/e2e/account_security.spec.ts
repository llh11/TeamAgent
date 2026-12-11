import { randomUUID } from 'node:crypto'
import { expect, test } from '@playwright/test'

// 第 14 段：账号安全界面走查（账号或邮箱登录、注册页邮箱与图形验证码、忘记密码表单、其他登录方式、连续失败触发图形验证码）
test.describe('账号安全与找回密码', () => {
  test('登录页入口、注册页邮箱/图形验证码与忘记密码界面可用', async ({ page }) => {
    await page.goto('/app')
    await expect(page.locator('#login')).toBeVisible()
    await expect(page.locator('label[for="accountUser"]')).toHaveText('账号或邮箱')
    await expect(page.locator('[data-auth="token"]')).toHaveText('其他登录方式')

    // 切到注册页：可见邮箱、验证码与矢量图形验证码（不含明文 <text>）
    await page.locator('[data-auth="signup"]').click()
    await expect(page.locator('#registerEmail')).toBeVisible()
    await expect(page.locator('#captchaBox')).toBeVisible()
    await expect(page.locator('#captchaImg svg path').first()).toBeVisible({ timeout: 10000 })
    await expect(page.locator('#captchaImg svg text')).toHaveCount(0)

    // 切到其他登录方式：登录码输入框可见
    await page.locator('[data-auth="token"]').click()
    await expect(page.locator('#tokenForm')).toBeVisible()

    // 切回登录并点忘记密码
    await page.locator('[data-auth="signin"]').click()
    await page.locator('#forgotOpen').click()
    await expect(page.locator('#forgotForm')).toBeVisible()
    await expect(page.locator('#forgotEmail')).toBeVisible()
    await expect(page.locator('#forgotSend')).toBeVisible()
  })

  test('连续登录失败 3 次触发图形验证码', async ({ page }) => {
    const user = 'sec_' + randomUUID().slice(0, 8)
    const r = await page.request.post('/api/accounts/register', {
      data: { agree: true, username: user, name: '测试成员', password: 'StrongPass123!a' },
    })
    expect(r.ok()).toBeTruthy()
    await page.request.post('/api/accounts/logout', { data: {} })

    await page.goto('/app')
    await expect(page.locator('#accountUser')).toBeVisible()
    for (let i = 0; i < 3; i++) {
      await page.locator('#accountUser').fill(user)
      await page.locator('#accountPass').fill('WrongPassword999!')
      await page.locator('#accountSubmit').click()
      await expect(page.locator('#loginerr')).toContainText(/错误|验证码/, { timeout: 10000 })
    }
    await expect(page.locator('#captchaBox')).toBeVisible({ timeout: 10000 })
    await expect(page.locator('#captchaImg svg')).toBeVisible({ timeout: 10000 })
  })
})
