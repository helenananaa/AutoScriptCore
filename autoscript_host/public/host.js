import { layout, flipRail, instances, taskTree, toggleSidebar, unmount } from './ap.js'
import {
  $,
  api,
  button,
  box,
  confirmAction,
  drafts,
  editor,
  el,
  info,
  plugins,
  setSession,
} from './console.js'
import { createDashboard, phases, modes, progress } from './dashboard.js'

import { icon } from './ui.js'
import { devicePicker } from './device-picker.js'
import { pageRenderer, showPreview } from './workspace.js'
import { clusterScope, fleet } from './cluster.js'
import { mountApplication } from './application.js'
let application
let workspace, pageId, renderPage, navKey
const body = $('#body')
const nav = {
  overview: ['运行总览', 'LayoutDashboard'],
  stats: ['统计', 'ChartNoAxesCombined'],
  devices: ['节点与设备', 'MonitorSmartphone'],
  queue: ['账号队列', 'UsersRound'],
  plugins: ['插件管理', 'Puzzle'],
}
const titles = {
  ...Object.fromEntries(Object.entries(nav).map(([k, [v]]) => [k, v])),
  settings: '任务配置',
  app: '游戏应用',
  logs: '运行日志',
  history: '运行记录',
}
let data, row, session, view, route, selectedTask, dashboard, schema, showPanel
let generation = 0,
  timer,
  saving = false,
  pending = false,
  broken = false
let scope = '',
  scopeKey = '',
  listKey = ''
const remembered = new Map()

function glyphButton(id, name, fn) {
  const b = $(id)
  b.replaceChildren(icon(name))
  b.onclick = fn
}
function theme(dark) {
  const html = document.documentElement
  html.toggleAttribute('data-dark', dark)
  html.dataset.theme = dark ? 'modern-dark' : 'modern-light'
  try {
    localStorage.setItem('autoscript.theme', html.dataset.theme)
  } catch {}
  glyphButton('#theme', dark ? 'Sun' : 'Moon', () => theme(!dark))
}
let choice
try {
  choice = localStorage.getItem('autoscript.theme')
} catch {}
theme(choice ? choice === 'modern-dark' : matchMedia('(prefers-color-scheme:dark)').matches)
const narrow = matchMedia('(max-width: 900px)')
function hideMenu() {
  document.body.classList.remove('menu-open')
}
layout($('#sidebar-handle'))
glyphButton('#menu', 'PanelLeft', () => {
  if (narrow.matches) document.body.classList.toggle('menu-open')
  else if (document.body.classList.contains('app-full')) document.body.classList.toggle('app-menu')
  else toggleSidebar()
})
glyphButton('#position', 'PanelsTopLeft', flipRail)
$('#veil').onclick = hideMenu
narrow.onchange = hideMenu
glyphButton('#fullscreen', 'Maximize', async () => {
  if (document.fullscreenElement) await document.exitFullscreen()
  else await document.documentElement.requestFullscreen()
})
document.onfullscreenchange = () =>
  $('#fullscreen').replaceChildren(icon(document.fullscreenElement ? 'Minimize' : 'Maximize'))
glyphButton('#refresh', 'RefreshCw', () => navigate(route, true))
glyphButton('#profiles', 'Settings2', () => go('queue'))
$('#node').onclick = () => go('devices')
$('#capacity').onclick = () => go('queue')
const renderDevice = devicePicker(selectDevice)
const renderNode = clusterScope((name) => {
  const candidates = data.profiles.filter((p) => p.node_id === name)
  const target = candidates.find((p) => p.game === row?.game) || candidates[0]
  if (target && target.id !== row?.id) go('overview', target.id)
})
$('#native').append(icon('ExternalLink'))
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') hideMenu()
})

