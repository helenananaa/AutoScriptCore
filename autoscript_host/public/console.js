const $ = (s) => document.querySelector(s)
function el(tag, text, style) {
  const element = document.createElement(tag)
  if (text != null) element.textContent = text
  if (style) element.className = style
  return element
}
function button(title, fn, style) {
  const b = el('button', title, style)
  b.onclick = fn
  return b
}
function box(title, style = '') {
  const card = el('section', null, 'box ' + style)
  if (title) card.append(el('h2', title))
  return card
}
function info(text = '', bad = false) {
  const bar = $('#notice')
  bar.hidden = !text
  bar.textContent = text
  bar.classList.toggle('bad', bad)
}
function theme(dark) {
  document.documentElement.toggleAttribute('data-dark', dark)
  document.documentElement.dataset.theme = dark ? 'modern-dark' : 'modern-light'
  try {
    localStorage.setItem('autoscript.theme', document.documentElement.dataset.theme)
  } catch {}
}
try {
  const current = localStorage.getItem('autoscript.theme')
  theme(current ? current === 'modern-dark' : matchMedia('(prefers-color-scheme: dark)').matches)
} catch {}
$('#theme').onclick = () => theme(!document.documentElement.hasAttribute('data-dark'))

const tabs = { overview: '运行总览', settings: '任务配置', logs: '运行日志', history: '运行记录' }
const phases = {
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
const taskStates = {
  pending: '已到期',
  waiting: '已排期',
  running: '运行中',
  disabled: '已关闭',
  failed: '异常',
  stopped: '已停止',
  active: '运行中',
  blocked: '待核实',
  paused: '已暂停',
}
const body = $('#body')
const drafts = new Map()
let generation = 0,
  session,
  row,
  view,
  previous,
  route,
  timer,
  saving = false
async function api(path, command) {
  const headers = { 'X-ALAS-Client': '1' }
  if (command) Object.assign(headers, { 'X-ALAS-Session': session, 'Content-Type': 'application/json' })
  const response = await fetch('/api/' + path, {
    headers,
    method: command ? 'POST' : 'GET',
    signal: AbortSignal.timeout(10000),
    body: command ? JSON.stringify({ ...command, confirmed: true }) : undefined,
  })
  const data = await response.json()
  if (!response.ok) throw Error(data.message || '操作失败，请重新载入')
  return data
}
function confirmAction(title, detail) {
  const dialog = $('dialog')
  $('#question').textContent = title
  $('#review').textContent = detail
  dialog.returnValue = 'cancel'
  dialog.showModal()
  return new Promise((resolve) => {
    dialog.onclose = () => {
      $('#review').textContent = ''
      resolve(dialog.returnValue === 'ok')
    }
  })
}
function openOverview(state) {
  const metrics = el('div', null, 'metrics')
  for (const [title, value] of state.metrics || []) {
    const card = box()
    card.append(el('small', title), el('b', value))
    metrics.append(card)
  }
  const items = [metrics]
  if (state.note) items.push(el('div', state.note, 'sub'))
  if (state.tiles) {
    const card = box(state.tiles.title)
    const grid = el('div', null, 'tiles')
    for (const [n, title, status, tone] of state.tiles.rows) {
      const tile = el('div', null, 'tile ' + tone)
      tile.append(el('b', title), el('small', '#' + n + ' · ' + status))
      grid.append(tile)
    }
    card.append(grid)
    items.push(card)
  }
  const plan = box('任务计划')
  for (const t of state.tasks || []) {
    const track = el('div', null, 'track')
    track.append(
      el('strong', t.title),
      el('span', t.enabled === false ? '已关闭' : taskStates[t.state] || t.state),
      el('time', t.nextRun ? t.nextRun.replace('T', ' ').slice(0, 19) : '—', 'sub'),
    )
    plan.append(track)
  }
  if (!state.tasks?.length) plan.append(el('small', '当前没有已排期的任务'))
  items.push(plan)
  const cols = el('div', null, 'columns')
  for (const section of state.sections || []) {
    const card = box(section.title)
    for (const text of section.rows) card.append(el('div', text, 'entry'))
    cols.append(card)
  }
  body.replaceChildren(...items, cols)
}
function records(state) {
  const logging = view === 'logs'
  const lines = logging
    ? [...(state.logs || [])].reverse().map((l) => [l.at, l.level, l.text].filter(Boolean).join('  '))
    : state.history || []
  const list = box()
  const query = $('#query') || el('input')
  query.id = 'query'
  query.placeholder = '搜索' + tabs[view]
  query.setAttribute('aria-label', query.placeholder)
  const render = () => {
    const matches = lines.filter((x) => x.toLowerCase().includes(query.value.toLowerCase()))
    list.replaceChildren(...matches.map((line) => el('div', line, logging ? 'entry log' : 'entry')))
    if (!matches.length) list.append(el('small', query.value ? '没有匹配记录' : '暂无记录'))
  }
  query.oninput = render
  if (!query.isConnected) body.replaceChildren(query, list)
  else body.lastElementChild.replaceWith(list)
  render()
}
function display(item, value) {
  if (typeof value === 'boolean') return value ? '开启' : '关闭'
  return item.options?.find(([key]) => key === value)?.[1] ?? String(value ?? '—')
}
function editor(doc) {
  const current = generation
  if (!doc.panels.length) {
    body.replaceChildren(el('div', doc.note || '暂无配置', 'box'))
    return
  }
  const wrap = el('div', null, 'editor')
  const side = el('div')
  const search = el('input')
  search.placeholder = '搜索任务或字段'
  search.id = 'search'
  search.setAttribute('aria-label', search.placeholder)
  const choices = el('div', null, 'choices')
  side.append(search, choices)
  const fields = el('div', null, 'fields')
  const savebar = box(null, 'savebar')
  const save = button('保存修改', submit, 'primary')
  const reset = button('重新载入', async () => {
    if (!drafts.size || (await confirmAction('放弃未保存的修改？', '将获取最新配置。'))) load()
  })
  savebar.append(el('small', doc.note), reset, save)
  wrap.append(side, fields)
  body.replaceChildren(wrap, savebar)
  function count() {
    save.disabled = saving || !doc.writable || !drafts.size
    save.textContent = doc.writable ? '保存修改 (' + drafts.size + ')' : '当前只读'
  }
  count()
  async function submit() {
    if (saving || !drafts.size) return
    const batch = [...drafts.values()]
    for (const { item, value } of batch) {
      if (
        item.type === 'integer' &&
        (!Number.isSafeInteger(value) || value < item.min || value > item.max)
      ) {
        info(item.title + ' 需要填写 ' + item.min + ' 到 ' + item.max + ' 的整数', true)
        return
      }
    }
    const diff = batch
      .map(
        ({ title, item, value }) =>
          title + ' · ' + item.title + '    ' + display(item, item.value) + ' → ' + display(item, value),
      )
      .join('\n')
    if (!(await confirmAction('确认保存 · ' + row.name, diff)) || current !== generation) return
    saving = true
    count()
    try {
      const result = await api('settings', {
        id: row.id,
        revision: doc.revision,
        changes: batch.map(({ item, value }) => ({ path: item.path, value })),
      })
      if (generation !== current) return
      drafts.clear()
      saving = false
      await load(result.message)
    } catch (e) {
      info(e.message + '。已保留草稿，请核对后再操作。', true)
    } finally {
      saving = false
      count()
    }
  }
  function show(panel) {
    for (const b of choices.children) b.toggleAttribute('aria-current', b.dataset.key === panel.name)
    fields.replaceChildren()
    for (const group of panel.groups) {
      const card = box(group.group_title)
      for (const item of group.items) {
        const label = el('label', null, 'field')
        const caption = el('div')
        caption.append(el('strong', item.title))
        if (item.help) caption.append(el('small', item.help))
        if (item.evidence) caption.append(el('small', item.evidence))
        label.append(caption)
        const v = drafts.get(item.path)?.value ?? item.value
        if (
          !doc.writable ||
          !item.editable ||
          !['select', 'integer', 'checkbox', 'text'].includes(item.type)
        ) {
          label.append(el('span', display(item, v), 'sub'))
        } else {
          const input = el(item.type === 'select' ? 'select' : 'input')
          input.setAttribute('aria-label', item.title)
          input.name = item.path
          if (item.type === 'select') {
            for (const [key, title] of item.options) input.add(new Option(title, key))
          } else if (item.type === 'checkbox') {
            input.type = 'checkbox'
            input.setAttribute('role', 'switch')
            input.checked = v
          } else if (item.type === 'integer') {
            Object.assign(input, {
              type: 'number',
              min: item.min,
              max: item.max,
              step: 1,
              required: true,
            })
          } else input.maxLength = item.maxLength ?? 256
          if (item.type !== 'checkbox') input.value = v
          input.oninput = () => {
            const value =
              item.type === 'checkbox'
                ? input.checked
                : item.type === 'integer'
                  ? input.valueAsNumber
                  : input.value
            if (value === item.value) drafts.delete(item.path)
            else drafts.set(item.path, { title: panel.title, item, value })
            count()
          }
          label.append(input)
        }
        card.append(label)
      }
      fields.append(card)
    }
  }
  function filter() {
    const needle = search.value.trim().toLowerCase()
    const panels = doc.panels.filter((p) =>
      [p.title, p.name, ...p.groups.flatMap((g) => [g.group_title, ...g.items.map((i) => i.title)])].some(
        (t) => t.toLowerCase().includes(needle),
      ),
    )
    choices.replaceChildren()
    let category
    for (const p of panels) {
      if (p.category && p.category !== category) {
        category = p.category
        choices.append(el('small', category, 'category'))
      }
      const b = button(p.title, () => show(p))
      b.dataset.key = p.name
      choices.append(b)
    }
    if (panels.length) show(panels[0])
    else fields.replaceChildren(el('small', '未找到任务或配置项'))
  }
  search.oninput = filter
  filter()
}

function plugins(data) {
  $('#context').textContent = data.manage
    ? '启停在下次启动生效，当前队列保持不变。'
    : '当前为只读。使用本机命令管理插件，或启动服务时加 --manage-plugins。'
  const cards = data.plugins.map((p) => {
    const card = box(null, 'plugin')
    const left = el('div', null, 'left')
    left.append(
      el('h2', p.name),
      el(
        'small',
        p.id + '  ·  v' + p.version + '  ·  API ' + p.api + '  ·  ' + (p.bundled ? '内置' : '本机安装'),
      ),
    )
    const loaded = data.loaded.includes(p.id)
    card.append(left, el('span', loaded ? '已加载' : '未加载', loaded ? 'busy' : 'sub'))
    if (!p.available) card.append(el('span', '未安装', 'sub'))
    else if (loaded !== p.enabled) card.append(el('span', p.enabled ? '待启用' : '待禁用', 'queued'))
    const action = p.enabled ? '禁用' : '启用'
    const b = button(
      action,
      async () => {
        const current = generation
        if (
          !(await confirmAction(
            action + ' · ' + p.name,
            '下次启动服务时生效。启用本机插件将以当前用户权限执行插件代码。',
          )) ||
          generation !== current
        )
          return
        b.disabled = true
        try {
          const result = await api('plugins', {
            id: p.id,
            action: p.enabled ? 'disable' : 'enable',
            revision: data.revision,
          })
          if (current === generation) plugins(result)
        } catch (e) {
          info(e.message, true)
          b.disabled = false
        }
      },
      'inline',
    )
    if (data.manage && (p.available || p.enabled)) card.append(b)
    return card
  })
  const guide = box('安装本机插件')
  guide.append(
    el('p', '仅安装你信任的本地代码。打开项目目录，在终端执行以下命令，安装后默认禁用。'),
    el('div', '.\\AutoScript.cmd plugins install "插件目录"', 'entry log'),
    el('div', '.\\AutoScript.cmd plugins enable 插件ID', 'log'),
  )
  body.replaceChildren(...cards, guide)
}
function status(data) {
  const phase = $('#phase')
  phase.hidden = false
  phase.className = 'phase ' + row.phase
  phase.textContent = phases[row.phase]
  $('#context').textContent = [
    row.name,
    data.demo ? '模拟演示' : data.observe ? '本机观测' : '本机托管',
    data.observe ? '' : '槽位 ' + data.used + '/' + data.slots,
    row.position ? '排队第 ' + row.position + ' 位' : row.task || row.detail,
  ]
    .filter(Boolean)
    .join('   ·   ')
}
async function load(message = '') {
  const current = ++generation
  clearTimeout(timer)
  drafts.clear()
  previous = ''
  route = location.hash
  info(message)
  window.scrollTo(0, 0)
  const [id, tab] = route.slice(1).split('/')
  view = tab || 'plugins'
  body.replaceChildren()
  $('#nav').replaceChildren()
  $('#native').hidden = $('#phase').hidden = $('#switch').hidden = true
  $('#title').textContent = '正在连接…'
  $('#context').textContent = ''
  $('#game').textContent = ''
  async function refresh() {
    try {
      const data = await api('overview')
      if (current !== generation) return
      if (session && data.session !== session) throw Error('服务已切换，请刷新页面')
      session = data.session
      if (view === 'plugins' && id === 'plugins') {
        $('#title').textContent = '插件管理'
        $('#game').textContent = 'AutoScript'
        const list = await api('plugins')
        if (current === generation) plugins(list)
        return
      }
      row = data.profiles.find((p) => p.id === id)
      if (!row || !Object.hasOwn(tabs, view)) throw Error('实例或页面不存在')
      if (!$('#nav').children.length) {
        const selector = $('#switch')
        selector.replaceChildren(...data.profiles.map((p) => new Option(p.name, p.id)))
        selector.value = id
        selector.hidden = false
        selector.onchange = () => {
          location.hash = selector.value + '/' + view
        }
        $('#game').textContent = data.games[row.game] + ' · ' + row.game.toUpperCase()
        $('#title').textContent = tabs[view]
        for (const [key, title] of Object.entries(tabs)) {
          const a = el('a', title)
          a.href = '#' + id + '/' + key
          a.toggleAttribute('aria-current', key === view)
          $('#nav').append(a)
        }
        if (data.native[row.game]) {
          $('#native').hidden = false
          $('#native').href = '/' + row.game + '/#/i/' + row.index + '/overview'
        }
      }
      status(data)
      const state = await api('instance/' + id + '/' + (view === 'settings' ? 'settings' : 'state'))
      if (current !== generation) return
      if (view === 'settings') {
        editor(state)
        return
      }
      const signature = JSON.stringify(state)
      if (signature !== previous) {
        if (view === 'overview') openOverview(state)
        else records(state)
        previous = signature
      }
      if ($('#notice').classList.contains('bad')) info()
    } catch (e) {
      if (current !== generation) return
      info(e.message, true)
      if (view === 'settings' || view === 'plugins') return
    }
    if (current === generation) timer = setTimeout(refresh, 2000)
  }
  await refresh()
}
window.onbeforeunload = (e) => {
  if (drafts.size || saving) {
    e.preventDefault()
    e.returnValue = ''
  }
}
window.onhashchange = () => {
  if (saving || (drafts.size && !window.confirm('有未保存的修改。确定放弃并切换？'))) {
    history.replaceState(null, '', route)
    $('#switch').value = row.id
    return
  }
  load()
}
load()
