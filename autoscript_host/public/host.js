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
import { createDashboard, icon, phases, modes, progress } from './dashboard.js'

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
glyphButton('#menu', 'PanelLeft', () =>
  narrow.matches ? document.body.classList.toggle('menu-open') : toggleSidebar(),
)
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
$('.device').prepend(icon('Smartphone'))
$('.device').append(icon('ChevronDown'))
$('#native').append(icon('ExternalLink'))
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') hideMenu()
})

function url(page, id = row?.id) {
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
  go(['settings', 'overview', 'stats', 'logs', 'history'].includes(view) ? view : 'overview', id)
}
function visibleProfiles() {
  return data.profiles.filter((p) => !scope || data.devices[p.id] === scope)
}
$('#device').onchange = (e) => {
  const next = e.target.value
  e.target.value = scope
  if (next === scope) return
  const candidates = data.profiles.filter((p) => !next || data.devices[p.id] === next)
  const target = candidates.find((p) => p.id === row?.id) || candidates[0]
  if (target?.id !== row?.id && !canLeave()) return
  scope = next
  if (target?.id !== row?.id) {
    history.pushState(null, '', url('overview', target.id))
    load()
  } else {
    renderScope()
    if (view === 'queue' || view === 'devices') renderFleet()
  }
}

function renderScope() {
  $('#mode').textContent = data.demo ? '模拟演示' : data.observe ? '本机观测' : '本机托管'
  const available = visibleProfiles()
  const games = [...new Set(available.map((p) => p.game))]
  const group = available.filter((p) => p.game === row?.game)
  const key = JSON.stringify([scope, row?.id, available.map((p) => p.id)])
  if (scopeKey !== key) {
    scopeKey = key
    $('#node').replaceChildren(icon('Server'), el('span', '本机 · ' + data.node), icon('ChevronRight'))
    $('#device').replaceChildren(
      new Option('全部设备', ''),
      ...[...new Set(Object.values(data.devices))].map((d) => new Option(d, d)),
    )
    $('#device').value = scope
    $('#games').replaceChildren(
      ...games.map((game) => {
        const b = button(data.games[game], () => {
          const matches = visibleProfiles().filter((p) => p.game === game)
          selectProfile((matches.find((p) => p.id === remembered.get(game)) || matches[0]).id)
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
  $('#title').textContent = titles[view]
  document.title = titles[view] + ' · AutoScript'
  $('#nav').replaceChildren(
    ...Object.entries(nav)
      .filter(([page]) => row || page === 'plugins')
      .map(([page, [label, name]]) => {
        const a = el('a', label)
        a.href = url(page)
        a.onclick = (e) => {
          e.preventDefault()
          go(page)
        }
        a.prepend(icon(name))
        a.toggleAttribute(
          'aria-current',
          page === view || (page === 'overview' && ['logs', 'history'].includes(view)),
        )
        return a
      }),
  )
}
function openTask(name) {
  hideMenu()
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
function queueButton(p, large = false) {
  const resume = p.phase === 'paused'
  const label = resume ? '加入队列' : '暂停托管'
  if (!data.demo) {
    const b = button(
      data.observe ? '查看设备' : '查看账号队列',
      () => go(data.observe ? 'devices' : 'queue'),
      'primary',
    )
    b.prepend(icon(data.observe ? 'Smartphone' : 'ListOrdered'))
    return b
  }
  const b = button(
    label,
    () => command(p, resume ? 'resume' : 'pause', label),
    large ? 'primary' : 'secondary',
  )
  b.prepend(icon(resume ? 'Play' : 'Pause'))
  b.disabled = pending || broken || data.closing || ['failed', 'blocked', 'draining'].includes(p.phase)
  return b
}
async function command(p, action, label) {
  if (pending || !data.demo || broken) return
  const active = generation
  if (
    !(await confirmAction(label + ' · ' + p.name, '只更改本次模拟队列，不会连接设备。')) ||
    active !== generation
  )
    return
  pending = true
  try {
    await api('demo', { id: p.id, action, revision: p.revision })
    info()
  } catch (e) {
    info(e.message, true)
  } finally {
    pending = false
    if (active === generation) refresh(active)
  }
}

function renderFleet() {
  const devices = view === 'devices'
  const profiles = visibleProfiles()
  const order = (p) =>
    p.position || (['starting', 'busy', 'draining', 'idle', 'blocked'].includes(p.phase) ? 0 : 1000)
  if (!devices) profiles.sort((a, b) => order(a) - order(b))
  const key = JSON.stringify([view, profiles, data.used, pending, broken])
  if (listKey === key) return
  listKey = key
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
      el('strong', devices ? data.devices[p.id] : p.name),
      el(
        'small',
        devices && p.name.startsWith(data.games[p.game])
          ? p.name
          : data.games[p.game] + ' · ' + (devices ? p.name : data.devices[p.id]),
      ),
    )
    const status = el('div')
    status.append(el('b', phases[p.phase], p.phase), el('small', progress(p)))
    const mode = el('div', modes[p.mode])
    if (p.priority != null) mode.append(el('small', '优先级 ' + p.priority))
    const actions = el('div', null, 'actions')
    if (data.demo && !devices) actions.append(queueButton(p))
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
    if (session && packet.session !== session) {
      for (const b of body.querySelectorAll('.command button,.actions button')) b.disabled = true
      broken = true
      info('服务已切换，请刷新浏览器后再操作。', true)
      return
    }
    session = packet.session
    setSession(session)
    data = packet
    const [key, page] = route.slice(1).split('/')
    if (initial) {
      view =
        route === '#plugins' || !data.profiles.length
          ? 'plugins'
          : Object.hasOwn(titles, page)
            ? page
            : 'overview'
      row =
        data.profiles.find((p) => p.id === key) ||
        data.profiles.find((p) => p.id === row?.id) ||
        data.profiles[0]
      if (row) {
        if (scope && data.devices[row.id] !== scope) scope = ''
        remembered.set(row.game, row.id)
      }
      if (!route || (route !== '#plugins' && key !== row?.id)) {
        route = url(view)
        history.replaceState(null, '', route)
      }
      renderNav()
    } else row = data.profiles.find((p) => p.id === row?.id)
    renderScope()
    const path = row ? 'instance/' + row.id + '/' : ''
    const [snapshot, doc, registry] = await Promise.all([
      ['overview', 'stats', 'logs', 'history'].includes(view) ? api(path + 'state') : null,
      initial && row
        ? api(path + 'settings').catch((e) => {
            if (view === 'settings') throw e
            return { panels: [] }
          })
        : null,
      view === 'plugins' ? api('plugins') : null,
    ])
    if (!valid()) return
    if (broken) info()
    broken = false
    if (initial) {
      schema = doc
      if (!schema?.panels.some((p) => p.name === selectedTask)) selectedTask = schema?.panels[0]?.name
      renderTree()
    }
    if (view === 'settings') {
      showPanel = editor(
        schema,
        row,
        load,
        () => generation === active,
        (v) => {
          saving = v
        },
      )
      if (showPanel) showPanel(schema.panels.find((p) => p.name === selectedTask))
      return
    }
    if (view === 'plugins') {
      $('#context').hidden = false
      plugins(registry, () => generation === active)
      return
    }
    if (view === 'queue' || view === 'devices') renderFleet()
    else {
      if (!dashboard) dashboard = createDashboard(body, view, openTask, go)
      dashboard.update(snapshot, row, data, queueButton, schema)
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
  unmount(body)
  body.replaceChildren()
  $('#context').hidden = true
  $('#workspace').scrollTop = 0
  await refresh(active, true)
}
load()