function url(page, id = row?.id) {
  if (id !== row?.id && page === 'overview' && data.profiles.find((p) => p.id === id)?.app) page = 'app'
  if (!id && data?.cluster && page === 'devices') return '#nodes/devices'
  return page === 'plugins' ? '#plugins' : '#' + id + '/' + page
}
function go(page, id) {
  navigate(url(page, id))
}
function canLeave() {
  return !saving && (!drafts.size || window.confirm('还有未保存的配置，确定放弃修改？'))
}
function navigate(next, force = false) {
  hideMenu()
  if (!force && route === next) return
  if (!canLeave()) return
  if (next !== location.hash) history.pushState(null, '', next)
  load()
}
window.onbeforeunload = (e) => {
  if (saving || drafts.size) {
    e.preventDefault()
    e.returnValue = ''
  }
}
window.onhashchange = () => {
  if (!canLeave()) history.replaceState(null, '', route)
  else load()
}
function selectProfile(id) {
  if (id !== row?.id && data.profiles.find((p) => p.id === id)?.app) return go('app', id)
  if (view === 'page' && data.profiles.some((p) => p.id === id && p.game === row.game))
    return go('page/' + pageId, id)
  go(['settings', 'overview', 'stats', 'logs', 'history'].includes(view) ? view : 'overview', id)
}
function localProfiles() {
  return data.profiles.filter((p) => !data.cluster || p.node_id === row?.node_id)
}
function visibleProfiles() {
  return localProfiles().filter((p) => !scope || data.devices[p.id] === scope)
}
function selectDevice(next) {
  if (next === scope) return
  const candidates = localProfiles().filter((p) => !next || data.devices[p.id] === next)
  const target = candidates.find((p) => p.id === row?.id) || candidates[0]
  if (target?.id !== row?.id && !canLeave()) return
  scope = next
  rememberScope()
  if (target?.id !== row?.id) {
    history.pushState(null, '', url('overview', target.id))
    load()
  } else {
    renderScope()
    if (view === 'queue' || view === 'devices') renderFleet()
  }
}

