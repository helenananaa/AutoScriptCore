import { $, button, el, box, icon } from './ui.js'
import { api, confirmAction, info } from './console.js'
import { devicePicker } from './device-picker.js'

const date = (at) => (at ? new Date(at * 1000).toLocaleString('zh-CN', { hour12: false }) : '尚未连接')
const memory = (n) => (n == null ? '—' : (n / 2 ** 30).toFixed(1) + ' GB')
const ops = { pause: '暂停', resume: '入队', settings: '保存配置', preview: '试算' }
const results = { done: '已完成', pending: '等待回执', uncertain: '待核实', error: '已拒绝' }

export function clusterScope(select) {
  const picker = devicePicker(select, '#cluster-node', '#cluster-options', 'Server', false)
  let last
  return (data, row) => {
    if (!data.cluster) return
    $('#node').hidden = true
    $('#cluster-node').hidden = false
    const names = Object.fromEntries(
      data.nodes.filter((n) => data.profiles.some((p) => p.node_id === n.id)).map((n) => [n.id, n.id]),
    )
    const key = JSON.stringify([names, row?.node_id])
    if (last !== key) {
      picker(names, row?.node_id)
      last = key
    }
    const node = data.nodes.find((n) => n.id === row?.node_id)
    const bar = $('#connection')
    const paused = row?.pending.includes('pause')
    bar.hidden =
      !node || (!paused && !row.fault && node.online && !node.maintenance && row.ownership === '已分配')
    if (node)
      bar.textContent = [
        !node.online ? '离线快照 · ' + date(node.seen) : '',
        node.maintenance ? '本地维护暂停' : '',
        row.fault ? '插件快照读取失败' : '',
        paused ? '暂停待确认，任务可能仍在执行' : '',
        row.ownership === '已分配' ? '' : row.ownership + ' · 归属 ' + row.owner,
      ]
        .filter(Boolean)
        .join('　')
  }
}

async function history(node) {
  const dialog = el('dialog', null, 'preview')
  const top = el('div', null, 'preview-title')
  top.append(
    el('h2', node.id + ' · 节点事件'),
    button('关闭', () => dialog.close(), 'secondary'),
  )
  const area = el('div', null, 'preview-content')
  const list = box('最近事件')
  dialog.append(top, area)
  area.append(list)
  dialog.onclose = () => dialog.remove()
  document.body.append(dialog)
  dialog.showModal()
  try {
    const data = await api('events/' + node.id + '?after=' + Math.max(0, node.events - 100))
    if (node.gap) list.append(el('small', '日志有缺口，恢复位置 #' + node.gap))
    for (const event of data.events.reverse())
      list.append(el('div', date(event.at) + ' · ' + event.instance + '　' + event.text, 'entry'))
    if (!data.events.length) list.append(el('small', '暂无事件'))
  } catch (e) {
    list.append(el('small', e.message))
  }
}

export function fleet(data, activate) {
  const root = el('div', null, 'node-list')
  for (const node of data.nodes) {
    const card = box(null, 'node-card')
    const top = el('div', null, 'line')
    const name = el('h2', node.id)
    name.prepend(icon('Server'))
    top.append(
      name,
      el(
        'small',
        node.revoked ? '已撤销' : !node.online ? '已失联' : node.maintenance ? '维护中' : '在线',
        node.online ? 'busy' : 'failed',
      ),
    )
    card.append(top, el('small', '上次同步　' + date(node.seen)))
    const metrics = node.metrics
    const facts = el('div', null, 'node-metrics')
    for (const [label, value] of [
      ['槽位', node.used + ' / ' + node.slots],
      ['CPU', metrics.cpu == null ? '—' : metrics.cpu + '%'],
      ['可用内存', memory(metrics.memory_free)],
      ['可用磁盘', memory(metrics.disk_free)],
    ]) {
      const item = el('div')
      item.append(el('small', label), el('strong', value))
      facts.append(item)
    }
    const links = el('div', null, 'line')
    links.append(
      el('small', node.games.map((g) => data.games[g] + ' · v' + (node.plugin_api || data.plugin_api)[g]).join('　')),
      button('事件记录', () => history(node), 'secondary'),
    )
    card.append(facts, links)
    for (const row of data.profiles.filter((r) => r.node_id === node.id)) {
      const entry = el('div', null, 'node-account')
      const open = button(row.name, () => activate(row.id))
      open.append(icon('ChevronRight'))
      const sync = row.fault
        ? '快照异常'
        : !row.online
          ? '离线快照'
          : row.pending.includes('settings')
            ? '配置待确认'
            : row.config_version
              ? '配置已同步'
              : '仅观测'
      const status = el(
        'small',
        row.pending.includes('pause') ? '暂停待确认' : row.ownership + ' · ' + sync,
      )
      status.title =
        '分配版本 ' + row.epoch + ' · 插件 ' + row.plugin_version + ' · 配置 ' + (row.config_version || '—')
      entry.append(open, status)
      for (const dest of row.targets)
        entry.append(
          button(
            '迁移到 ' + dest.split('.')[0],
            async () => {
              if (
                !(await confirmAction(
                  '确认迁移 · ' + row.name,
                  row.id + ' → ' + dest + '。先停止并核验源会话。目标使用本机配置，接收后保持暂停。',
                ))
              )
                return
              try {
                info(
                  (await api('move', { source: row.id, target: dest, epoch: String(row.epoch) })).message,
                )
              } catch (e) {
                info(e.message, true)
              }
            },
            'secondary',
          ),
        )
      card.append(entry)
    }
    root.append(card)
  }
  if (!data.nodes.length) root.append(box('尚未配对节点，请先在主控上使用 pair 注册公开证书'))
  if (data.operations.length || data.migrations.length) {
    const events = box('操作记录', 'operation-log')
    const list = [
      ...data.operations.map((c) => [c.created, c.instance + '　' + ops[c.op] + ' · ' + results[c.status]]),
      ...data.migrations.map((m) => [m.at, '迁移完成　' + m.source + ' → ' + m.target]),
    ]
    for (const [at, text] of list.sort((a, b) => b[0] - a[0]).slice(0, 12))
      events.append(el('div', date(at) + '　' + text, 'entry'))
    root.append(events)
  }
  return root
}
