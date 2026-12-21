import { createRequire } from 'node:module'
import { join } from 'node:path'
const { chromium, expect } = createRequire(join(process.env.ALAS_WEB, 'package.json'))('@playwright/test')
const browser = await chromium.launch({ channel: 'chrome' })
const page = await browser.newPage({ viewport: { width: 1280, height: 910 }, colorScheme: 'light' })
const errors = []
page.on('pageerror', (e) => errors.push(e.message))
page.on('response', (r) => {
  if (r.status() >= 400) errors.push(r.url() + r.status())
})
const button = (name) => page.getByRole('button', { name, exact: true })
const link = (name) => page.getByRole('link', { name, exact: true })
const shot = async (name) => {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy()
  if (process.env.PREVIEW)
    await page.screenshot({ path: join(process.env.PREVIEW, 'Cluster-' + name + '.png') })
}
page.setDefaultTimeout(7000)
try {
  await page.goto('http://127.0.0.1:' + process.argv[2])
  await expect(button('选择节点')).toBeVisible()
  await expect(page.locator('.metric').first()).toBeVisible()
  await button('蓝色星原').click()
  await link('家园农田').click()
  await expect(page.locator('.cell')).toHaveCount(24)
  await button('碧蓝航线').click()
  await link('运行额度').click()
  await expect(page.locator('.facts').first()).toBeVisible()
  await button('演示果园').click()
  await link('运行总览').click()
  await page.locator('#search').fill('果园巡检')
  await page.locator('#categories').getByRole('button', { name: '果园巡检' }).click()
  const amount = page.getByRole('spinbutton', { name: '预计采摘数' })
  await amount.fill('7')
  await button('试算草稿').click()
  await expect(page.getByRole('dialog')).toContainText('剩余')
  await button('关闭试算').click()
  await button('保存修改 (1)').click()
  await button('确认').click()
  await expect(amount).toHaveValue('7')
  await expect(button('保存修改 (0)')).toBeDisabled()
  await link('节点与设备').click()
  await expect(page.locator('.node-card')).toHaveCount(2)
  await shot('nodes')
  await button('事件记录').first().click()
  await expect(page.getByRole('dialog')).toContainText('队列状态')
  await button('关闭').click()
  await button('迁移到 wsl').click()
  await button('确认').click()
  await expect(button('迁移到 windows')).toBeVisible({ timeout: 15000 })
  await button('选择节点').click()
  await page.getByRole('option', { name: 'wsl', exact: true }).click()
  await expect(button('加入队列')).toBeEnabled()
  await button('加入队列').click()
  await button('确认').click()
  await expect(button('暂停托管')).toBeEnabled()
  await shot('orchard')
  await link('节点与设备').click()
  await expect(page.locator('.node-card')).toHaveCount(2)
  await page.setViewportSize({ width: 390, height: 844 })
  await shot('mobile')
  expect(errors).toEqual([])
  console.log('OK cluster selector, game adapters, preview, remote save, migration, resume, narrow screen')
} catch (e) {
  console.error(
    errors,
    await page
      .locator('body')
      .innerText()
      .then((s) => s.slice(0, 420)),
  )
  throw e
} finally {
  await browser.close()
}