function rememberScope() {
  try {
    sessionStorage.setItem('autoscript.device.' + data.node, scope)
  } catch {}
}
for (const target of ['#games', '#profiles-list']) {
  $(target).onkeydown = (e) => {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) return
    if (!data) return
    const options = [...$(target).querySelectorAll('button')]
    const i = options.indexOf(e.target)
    if (i < 0) return
    e.preventDefault()
    const next =
      e.key === 'Home'
        ? 0
        : e.key === 'End'
          ? options.length - 1
          : (i + (e.key === 'ArrowLeft' ? -1 : 1) + options.length) % options.length
    options[next].focus()
    options[next].click()
  }
}
function renderScope() {
  $('#mode').textContent = data.demo ? '模拟演示' : data.observe ? '本机观测' : '本机托管'
  if (data.cluster) $('#mode').textContent = row?.simulation ? '节点演示' : '多节点托管'
  renderNode(data, row)
  const available = visibleProfiles()
  const games = [...new Set(available.map((p) => p.game))]
  const group = available.filter((p) => p.game === row?.game)
  const key = JSON.stringify([scope, row?.id, available.map((p) => p.id)])
  if (scopeKey !== key) {
    const focusGame = $('#games').contains(document.activeElement)
    scopeKey = key
    $('#node').replaceChildren(icon('Server'), el('span', '本机 · ' + data.node), icon('ChevronRight'))
    renderDevice(Object.fromEntries(localProfiles().map((p) => [p.id, data.devices[p.id]])), scope)
    $('#games').replaceChildren(
      ...games.map((game) => {
        const b = button(data.games[game], () => {
          const matches = visibleProfiles().filter((p) => p.game === game)
          selectProfile(
            (matches.find((p) => p.id === remembered.get((row?.node_id || '') + ':' + game)) || matches[0])
              .id,
          )
        })
        b.setAttribute('aria-pressed', String(game === row?.game))
        if (data.native[game]) {
          const image = el('img')
          image.alt = ''
          image.src = '/' + game + '/mark.svg'
          b.prepend(image)
        } else b.prepend(icon('Gamepad2'))
        return b
      }),
    )
    if (focusGame) $('#games [aria-pressed=true]')?.focus()
    $('#games [aria-pressed=true]')?.scrollIntoView({ inline: 'nearest', block: 'nearest' })
  }
  instances($('#profiles-list'), {
    active: row?.id,
    instances: group.map((p) => ({ ...p, hint: data.devices[p.id] + ' · ' + phases[p.phase] })),
    onSelect: selectProfile,
  })
  $('#capacity').replaceChildren(
    icon('Layers'),
    el('span', data.observe ? '仅观测' : '槽位 ' + data.used + ' / ' + data.slots),
  )
  $('#native').hidden = !row || !data.native[row.game]
  if (!$('#native').hidden) $('#native').href = '/' + row.game + '/#/i/' + row.index + '/overview'
}
function renderNav() {
  const pages = (workspace?.pages || []).map((p) => ['page/' + p.id, [p.title, p.icon]])
  if (row?.app) pages.unshift(['app', [data.games[row.game] + ' 工作台', 'Gamepad2']])
  const current = view === 'page' ? 'page/' + pageId : view
  const key = JSON.stringify([row?.id, current, pages])
  if (key === navKey) return
  navKey = key
  const title = view === 'app' ? data.games[row.game] : titles[view] || workspace?.pages.find((p) => p.id === pageId)?.title || '实例详情'
  $('#title').textContent = title
  $('#title').title = title
  document.title = title + ' · AutoScript'
  function link([page, [label, name]]) {
    const a = el('a')
    a.href = url(page)
    a.title = label
    a.onclick = (e) => {
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
      e.preventDefault()
      go(page)
    }
    a.append(icon(name), el('span', label))
    if (page === current || (page === 'overview' && ['logs', 'history'].includes(view)))
      a.setAttribute('aria-current', 'page')
    return a
  }
  const items = Object.entries(nav)
  $('#nav').replaceChildren(...(row ? [...items.slice(0, 2), ...pages].map(link) : []))
  $('#system-nav').replaceChildren(
    ...items
      .slice(2)
      .filter(([id]) => row || id === 'plugins' || (data.cluster && id === 'devices'))
      .map(link),
  )
}
function pageView(active) {
  const content = el('div')
  const header = el('div', null, 'page-heading')
  const name = el('h2')
  const trial = button(
    '试算当前配置',
    async () => {
      if (saving) return
      trial.disabled = true
      trial.textContent = '正在试算…'
      try {
        const result = await api('preview', { id: row.id, revision: schema.revision, changes: [] })
        if (generation === active) showPreview(result, row.name, 0)
      } catch (e) {
        if (generation === active) info(e.message, true)
      } finally {
        trial.disabled = false
        trial.replaceChildren(icon('Calculator'), el('span', '试算当前配置'))
      }
    },
    'secondary',
  )
  trial.prepend(icon('Calculator'))
  const configure = button('任务配置', () => go('settings'), 'primary')
  configure.prepend(icon('Settings2'))
  header.append(name, trial, configure)
  body.append(header, content)
  const render = pageRenderer(content)
  return (page) => {
    name.textContent = row.name
    name.title = row.name
    trial.hidden = !workspace?.preview || !schema?.revision
    configure.hidden = !schema?.panels.length
    render(page)
  }
}
function openTask(name) {
  hideMenu()
  if (saving || !schema?.panels.some((p) => p.name === name)) return
  if (view === 'settings' && showPanel) {
    selectedTask = name
    showPanel(schema.panels.find((p) => p.name === name))
    $('.editor').scrollTop = 0
    renderTree()
  } else {
    selectedTask = name
    go('settings')
  }
}
function renderTree() {
  const panels = schema?.panels || []
  $('#tree').hidden = !panels.length
  taskTree($('#tree'), row?.id, {
    panels,
    active: view === 'settings' ? selectedTask : undefined,
    onNavigate: openTask,
  })
}
function queueButton(p, large = false, packet) {
  const resume = p.phase === 'paused' || (p.queue_control && p.phase === 'failed')
  const label = resume ? '加入队列' : '暂停托管'
  if (!data.demo && !p.queue_control) {
    const b = button(
      data.observe ? '查看设备' : '查看账号队列',
      () => go(data.observe ? 'devices' : 'queue'),
      'primary',
    )
    b.prepend(icon(data.observe ? 'Smartphone' : 'ListOrdered'))
    return b
  }
  const operation = resume ? 'resume' : 'pause'
  const b = button(label, () => command(p, operation, label), large ? 'primary' : 'secondary')
  b.prepend(icon(resume ? 'Play' : 'Pause'))
  const permission = !p.simulation && p.queue_control && packet?.actions.find((a) => a.id === operation)
  const disabled =
    (p.node_id && (p.pending.length || (resume && (!p.online || !p.can_resume)))) ||
    ['blocked', 'draining'].includes(p.phase) ||
    (data.demo && p.phase === 'failed')
  b.disabled = pending || broken || data.closing || disabled || (permission && !permission.enabled)
  if (permission && !permission.enabled) b.dataset.reason = permission.reason
  if (disabled) b.title = '请等待交接完成或核实实例状态'
  return b
}
async function command(p, action, label) {
  if (pending || (!data.demo && !p.queue_control) || broken) return
  const active = generation
  const demo = data.demo
  pending = true
  try {
    const review = demo
      ? { action, revision: p.revision, confirmation: '只更改本次模拟队列，不会连接设备。' }
      : await api('instance/' + p.id + '/control')
    if (active !== generation) return
    if (review.action !== action || (!demo && review.id !== p.id))
      throw Error('队列已变化，请刷新后再操作。')
    const detail = demo
      ? review.confirmation
      : [data.games[p.game], data.devices[p.id], p.id].join(' · ') + '\n\n' + review.confirmation
    if (!(await confirmAction(label + ' · ' + p.name, detail)) || active !== generation || broken) return
    const result = await api(demo ? 'demo' : 'control', { id: p.id, action, revision: review.revision })
    if (active === generation) info(result.message || '')
  } catch (e) {
    if (active === generation) info(e.message, true)
  } finally {
    pending = false
    if (active === generation) refresh(active)
  }
}

