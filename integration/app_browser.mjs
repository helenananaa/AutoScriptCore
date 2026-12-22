import { createRequire } from 'node:module'
import { join } from 'node:path'

const { chromium, expect } = createRequire(join(process.env.ALAS_WEB, 'package.json'))('@playwright/test')
const browser = await chromium.launch({ channel: 'chrome' })
try {
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, colorScheme: 'light' })
  page.setDefaultTimeout(10000)
  const errors = []
  page.on('pageerror', e => errors.push(e.message))
  page.on('console', m => { if (m.type() === 'error') console.error(m.text()) })
  page.on('response', r => { if (r.status() >= 400) errors.push(r.url()) })
  const mode = process.argv[3]
  await page.goto('http://127.0.0.1:' + process.argv[2] + '/#local.garden/app')
  const frame = page.frameLocator('iframe.app-frame')
  await expect(frame.locator('#plots button')).toHaveCount(12)
  await expect(page.locator('aside.sidebar')).toBeVisible({ visible: mode === 'components' })
  expect(await frame.locator('body').evaluate(() => {
    try { return parent.document.title } catch { return window.origin }
  })).toBe('null')
  expect(await frame.locator('body').evaluate(() => AutoScript.context.session)).toBeUndefined()
  expect(await frame.locator('body').evaluate(async () => (await AutoScript.workspace()).resources[0].value)).toBe(12)
  if (mode === 'custom') {
    await page.locator('#menu').click()
    await expect(page.locator('#system-nav')).toBeVisible()
    await page.locator('#menu').click()
  }
  if (mode === 'components') {
    expect(await frame.locator('body').evaluate(() => {
      const card = AutoScript.ui.card('产量', AutoScript.ui.metric('今日', 42))
      document.body.append(card)
      return getComputedStyle(card).borderRadius
    })).toBe('16px')
  }
  await frame.locator('#plots button').first().click()
  await frame.locator('#run').click()
  await expect(frame.locator('#total')).toHaveText(/\d+ kg/, {timeout: 15000})
  await expect(frame.locator('.picked').first()).toBeVisible()
  await expect(frame.locator('#plots button').first()).not.toHaveClass(/picked/)
  await page.locator('#theme').click()
  await expect(frame.locator('html')).toHaveAttribute('data-theme', 'modern-dark')
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await frame.locator('body').evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy()
  await page.setViewportSize({ width: 1280, height: 900 })
  await page.locator('#games button').filter({hasText: '演示果园'}).click()
  await expect(page.locator('.app-frame')).toHaveCount(0)
  await page.locator('#games button').filter({hasText: '果园规划'}).click()
  await expect(frame.locator('#plots button')).toHaveCount(12)
  await expect(frame.locator('#total')).toHaveText('—')
  expect(errors).toEqual([])
  console.log(mode, 'passed')
} finally {
  await browser.close()
}
