// A real Vite build. Mount React, then lazy-load Vue, a map tile and a JSON document.
import { createRequire } from 'node:module'
import { join } from 'node:path'
import { mkdirSync, writeFileSync } from 'node:fs'
import { pathToFileURL } from 'node:url'

const client = createRequire(join(process.env.ALAS_WEB, 'package.json'))
const { chromium, expect } = client('@playwright/test')
if (process.argv[2] === 'build') {
  const root = process.argv[3]
  const vue = createRequire(join(process.env.ASC_VUE_ROOT, 'package.json'))
  const { build } = await import(pathToFileURL(client.resolve('vite')))
  const write = (name, text) => writeFileSync(join(root, name), text)
  write('index.html', '<!doctype html><html><head><title>SDK v3.1</title></head><body><main></main><section></section><script type="module" src="./main.js"></script></body></html>')
  write('main.js', `
    import React from 'react'
    import { createRoot } from 'react-dom/client'
    import './style.css'
    AutoScript.ready.then(ctx => createRoot(document.querySelector('main')).render(
      React.createElement('button', {onClick: () => import('./map.js')}, ctx.name)
    ))
  `)
  write('style.css', 'button{color:rgb(10, 20, 30)}')
  write('map.js', `
    import {createApp, h} from 'vue'
    import './map.css'
    fetch('./tiles/legend.json').then(r => r.json()).then(data => {
      createApp({render: () => h('p', data.name)}).mount('section')
    })
  `)
  write('map.css', 'p{background-image:url(./tile.svg)}')
  write('tile.svg', '<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"><circle cx="4" cy="4" r="3"/></svg>')
  mkdirSync(join(root, 'public/tiles'), {recursive: true})
  write('public/tiles/legend.json', JSON.stringify({name: '果园地图'}))
  await build({
    root, base: './', configFile: false, logLevel: 'warn',
    resolve: {alias: [
      {find: /^react$/, replacement: client.resolve('react')},
      {find: 'react-dom/client', replacement: client.resolve('react-dom/client')},
      {find: 'vue', replacement: vue.resolve('vue/dist/vue.runtime.esm-browser.prod.js')},
    ]},
    build: { assetsInlineLimit: 0 },
  })
} else {
  const browser = await chromium.launch({channel: 'chrome'})
  try {
    const page = await browser.newPage()
    const fromCache = new Set()
    const requests = new Map()
    const errors = [], assets = []
    page.on('pageerror', e => errors.push(e.message))
    page.on('console', m => { if (m.type() === 'error') console.error(m.text()) })
    page.on('response', r => {
      if (r.status() >= 400) errors.push(r.url())
      if (r.url().includes('/_assets/')) assets.push(r)
    })
    await page.goto('http://127.0.0.1:' + process.argv[2] + '/#local.garden/app')
    const frame = page.frameLocator('.app-frame')
    const button = frame.getByRole('button', {name: '示范园'})
    await expect(button).toHaveCSS('color', 'rgb(10, 20, 30)')
    const child = page.frames().find(f => f.url().includes('/_assets/'))
    const cdp = await page.context().newCDPSession(child)
    await cdp.send('Network.enable')
    cdp.on('Network.requestWillBeSent', e => requests.set(e.requestId, e.request.url))
    cdp.on('Network.requestServedFromCache', e => fromCache.add(requests.get(e.requestId)))
    cdp.on('Network.responseReceived', e => {
      if (e.response.fromDiskCache) fromCache.add(e.response.url)
      if (e.response.headers['x-autoscript-cache'] === 'HIT') fromCache.add(e.response.url)
    })
    expect(assets.some(r => /\.svg$|legend\.json$|\/map-/.test(r.url()))).toBeFalsy()
    const tile = page.waitForResponse(r => r.url().endsWith('.svg') && r.url().includes('/_assets/'), {timeout: 8000})
    await button.click()
    await expect(frame.locator('section p')).toHaveText('果园地图')
    expect((await tile).headers()['cache-control']).toContain('immutable')
    expect(await frame.locator('body').evaluate(async () =>
      (await (await fetch('./tiles/legend.json')).json()).name)).toBe('果园地图')
    await expect.poll(() => [...fromCache].some(url => url?.endsWith('/tiles/legend.json'))).toBeTruthy()
    expect(await frame.locator('body').evaluate(() => window.origin)).toBe('null')
    const jobs = await frame.locator('body').evaluate(async () => {
      const [one, two] = await Promise.all([
        AutoScript.start('harvest.plan'), AutoScript.start('harvest.plan')
      ])
      const cancelled = await AutoScript.cancel(two.job)
      await AutoScript.cancel(one.job)
      return [one.state, two.queued, two.position, cancelled.state]
    })
    expect(jobs).toEqual(['running', true, 1, 'cancelled'])
    expect(assets.filter(r => r.url().endsWith('.js')).length).toBeGreaterThan(1)
    expect(errors).toEqual([])
    console.log('Vite React + Vue, lazy JS, CSS, SVG, JSON, cache hit and isolated frame passed')
  } finally {
    await browser.close()
  }
}