function renderFleet() {
  const devices = view === 'devices'
  const profiles = data.cluster ? [...data.profiles] : visibleProfiles()
  const order = (p) =>
    p.position || (['starting', 'busy', 'draining', 'idle', 'blocked'].includes(p.phase) ? 0 : 1000)
  if (!devices) profiles.sort((a, b) => order(a) - order(b))
  const key = JSON.stringify([
    view,
    profiles,
    data.used,
    pending,
    broken,
    data.nodes,
    data.operations,
    data.migrations,
  ])
  if (listKey === key) return
  listKey = key
  if (data.cluster && devices) {
    body.replaceChildren(fleet(data, (id) => go(data.profiles.find((p) => p.id === id)?.app ? 'app' : 'overview', id)))
    return
  }
  const card = box(devices ? '节点 · ' + data.node : '账号队列', 'fleet')
  card.append(
    el(
      'p',
      data.observe
        ? '仅观测设备，未分配槽位'
        : '槽位占用 ' +
            data.used +
            ' / ' +
            data.slots +
            '　·　' +
            profiles.length +
            ' 个账号　·　' +
            new Set(profiles.map((p) => data.devices[p.id])).size +
            ' 台设备',
      'sub',
    ),
  )
  if (devices) {
    const facts = el('div', null, 'policy')
    const duration = (seconds) =>
      seconds >= 60 && seconds % 60 === 0 ? seconds / 60 + ' 分钟' : seconds + ' 秒'
    const policy = data.policy
    if (policy) {
      for (const [title, value, symbol] of [
        ['使用槽位', data.used + ' / ' + data.slots, 'Layers'],
        ['空闲释放', duration(policy.idle_release), 'Timer'],
        ['提前预热', duration(policy.prewarm), 'TimerReset'],
        ['最长会话', duration(policy.max_session), 'Clock3'],
      ]) {
        const cell = el('div')
        const label = el('small', title)
        label.prepend(icon(symbol))
        cell.append(label, el('strong', value))
        facts.append(cell)
      }
      card.append(facts)
    }
    card.append(el('h2', '设备列表'))
  }
  for (const p of profiles) {
    const item = el('article', null, 'instance')
    const name = el('div')
    name.append(
      el('strong', p.node_id ? p.node_id + ' · ' + p.name : devices ? data.devices[p.id] : p.name),
      el(
        'small',
        devices && p.name.startsWith(data.games[p.game])
          ? p.name
          : data.games[p.game] + ' · ' + (devices ? p.name : data.devices[p.id]),
      ),
    )
    const status = el('div')
    status.append(
      el('b', phases[p.phase], p.phase),
      el(
        'small',
        p.node_id
          ? [p.online ? '' : '离线快照', p.ownership, progress(p)].filter(Boolean).join(' · ')
          : progress(p),
      ),
    )
    const mode = el('div', modes[p.mode])
    if (p.priority != null) mode.append(el('small', '优先级 ' + p.priority))
    const actions = el('div', null, 'actions')
    if ((data.demo || p.queue_control) && !devices) actions.append(queueButton(p))
    const enter = button(
      '进入实例',
      () => {
        if (scope && scope !== data.devices[p.id]) scope = ''
        go('overview', p.id)
      },
      'secondary',
    )
    enter.append(icon('ChevronRight'))
    actions.append(enter)
    if (devices) name.prepend(icon('Smartphone'))
    item.append(name, status, mode, actions)
    card.append(item)
  }
  body.replaceChildren(card)
}

