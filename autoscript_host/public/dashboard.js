import { queue, railHandle, monitorTabs } from './ap.js'
import { el, button, box, icon } from './ui.js'
import { metricCard } from './workspace.js'
export const phases = {
  starting: '启动中',
  busy: '运行中',
  idle: '等待中',
  queued: '排队中',
  sleeping: '休眠中',
  draining: '交接中',
  blocked: '待核实',
  failed: '异常',
  paused: '已暂停',
}
export const modes = { resident: '常驻', elastic: '弹性', queued: '轮换', observe: '观测' }
const taskStates = {
  pending: '待运行',
  waiting: '等待中',
  running: '运行中',
  disabled: '已关闭',
  failed: '异常',
  stopping: '交接中',
  unknown: '待核实',
  stopped: '已停止',
  active: '运行中',
  blocked: '待核实',
  paused: '已暂停',
  error: '异常',
}
function time(epoch) {
  return new Date(epoch * 1000).toLocaleTimeString('zh-CN', { hour12: false })
}
export function progress(row) {
  if (row.position) return '排队第 ' + row.position + ' 位'
  if (row.wake_at) return time(row.wake_at) + ' 唤醒'
  return row.task || row.detail || ''
}
function action(name, label, fn) {
  const b = button('', fn, 'tool')
  b.append(icon(name))
  b.title = label
  b.setAttribute('aria-label', label)
  return b
}
function toggle(b, on) {
  b.setAttribute('aria-pressed', String(on))
}
const art = {
  田地总数: ['LandPlot', '家园地块', 'earth'],
  生长中: ['Sprout', '正在生长的作物', 'green'],
  已成熟: ['Wheat', '等待收获', 'gold'],
  背包种子: ['PackageOpen', '种子库存合计', 'blue'],
  原生调用: ['Activity', '本轮运行统计', 'blue'],
  未成功: ['TriangleAlert', '按任务收据统计', 'orange'],
  日用截止: ['Clock3', '主机本地时间', 'violet'],
  出击关卡: ['Anchor', '当前运行配置', 'green'],
}
function resources(state, row, data, workspace, stats) {
  const tiles = el('div', null, 'metrics')
  const metrics = state.metrics || []
  const entries = metrics.map(([name, value], index) => {
    const [symbol, hint, color] =
      (Object.hasOwn(art, name) ? art[name] : null) ||
      [
        ['Box', '实例数据', 'blue'],
        ['Boxes', '实例数据', 'green'],
        ['Bell', '实例数据', 'gold'],
        ['Activity', '实例数据', 'violet'],
      ][index % 4]
    return [name, value, symbol, hint, color]
  })
  entries.push(
    ['设备', data.devices[row.id], 'MonitorSmartphone', '节点 · ' + data.node, 'blue'],
    [
      '账号状态',
      phases[row.phase],
      'UserRound',
      [modes[row.mode], progress(row)].filter(Boolean).join(' · '),
      'green',
    ],
  )
  const cards = entries.map(([label, value, icon, hint, tone]) => ({ label, value, icon, hint, tone }))
  const supplied = workspace?.resources
  const list = supplied?.length
    ? stats
      ? [...supplied, ...cards.slice(-2)]
      : supplied.length >= 6
        ? supplied.slice(0, 6)
        : [...supplied.slice(0, 4), ...cards.slice(-2)]
    : cards
  tiles.dataset.count = list.length - 2
  tiles.classList.toggle('many', list.length > 6)
  tiles.style.setProperty('--tail', (list.length - 2) % 4 || 4)
  tiles.append(...list.map((resource, index) => metricCard(resource, index, true)))
  return tiles
}
function widget(openTask, go) {
  const scheduler = el('section', null, 'scheduler')
  const heading = el('h2', '调度器')
  heading.prepend(icon('CalendarClock'))
  const counters = el('div', null, 'counts')
  const command = el('div', null, 'command')
  const summary = el('div', null, 'line summary')
  const stats = button('统计', () => go('stats'))
  stats.append(icon('ChevronRight'))
  summary.append(
    stats,
    action('Settings2', '查看账号队列和调度模式', () => go('queue')),
  )
  const tasks = el('div', null, 'task-root')
  const handle = el('div')
  scheduler.append(heading, counters, command, summary, tasks, handle)
  scheduler.classList.add('instance-page-rail-wrap')
  railHandle(handle)
  let previous = ''
  function update(state, row, data, queueButton, schema, workspace) {
    const list = state.tasks || []
    const signature = JSON.stringify(list)
    if (previous !== signature) {
      previous = signature
      const enabled = list.filter((t) => t.enabled !== false)
      const counts = ['运行中', '待运行', '等待中'].map(
        (label) => enabled.filter((t) => taskStates[t.state] === label).length,
      )
      counters.replaceChildren(
        ...counts.map((n, i) => {
          const counter = el('div')
          counter.append(el('strong', n), el('span', ['运行中', '待运行', '等待中'][i]))
          return counter
        }),
      )
      const targets = new Map()
      for (const p of schema.panels) {
        targets.set(p.name, p.name)
        if (!workspace) targets.set(p.title, p.name)
      }
      queue(tasks, { tasks: list, targets, onSelect: openTask })
    }
    const b = queueButton(row, true, workspace)
    const last = command.firstChild
    if (row.revision) b.dataset.rev = row.revision
    if (!last || last.outerHTML !== b.outerHTML) {
      command.replaceChildren(b)
      if (b.dataset.reason) command.append(el('small', b.dataset.reason))
    }
  }
  return { scheduler, update }
}

