import { createRequire } from 'node:module'
import { execFileSync } from 'node:child_process'
import { join } from 'node:path'
const require = createRequire(join(process.env.ALAS_WEB, 'package.json'))
const { chromium, expect } = require('@playwright/test')
const port = process.argv[2]
const base = 'http://127.0.0.1:' + port
const browser = await chromium.launch({ channel: 'chrome' })
const snapshot = () =>
  JSON.parse(
    execFileSync(
      process.env.LOCAL_PYTHON,
      ['-B', '-m', 'autoscript_host', '--tui', '--port', port, '--snapshot'],
      { encoding: 'utf-8' },
    ),
  )
try {
  const page = await browser.newPage({ viewport: { width: 1350, height: 835 }, colorScheme: 'light' })
  const errors = []
  page.on('pageerror', (err) => errors.push(err.message))
  page.on('console', (msg) => {
    if (msg.type() === 'error') errors.push(msg.text())
  })
  page.on('response', (resp) => {
    if (resp.status() >= 400) errors.push(resp.status() + ' ' + resp.url())
  })
  const shot = async (name) => {
    await expect
      .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
      .toBeTruthy()
    if (process.env.PREVIEW) await page.screenshot({ path: join(process.env.PREVIEW, name + '.png') })
  }
  await page.goto(base)
  const rows = page.locator('article')
  await expect(rows).toHaveCount(3)
  await shot('AutoScript')
  await page.getByRole('button', { name: '切换明暗主题' }).click()
  await expect(page.locator('html')).toHaveAttribute('data-dark', '')
  await shot('AutoScript-dark')
  await rows.nth(2).getByRole('button').click()
  await page.getByRole('button', { name: '确认' }).click()
  await expect(rows.nth(2)).toContainText('已暂停')
  const view = snapshot()
  expect(view.profiles[2].phase).toBe('paused')
  expect(view.used).toBeLessThanOrEqual(1)
  expect(view.session).toBeUndefined()
  await rows.nth(2).getByRole('link').click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'modern-dark')
  await page.getByRole('button', { name: '切换明暗主题' }).click()
  await expect(page.getByRole('button', { name: '加入队列' })).toBeEnabled()
  await page.getByRole('button', { name: '加入队列' }).click()
  await page.getByRole('button', { name: '确认加入队列' }).click()
  await expect(page.getByRole('button', { name: '暂停托管' })).toBeEnabled()
  expect(snapshot().profiles[2].phase).not.toBe('paused')
  await shot('ALAS')
  await page.getByRole('link', { name: '返回本机总览' }).click()
  await rows.nth(0).getByRole('link').click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'modern-light')
  await expect(page.locator('.plot')).toHaveCount(24)
  await shot('APAS')
  await page.getByRole('link', { name: '观测设置' }).click()
  const toggle = page.getByRole('switch', { name: '显示无种子地块' })
  await expect(toggle).toBeChecked()
  await toggle.click()
  await page.getByRole('button', { name: /保存 \(1\)/ }).click()
  await page.getByRole('button', { name: '确认保存' }).click()
  await expect(page.getByRole('status')).toHaveText('观测设置已保存')
  await page.getByRole('link', { name: '家园总览' }).click()
  await expect(page.locator('.plot')).toHaveCount(18)
  await page.getByRole('link', { name: '返回本机总览' }).click()
  await expect(rows).toHaveCount(3)
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 840 })
    await shot('AutoScript-' + width)
    await page.getByRole('button', { name: '碧蓝航线' }).click()
    await expect(rows).toHaveCount(1)
    await rows.first().getByRole('link').click()
    await expect(page.getByRole('link', { name: '返回本机总览' })).toBeVisible()
    await shot('ALAS-' + width)
    await page.getByRole('link', { name: '返回本机总览' }).click()
    await rows.first().getByRole('link').click()
    await expect(page.locator('.plot')).toHaveCount(18)
    await shot('APAS-' + width)
    await page.getByRole('link', { name: '返回本机总览' }).click()
  }
  expect(errors).toEqual([])
  console.log(
    'Chrome: overview, queue actions, terminal snapshots, both native pages, APAS preference and mobile layouts OK',
  )
} finally {
  await browser.close()
}