let requestId = 0
async function refresh(active, initial = false) {
  clearTimeout(timer)
  const request = ++requestId
  const valid = () => generation === active && request === requestId
  try {
    const packet = await api('overview')
    if (!valid()) return
    if (session && packet.session !== session && (!packet.cluster || drafts.size || saving || pending)) {
      for (const b of body.querySelectorAll('.command button,.actions button')) b.disabled = true
      broken = true
      info('服务已切换，请刷新浏览器后再操作。', true)
      return
    }
    session = packet.session
    setSession(session)
    data = packet
    const [key, page, requested] = route.slice(1).split('/')
    const v2 = (p) => p && [2, 3].includes(data.plugin_api?.[p.game])
    if (initial) {
      view =
        data.cluster && !data.profiles.length
          ? 'devices'
          : route === '#plugins' || !data.profiles.length
            ? 'plugins'
            : Object.hasOwn(titles, page)
              ? page
              : 'overview'
      row =
        data.profiles.find((p) => p.id === key) ||
        data.profiles.find((p) => p.id === row?.id) ||
        data.profiles[0]
      if (row) {
        if (!route || !scopeKey) {
          try {
            scope = sessionStorage.getItem('autoscript.device.' + data.node) || ''
          } catch {}
          if (!route) row = data.profiles.find((p) => data.devices[p.id] === scope) || row
        }
        if (scope && data.devices[row.id] !== scope) {
          scope = ''
          rememberScope()
        }
        if (!route && row.app) view = 'app'
        if (view === 'app' && !row.app) view = 'overview'
        if (page === 'page' && requested && v2(row) && key === row.id) {
          view = 'page'
          pageId = requested
        }
        remembered.set((row.node_id || '') + ':' + row.game, row.id)
      }
      if (!route || (route !== '#plugins' && key !== row?.id)) {
        route = url(view)
        history.replaceState(null, '', route)
      }
    } else {
      row = data.profiles.find((p) => p.id === row?.id)
      if (data.cluster && !row && data.profiles.length) {
        return load()
      }
    }
    renderScope()
    if (data.cluster && view === 'settings' && !initial) {
      const locked =
        !row?.online ||
        row?.ownership !== '已分配' ||
        data.nodes.find((n) => n.id === row?.node_id)?.maintenance
      if ($('.savebar')) $('.savebar').inert = locked
      if (locked) info('节点失联或归属变更，已保留草稿。重连后请核对配置。', true)
      else if (broken) info()
      broken = locked
      timer = setTimeout(() => refresh(active), 2000)
      return
    }
    const path = row ? 'instance/' + row.id + '/' : ''
    const [snapshot, doc, registry, packetV2] = await Promise.all([
      ['overview', 'stats', 'logs', 'history', 'app'].includes(view) ? api(path + 'state') : null,
      initial && row
        ? api(path + 'settings').catch((e) => {
            if (view === 'settings') throw e
            return { panels: [] }
          })
        : null,
      view === 'plugins' ? api('plugins') : null,
      v2(row) && (initial || !['devices', 'queue'].includes(view))
        ? api(path + 'workspace').catch((error) => ({
            error: error.message,
            pages: [],
            actions: [],
            resources: [],
          }))
        : null,
    ])
    if (!valid()) return
    if (broken || workspace?.error) info()
    broken = false
    if (initial || packetV2) workspace = packetV2
    if (workspace?.error) info('工作台暂不可用 · ' + workspace.error, true)
    renderNav()
    if (initial) {
      schema = doc
      if (!schema?.panels.some((p) => p.name === selectedTask)) selectedTask = schema?.panels[0]?.name
      renderTree()
    }
    if (view === 'app') {
      if (!row.app || (application && application.binding !== (row.app.binding || row.app.revision)))
        return load()
      if (!application) application = mountApplication(body, row, go)
      application.update(row, data, snapshot)
    } else if (view === 'page') {
      const page = workspace?.pages.find((p) => p.id === pageId)
      if (!renderPage) renderPage = pageView(active)
      renderPage(
        page || {
          status: 'unavailable',
          hint: workspace?.error || '当前实例未提供此页面，请从侧栏选择其他内容。',
          components: [],
        },
      )
    } else if (view === 'settings') {
      showPanel = editor(
        schema,
        row,
        load,
        () => generation === active,
        (v) => {
          saving = v
        },
        workspace?.preview,
      )
      if (showPanel) showPanel(schema.panels.find((p) => p.name === selectedTask))
      if (data.cluster) timer = setTimeout(() => refresh(active), 2000)
      return
    } else if (view === 'plugins') {
      $('#context').hidden = false
      plugins(registry, () => generation === active)
      return
    } else if (view === 'queue' || view === 'devices') renderFleet()
    else {
      if (!dashboard) dashboard = createDashboard(body, view, openTask, go)
      dashboard.update(snapshot, row, data, queueButton, schema, workspace)
    }
    if (data.closing) info('节点已停止分配槽位。', true)
  } catch (e) {
    if (!valid()) return
    broken = true
    info('无法更新 · ' + e.message, true)
    for (const b of body.querySelectorAll('.command button,.actions button')) b.disabled = true
    if (initial || !dashboard) listKey = ''
    timer = setTimeout(() => refresh(active, initial), 3000)
    return
  }
  if (valid()) timer = setTimeout(() => refresh(active), 1400)
}

async function load(message = '') {
  application?.dispose()
  application = null
  const active = ++generation
  clearTimeout(timer)
  route = location.hash
  info(message)
  drafts.clear()
  if (row && route.split('/')[0] !== '#' + row.id) {
    $('#tree').hidden = true
    selectedTask = null
  }
  showPanel = null
  listKey = ''
  dashboard = null
  renderPage = null
  workspace = null
  navKey = null
  $('#tree').hidden = true
  $('dialog.preview')?.close()
  unmount(body)
  body.replaceChildren()
  $('#context').hidden = true
  $('#workspace').scrollTop = 0
  await refresh(active, true)
}
load()