function details(state) {
  const grid = el('div', null, 'details')
  if (state.tiles) {
    const card = box(state.tiles.title)
    const plots = el('div', null, 'tiles')
    for (const [n, title, status, tone] of state.tiles.rows) {
      const tile = el('div', null, 'tile ' + tone)
      tile.append(el('strong', title), el('small', '#' + n + ' · ' + status))
      plots.append(tile)
    }
    card.append(plots)
    grid.append(card)
  }
  for (const section of state.sections || []) {
    const card = box(section.title)
    for (const text of section.rows) card.append(el('div', text, 'entry'))
    grid.append(card)
  }
  return grid
}
function monitor(view, go) {
  const panel = el('section', null, 'monitor')
  const tabs = el('div', null, 'monitor-tabs')
  const top = el('div', null, 'monitor-head')
  const more = button('', () => go('stats'), 'all-resources')
  more.hidden = true
  top.append(tabs, more)
  const toolbar = el('div', null, 'toolbar')
  const list = el('div', null, 'lines')
  panel.append(top, toolbar, list)
  let section = view === 'history' ? 'history' : 'logs',
    descending = false,
    paused = false,
    wrapped = false
  let snapshot, live, signature, tabKey, options
  const query = el('input')
  query.type = 'search'
  query.placeholder = '搜索当前内容'
  query.setAttribute('aria-label', '搜索当前内容')
  query.hidden = true
  query.oninput = render
  const search = action('Search', '搜索', () => {
    query.hidden = !query.hidden
    if (query.hidden) {
      query.value = ''
      render()
    } else query.focus()
  })
  const pause = action('Pause', '暂停刷新', () => {
    paused = !paused
    pause.replaceChildren(icon(paused ? 'Play' : 'Pause'))
    pause.title = paused ? '恢复刷新' : '暂停刷新'
    pause.setAttribute('aria-label', pause.title)
    toggle(pause, paused)
    if (!paused) {
      snapshot = live
      render()
    }
  })
  const order = action('ArrowDownUp', '切换时间顺序', () => {
    descending = !descending
    toggle(order, descending)
    render()
  })
  const layout = action('LayoutGrid', '切换列表样式', () => {
    wrapped = !wrapped
    toggle(layout, wrapped)
    list.classList.toggle('blocks', wrapped)
  })
  const download = action('Download', '导出', () => {
    const blob = new Blob(
      [
        filtered()
          .map((r) => r.text)
          .join('\n'),
      ],
      { type: 'text/plain;charset=utf-8' },
    )
    const a = el('a')
    a.href = URL.createObjectURL(blob)
    a.download = 'AutoScript-' + section + '.txt'
    a.click()
    setTimeout(() => URL.revokeObjectURL(a.href), 1000)
  })
  download.append(el('span', '导出'))
  toolbar.append(query, search, pause, order, layout, download)
  function filtered() {
    const records =
      section === 'logs'
        ? (snapshot.logs || []).map((log) => {
            const at = log.at?.slice(11, 19) || ''
            const level = phases[log.level] || taskStates[log.level] || log.level || ''
            return { at, level, message: log.text, text: [at, level, log.text].filter(Boolean).join('  ') }
          })
        : [...(snapshot.history || [])].reverse().map((text) => ({ text, message: text }))
    const matches = records.filter((r) => r.text.toLowerCase().includes(query.value.toLowerCase()))
    return descending ? matches.reverse() : matches
  }
  function render() {
    if (!snapshot) return
    monitorTabs(tabs, options, section, (id) => {
      section = id
      query.hidden = true
      query.value = ''
      render()
      list.scrollTop = 0
    })
    toolbar.hidden = section === 'details'
    if (section === 'details') {
      list.replaceChildren(details(snapshot))
      return
    }
    const entries = filtered()
    download.disabled = !entries.length
    const atEnd = list.scrollHeight - list.clientHeight - list.scrollTop < 25
    list.replaceChildren(
      ...entries.map((item) => {
        const line = el('div', null, 'log')
        if (item.at) line.append(el('time', item.at))
        if (item.level) line.append(el('b', item.level))
        line.append(el('span', item.message))
        return line
      }),
    )
    if (!entries.length) {
      const empty = el('div', null, 'empty')
      const logs = section === 'logs'
      empty.append(
        icon(logs ? 'Terminal' : 'ScrollText'),
        el('h3', query.value ? '没有匹配的内容' : logs ? '日志通道已就绪' : '暂无运行记录'),
        el(
          'p',
          query.value
            ? '换个关键词试试。'
            : logs
              ? '启动任务后，日志将在这里显示。'
              : '任务结束后，这里会显示执行结果。',
        ),
      )
      list.append(empty)
    }
    if (!descending && atEnd) list.scrollTop = list.scrollHeight
  }
  function update(state, workspace) {
    const n = workspace?.resources.length || 0
    more.hidden = n < 5
    if (!more.hidden && more.dataset.count !== String(n)) {
      more.dataset.count = String(n)
      more.replaceChildren(el('span', '全部资源 · ' + n), icon('ChevronRight'))
    }
    live = state
    const hasDetails = !!(state.tiles || state.sections?.length)
    const key = JSON.stringify([hasDetails, state.tiles?.title])
    if (key !== tabKey) {
      tabKey = key
      options = [
        ['logs', '日志', 'Terminal'],
        ['history', '运行记录', 'FileClock'],
      ]
      if (hasDetails)
        options.push([
          'details',
          state.tiles?.title || '实例详情',
          state.tiles ? 'LandPlot' : 'BookOpenText',
        ])
      if (!hasDetails && section === 'details') section = 'logs'
    }
    if (paused) return
    const next = JSON.stringify([state.logs, state.history, state.tiles, state.sections])
    if (next === signature) return
    signature = next
    snapshot = state
    render()
  }
  return { panel, update }
}

