const $ = (s) => document.querySelector(s)
let names = {}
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
const modes = { resident: '常驻', elastic: '弹性', queued: '轮换', observe: '观测' }
const time = (seconds) => new Date(seconds * 1000).toLocaleTimeString('zh-CN', { hour12: false })
const icon = (path) =>
  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="' +
  path +
  '"/></svg>'
const metrics = [
  ['槽位占用', 'M3 4h18v6H3zM3 14h18v6H3zM7 7h1M7 17h1'],
  ['排队中', 'M4 6h1M4 12h1M4 18h1M10 6h10M10 12h10M10 18h10'],
  ['休眠中', 'M21 13a9 9 0 1 1-10-10 8 8 0 0 0 10 10Z'],
  ['待处理', 'M12 3 2 21h20L12 3ZM12 10v4M12 17v.1'],
]
for (const [title, path] of metrics) {
  const div = document.createElement('div')
  div.className = 'stat'
  div.innerHTML = '<div class="line">' + icon(path) + title + '</div><b></b>'
  $('#stats').append(div)
}
$('.stat').insertAdjacentHTML('beforeend', '<div class="meter"><i></i></div>')
let filter = 'all',
  data,
  pending,
  sending = false,
  online = false
const list = new Map()
const theme = (dark) => {
  document.documentElement.toggleAttribute('data-dark', dark)
  try {
    localStorage.setItem('autoscript.theme', dark ? 'modern-dark' : 'modern-light')
  } catch {}
}
try {
  const choice = localStorage.getItem('autoscript.theme')
  theme(choice ? choice === 'modern-dark' : matchMedia('(prefers-color-scheme:dark)').matches)
} catch {}
$('#theme').onclick = () => theme(!document.documentElement.hasAttribute('data-dark'))
function filters(games) {
  if (JSON.stringify(games) === JSON.stringify(names)) return
  names = games
  if (!names[filter]) filter = 'all'
  const group = $('#filters')
  group.replaceChildren()
  for (const [id, name] of [['all', '全部'], ...Object.entries(names)]) {
    const tab = document.createElement('button')
    tab.dataset.filter = id
    tab.textContent = name
    tab.setAttribute('aria-pressed', String(id === filter))
    tab.onclick = () => {
      filter = id
      for (const t of group.children) t.setAttribute('aria-pressed', String(t === tab))
      render()
    }
    group.append(tab)
  }
}
function newRow(id) {
  const el = document.createElement('article')
  el.className = 'row'
  el.innerHTML =
    '<div class="identity"><img alt=""><div><strong></strong><small></small></div></div><span class="phase"></span><div><span class="policy"></span><small class="priority"></small></div><div class="detail"></div><div class="actions"><button></button><a></a></div>'
  el.querySelector('button').onclick = () => {
    const row = data.profiles.find((r) => r.id === id)
    if (!row || !online || !data.demo) return
    const pause = row.phase !== 'paused'
    pending = {
      session: data.session,
      id,
      action: pause ? 'pause' : 'resume',
      revision: row.revision,
      confirmed: true,
    }
    $('#question').textContent = (pause ? '暂停托管' : '加入队列') + ' · ' + row.name
    $('dialog').returnValue = 'cancel'
    $('dialog').showModal()
  }
  list.set(id, el)
  $('#instances').append(el)
  return el
}
function render() {
  const rows = data.profiles
  filters(data.games)
  $('#empty').textContent = rows.length
    ? '暂无匹配实例'
    : '暂无实例，请在插件管理中检查启用状态和安装情况。'
  $('#mode').textContent = data.observe ? '本机观测' : data.demo ? '模拟演示' : '本机托管'
  $('#stats').style.display = data.observe ? 'none' : 'grid'
  $('#node').textContent =
    data.node + '　·　' + rows.length + ' 个实例　·　' + new Set(rows.map((r) => r.game)).size + ' 款游戏'
  $('#note').textContent = data.demo
    ? '演示数据仅在本次服务中有效。进入实例可查看任务计划、记录与配置。'
    : '设备授权由主机管理。请在各游戏的实例页核对任务设置和运行状态。'
  if (data.observe) $('#note').textContent = '仅查看既有实例，不会启动或关闭游戏。'
  const values = [
    data.used + ' / ' + data.slots,
    rows.filter((r) => r.phase === 'queued').length,
    rows.filter((r) => r.phase === 'sleeping').length,
    rows.filter((r) => ['failed', 'blocked'].includes(r.phase)).length,
  ]
  document.querySelectorAll('.stat b').forEach((el, i) => (el.textContent = values[i]))
  $('.meter i').style.width = (data.used / data.slots) * 100 + '%'
  const allowed = new Set(rows.filter((r) => filter === 'all' || filter === r.game).map((r) => r.id))
  for (const [id, el] of list)
    if (!allowed.has(id)) {
      el.remove()
      list.delete(id)
    }
  $('#empty').hidden = allowed.size !== 0
  let last = null
  for (const r of rows) {
    if (!allowed.has(r.id)) continue
    const el = list.get(r.id) || newRow(r.id)
    const where = last ? last.nextElementSibling : $('#instances').firstElementChild
    if (where !== el) $('#instances').insertBefore(el, where)
    last = el
    const set = (sel, v) => {
      const target = el.querySelector(sel)
      if (target.textContent !== v) target.textContent = v
    }
    const img = el.querySelector('img')
    const iconUrl = data.native[r.game] ? '/' + r.game + '/mark.svg' : '/host.svg'
    if (!img.src.endsWith(iconUrl)) img.src = iconUrl
    set('strong', r.name)
    set('small', names[r.game] + ' · ' + r.game.toUpperCase())
    set('.phase', phases[r.phase])
    el.querySelector('.phase').className = 'phase ' + r.phase
    set('.policy', modes[r.mode])
    set('.priority', data.observe ? '未托管' : '优先级 ' + r.priority)
    const next = rows.find((other) => other.id === r.successor)
    set(
      '.detail',
      r.position
        ? '排队第 ' + r.position + ' 位'
        : r.wake_at
          ? time(r.wake_at) + ' 唤醒'
          : next
            ? '交接给 ' + next.name
            : r.task || r.detail || phases[r.phase],
    )
    const btn = el.querySelector('button')
    btn.hidden = !data.demo
    btn.disabled =
      !online || sending || data.closing || ['failed', 'blocked', 'draining'].includes(r.phase)
    set('button', r.phase === 'paused' ? '加入队列' : '暂停托管')
    set('a', '进入实例 →')
    el.querySelector('a').href = '/console.html#' + encodeURIComponent(r.id) + '/overview'
  }
}
function warn(msg) {
  $('#error').hidden = !msg
  $('#error').textContent = msg
}
async function refresh() {
  try {
    const resp = await fetch('/api/overview', {
      headers: { 'X-ALAS-Client': '1' },
      signal: AbortSignal.timeout(4000),
    })
    if (!resp.ok) throw Error()
    data = await resp.json()
    if (!online) warn('')
    online = true
    $('#connection').textContent = '本机已连接'
    $('#connection').className = 'up'
    $('#updated').textContent = '更新于 ' + time(Date.now() / 1000)
    if (data.closing) warn('节点已停止分配槽位，请核查本机服务。')
    render()
  } catch {
    online = false
    $('#connection').textContent = '连接中断'
    $('#connection').className = ''
    warn('等待本机服务重新连接，以下为最后一次状态。')
    document.querySelectorAll('.actions button').forEach((el) => (el.disabled = true))
  }
}
$('dialog').onclose = async () => {
  if ($('dialog').returnValue !== 'ok' || !pending || !online || sending) return
  const { session, ...body } = pending
  sending = true
  pending = null
  warn('')
  render()
  try {
    const resp = await fetch('/api/demo', {
      method: 'POST',
      headers: { 'X-ALAS-Client': '1', 'X-ALAS-Session': session, 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(5000),
    })
    if (!resp.ok) warn((await resp.json()).message)
  } catch {
    warn('未收到确认，请核对状态后再操作。')
  } finally {
    sending = false
    await refresh()
  }
}
async function loop() {
  await refresh()
  setTimeout(loop, 1000)
}
loop()
