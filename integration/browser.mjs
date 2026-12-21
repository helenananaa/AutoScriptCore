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

  const btn = (name) => page.getByRole('button', { name, exact: true })
  const tab = (name) => page.getByRole('tab', { name, exact: true })
  const link = (name) => page.getByRole('link', { name, exact: true })
  const game = (name) => page.locator('#games').getByRole('button', { name })
  const rows = page.locator('article')
  const field = page.getByRole('switch', { name: '显示无种子地块' })
  const batch = page.getByRole('spinbutton', { name: '每批上限' })
  const task = async (name) => {
    const search = page.locator('#search')
    await search.fill(name)
    await page.locator('#categories').getByRole('button', { name, exact: true }).click()
    if (page.viewportSize().width > 900) await search.clear()
  }
  page.setDefaultTimeout(4500)
  // Reproduce the likely 150% scale of the AP reference, including its desktop frame.
  // Its approximately 1280 x 910 CSS content area must not be mistaken for a 1924px viewport.
  for (const scale of [1, 1.25, 1.5]) {
    const desktop = await browser.newPage({
      viewport: { width: 1280, height: 910 },
      deviceScaleFactor: scale,
      colorScheme: 'light',
    })
    desktop.on('pageerror', (err) => errors.push(err.message))
    await desktop.goto(base)
    await expect(desktop.locator('.scheduler')).toBeVisible()
    await desktop.evaluate(() => document.fonts.ready)
    for (const width of [1280, 1706, 1924]) {
      await desktop.setViewportSize({ width, height: 910 })
      const sizes = await desktop.evaluate(() => {
        const pixels = (selector) => document.querySelector(selector).getBoundingClientRect().width
        const font = (selector) => getComputedStyle(document.querySelector(selector)).fontSize
        return [
          devicePixelRatio,
          pixels('aside'),
          pixels('.scheduler'),
          font('nav a'),
          font('.task strong'),
          font('.log'),
        ]
      })
      expect(sizes).toEqual([scale, 240, 280, '14px', '13px', '12px'])
      expect(await desktop.evaluate(() => document.fonts.check('12px "JetBrains Mono"'))).toBe(true)
      if (process.env.PREVIEW && scale === 1.5 && width !== 1924) {
        await desktop.screenshot({ path: join(process.env.PREVIEW, 'Windows-' + width + '.png') })
      }
    }
    await desktop.close()
  }
  await page.setViewportSize({ width: 1924, height: 1367 })
  await page.goto(base)
  await expect(page.locator('.scheduler')).toBeVisible()
  await expect(page.locator('.metric')).toHaveCount(6)
  await shot('Overview')
  if (process.env.PREVIEW) {
    await page.screenshot({
      path: join(process.env.PREVIEW, 'Detail.png'),
      clip: { x: 360, y: 86, width: 1170, height: 655 },
    })
  }
  const sidebar = page.locator('.sidebar-resize-handle')
  const rail = page.locator('.modern-rail-resize-handle')
  await expect(sidebar).toBeVisible()
  const startWidth = (await page.locator('aside').boundingBox()).width
  const bounds = await sidebar.boundingBox()
  await page.mouse.move(bounds.x + 4, bounds.y + 15)
  await page.mouse.down()
  await page.mouse.move(bounds.x + 44, bounds.y + 15, { steps: 5 })
  await page.mouse.up()
  await expect
    .poll(async () => (await page.locator('aside').boundingBox()).width)
    .toBeGreaterThan(startWidth + 30)
  await btn('切换调度器左右位置').click()
  await expect(rail).toHaveAttribute('data-side', 'right')
  await page.reload()
  await expect(rail).toHaveAttribute('data-side', 'right')
  expect((await page.locator('aside').boundingBox()).width).toBeGreaterThan(startWidth + 30)
  await sidebar.press('Enter')
  await expect
    .poll(async () => (await page.locator('aside').boundingBox()).width)
    .toBeCloseTo(startWidth, 0)
  const railWidth = (await page.locator('.scheduler').boundingBox()).width
  await rail.press('ArrowLeft')
  await expect
    .poll(async () => (await page.locator('.scheduler').boundingBox()).width)
    .toBeGreaterThan(railWidth + 5)
  await rail.press('Enter')
  await btn('切换调度器左右位置').click()
  await expect(rail).toHaveAttribute('data-side', 'left')
  await btn('折叠或展开侧栏').click()
  await expect(page.locator('aside')).toBeHidden()
  await btn('折叠或展开侧栏').click()
  await expect(sidebar).toBeVisible()
  await tab('日志').press('ArrowRight')
  await expect(tab('运行记录')).toHaveAttribute('aria-selected', 'true')
  await tab('运行记录').press('Home')
  await expect(tab('日志')).toHaveAttribute('aria-selected', 'true')
  await page.locator('.task').filter({ hasText: '自动种地' }).click()
  await expect(batch).toHaveValue('1')
  await link('运行总览').click()
  await btn('星原 · 二号').click()
  await expect(page.locator('.metric').first().locator('strong')).toHaveText('12')
  await game('碧蓝航线').click()
  await expect(page.locator('.task').first()).toBeVisible()
  await shot('ALAS')
  await game('蓝色星原').click()
  await expect(btn('星原 · 二号')).toHaveAttribute('aria-pressed', 'true')
  await page.locator('#device').selectOption('MuMu 01')
  await expect(page.locator('#games button')).toHaveCount(1)
  await expect(page.locator('#profiles-list button')).toHaveCount(1)
  await page.locator('#device').selectOption('')
  await expect(page.locator('#games button')).toHaveCount(2)
  await tab('农田分布').click()
  await expect(page.locator('.tile')).toHaveCount(24)
  await shot('Farm')
  await tab('日志').click()
  await btn('搜索').click()
  await page.getByRole('searchbox', { name: '搜索当前内容' }).fill('不会匹配')
  await expect(page.getByText('没有匹配的内容')).toBeVisible()
  await btn('搜索').click()
  await btn('暂停刷新').click()
  await btn('恢复刷新').click()
  await btn('切换时间顺序').click()
  const [download] = await Promise.all([page.waitForEvent('download'), btn('导出').click()])
  expect(download.suggestedFilename()).toBe('AutoScript-logs.txt')
  await tab('运行记录').click()
  await page.setViewportSize({ width: 1350, height: 835 })
  await btn('切换明暗主题').click()
  await expect(page.locator('html')).toHaveAttribute('data-dark', '')
  await shot('Dark')
  await link('节点与设备').click()
  await expect(rows).toHaveCount(3)
  await expect(page.locator('.policy')).toContainText('提前预热')
  await shot('Devices')
  await link('账号队列').click()
  await expect(page.locator('.policy')).toHaveCount(0)
  const ship = rows.filter({ hasText: '碧蓝航线' })
  await ship.getByRole('button', { name: '暂停托管' }).click()
  await btn('确认').click()
  await expect(ship).toContainText('已暂停')
  const view = snapshot()
  expect(view.profiles[2].phase).toBe('paused')
  expect(view.used).toBeLessThanOrEqual(1)
  expect(view.session).toBeUndefined()
  await ship.getByRole('button', { name: '进入实例' }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'modern-dark')
  await expect(btn('加入队列')).toBeVisible()
  await task('演习')
  await expect(page.getByRole('switch').first()).toBeEnabled()
  await link('游戏专属页面').click()
  await page.getByRole('button', { name: '切换明暗主题' }).click()
  await page.getByRole('button', { name: '加入队列' }).click()
  await page.getByRole('button', { name: '确认加入队列' }).click()
  await expect(page.getByRole('button', { name: '暂停托管' })).toBeEnabled()
  expect(snapshot().profiles[2].phase).not.toBe('paused')
  await link('返回本机总览').click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'modern-light')
  await expect(page.locator('.scheduler')).toBeVisible()
  await shot('Desktop')
  await task('自动种地')
  await expect(batch).toHaveValue('1')
  await batch.fill('3')
  page.once('dialog', (dialog) => dialog.dismiss())
  await btn('星原 · 二号').click()
  await expect(batch).toHaveValue('3')
  await expect(btn('星原 · 一号')).toHaveAttribute('aria-pressed', 'true')
  await page.locator('.editor').evaluate((node) => (node.scrollTop = 0))
  await shot('Settings')
  await task('家园观测')
  await field.click()
  await btn('保存修改 (2)').click()
  await btn('确认').click()
  await expect(page.getByRole('status')).toHaveText('家园任务已保存')
  await task('自动种地')
  await expect(batch).toHaveValue('3')
  await link('运行总览').click()
  await tab('农田分布').click()
  await expect(page.locator('.tile')).toHaveCount(18)
  await link('游戏专属页面').click()
  await expect(page.locator('.plot')).toHaveCount(18)
  await link('返回本机总览').click()
  await link('统计').click()
  await expect(page.locator('.tile')).toHaveCount(18)
  await link('运行总览').click()
  await expect(page.locator('.scheduler')).toBeVisible()
  for (const width of [1024, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 840 })
    await shot('Layout-' + width)
    await game('碧蓝航线').click()
    await expect(page.locator('.task').first()).toBeVisible()
    await game('蓝色星原').click()
    if (width <= 900) await btn('折叠或展开侧栏').click()
    await task('家园观测')
    await expect(field).toBeVisible()
    await shot('Settings-' + width)
    if (width <= 900) await btn('折叠或展开侧栏').click()
    await link('运行总览').click()
    await expect(page.locator('.scheduler')).toBeVisible()
  }
  await page.setViewportSize({ width: 1350, height: 835 })
  await link('插件管理').click()
  await expect(page.locator('.plugin')).toHaveCount(2)
  await shot('Shared-Plugins')
  await page.locator('.plugin').first().getByRole('button', { name: '禁用' }).click()
  await page.getByRole('button', { name: '确认', exact: true }).click()
  await expect(page.getByText('待禁用')).toBeVisible()
  await page.locator('.plugin').first().getByRole('button', { name: '启用' }).click()
  await page.getByRole('button', { name: '确认', exact: true }).click()
  await expect(page.getByText('待禁用')).toHaveCount(0)
  await page.setViewportSize({ width: 1280, height: 800 })
  await page.goto('http://127.0.0.1:' + process.argv[3])

  await expect(page.getByText('一号果园')).toBeVisible()
  await expect(page.getByRole('link', { name: '游戏专属页面' })).toHaveCount(0)
  await task('果园巡检')
  await page.getByRole('textbox', { name: '地块名称' }).fill('西侧果园')
  await page.getByRole('spinbutton', { name: '低库存阈值' }).fill('12')
  await page.getByRole('button', { name: '保存修改 (2)' }).click()
  await page.getByRole('button', { name: '确认', exact: true }).click()
  await expect(page.getByRole('status')).toHaveText('已保存配置')
  await link('运行总览').click()
  await expect(page.getByText('西侧果园', { exact: true })).toBeVisible()
  await expect(page.getByText('偏低')).toBeVisible()
  await shot('Shared-Orchard')
  if (process.argv[4]) {
    const modern = 'http://127.0.0.1:' + process.argv[4]
    await page.setViewportSize({ width: 1280, height: 910 })
    await page.goto(modern)
    await expect(link('家园农田')).toBeVisible()
    await expect(page.locator('.metric')).toHaveCount(6)
    await expect(link('游戏专属页面')).toHaveCount(0)
    await shot('V2-Desktop')
    const scaled = await browser.newPage({
      viewport: { width: 1280, height: 910 },
      deviceScaleFactor: 1.5,
      colorScheme: 'light',
    })
    await scaled.goto(modern)
    await expect(scaled.locator('.metric')).toHaveCount(6)
    await scaled.evaluate(() => document.fonts.ready)
    if (process.env.PREVIEW) await scaled.screenshot({ path: join(process.env.PREVIEW, 'V2-Windows.png') })
    await scaled.close()
    await page.getByRole('button', { name: /全部资源/ }).click()
    await expect(page.locator('.metric').nth(6)).toBeVisible()
    await link('家园农田').click()
    await expect(page.locator('.cell')).toHaveCount(24)
    await shot('V2-Home')
    await btn('星原 · 一号').press('ArrowRight')
    await expect(page.locator('.cell')).toHaveCount(12)
    await page.reload()
    await expect(page.locator('.cell')).toHaveCount(12)
    await btn('星原 · 一号').click()
    await link('库存与生产').click()
    await expect(page.getByRole('table', { name: '背包种子' })).toBeVisible()
    await shot('V2-Inventory')
    await link('联合规划').click()
    await btn('试算当前配置').click()
    await expect(page.getByRole('dialog')).toContainText('仅试算', { timeout: 60000 })
    await shot('V2-Plan')
    await btn('关闭试算').click()
    await task('自动种地')
    await batch.fill('3')
    await btn('试算草稿').click()
    await expect(page.getByRole('dialog')).toContainText('1 项草稿', { timeout: 60000 })
    await btn('关闭试算').click()
    await expect(batch).toHaveValue('3')
    await btn('重新载入').click()
    await btn('确认').click()
    await expect(batch).toHaveValue('1')
    const stale = await browser.newPage({ viewport: { width: 1280, height: 910 } })
    await stale.goto(page.url())
    await stale.locator('#search').fill('自动种地')
    await stale.locator('#categories').getByRole('button', { name: '自动种地', exact: true }).click()
    const oldField = stale.getByRole('spinbutton', { name: '每批上限' })
    await oldField.fill('4')
    await batch.fill('2')
    await btn('保存修改 (1)').click()
    await btn('确认').click()
    await expect(page.getByRole('status')).toHaveText('家园任务已保存')
    await stale.getByRole('button', { name: '保存修改 (1)' }).click()
    await stale.getByRole('button', { name: '确认', exact: true }).click()
    await expect(stale.locator('.conflict')).toContainText('草稿已保留')
    await expect(oldField).toHaveValue('4')
    await stale.getByRole('button', { name: '对比修改' }).click()
    await expect(stale.locator('#review')).toContainText('当前值　2')
    await stale.getByRole('button', { name: '确认', exact: true }).click()
    await expect(oldField).toHaveValue('2')
    await stale.close()
    await game('碧蓝航线').click()
    await expect(link('家园农田')).toHaveCount(0)
    await link('运行额度').click()
    await expect(page.locator('.facts')).toBeVisible()
    await shot('V2-Budgets')
    await link('实例状态').click()
    await expect(page.getByRole('button', { name: /试算/ })).toHaveCount(0)
    await game('蓝色星原').click()
    await link('家园农田').click()
    await expect(page.locator('.cell')).toHaveCount(24)
    await btn('切换明暗主题').click()
    await shot('V2-Dark')
    for (const width of [768, 390, 320]) {
      await page.setViewportSize({ width, height: 844 })
      await shot('V2-Home-' + width)
      await btn('折叠或展开侧栏').click()
      await link('库存与生产').click()
      await expect(page.locator('table').first()).toBeVisible()
      await shot('V2-Inventory-' + width)
      await btn('折叠或展开侧栏').click()
      await link('家园农田').click()
      await expect(page.locator('.cell')).toHaveCount(24)
    }
    console.log('SDK v2 dual demo, page routing, draft preview, dark mode and mobile OK')
  }
  expect(errors).toEqual([])
  console.log(
    'Chrome: overview, queue actions, terminal snapshots, both native pages, APAS settings, mobile, plugin management and standalone extension OK',
  )
} finally {
  await browser.close()
}