export function createDashboard(body, view, openTask, go) {
  const stats = view === 'stats'
  const wrapper = el('div', null, stats ? 'statistics' : 'columns')
  const rail = stats ? null : widget(openTask, go)
  const feed = stats ? null : monitor(view, go)
  const right = el('div', null, 'right')
  const metrics = el('div')
  if (stats) wrapper.append(metrics)
  else {
    right.append(metrics, feed.panel)
    wrapper.append(rail.scheduler, right)
  }
  body.replaceChildren(wrapper)
  let last = ''
  return {
    update(state, row, data, queueButton, schema, workspace) {
      if (!stats) {
        rail.update(state, row, data, queueButton, schema, workspace)
        feed.update(workspace ? { ...state, tiles: null, sections: [] } : state, workspace)
      }
      const signature = JSON.stringify([
        row.phase,
        row.position,
        row.detail,
        row.task,
        row.wake_at,
        state.metrics,
        workspace?.resources,
        stats && state,
      ])
      if (signature !== last) {
        last = signature
        metrics.replaceChildren(resources(state, row, data, workspace, stats))
        if (stats) {
          const record = box('运行记录')
          for (const text of state.history || []) record.append(el('div', text, 'entry'))
          if (!state.history?.length) record.append(el('small', '暂无运行记录'))
          if (!workspace) metrics.append(details(state))
          metrics.append(record)
        }
      }
    },
  }
}
