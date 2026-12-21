// Render only the validated SDK vocabulary. Never interpret plugin strings as markup.
import { el, button, box, icon } from './ui.js'

const tones = ['blue', 'green', 'gold', 'violet', 'earth', 'orange']
const labels = { stale: '数据已过期', unavailable: '暂无数据' }
const kinds = { grid: 'LayoutGrid', table: 'List', timeline: 'FileClock', facts: 'ChartColumnBig' }
const stamp = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'medium', hour12: false })

function scalar(value) {
  if (value == null) return '—'
  if (typeof value === 'boolean') return value ? '是' : '否'
  return String(value)
}

export function metricCard(resource, index, overview = false) {
  const { label, value, unit, status, hint } = resource
  const card = el('section', null, 'metric')
  card.dataset.tone = resource.tone || tones[index % tones.length]
  card.dataset.status = status || 'ok'
  const head = el('div', null, 'line')
  const name = el('span', label)
  name.title = label
  head.append(name)
  if (resource.icon && (resource.icon !== 'Activity' || overview === true)) head.append(icon(resource.icon))
  const display = el('strong', scalar(value))
  if (display.textContent.length > 14) display.classList.add('long-value')
  if (
    typeof value === 'string' &&
    /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:Z|[+-]\d{2}:\d{2})$/.test(value)
  ) {
    display.textContent = value.slice(0, 19).replace('T', ' ')
  }
  if (value != null && unit) display.append(el('span', unit, 'unit'))
  display.title = scalar(value) + (unit ? ' ' + unit : '')
  const note = el('small', [labels[status], hint].filter(Boolean).join(' · '))
  note.title = note.textContent
  card.append(head, display)
  if (hint || (status && status !== 'ok')) card.append(note)
  return card
}

function renderTable(card, component) {
  const frame = el('div', null, 'data-frame')
  const table = el('table')
  table.setAttribute('aria-label', component.title)
  const header = table.createTHead().insertRow()
  for (const col of component.columns) {
    const th = el('th', col.label)
    th.scope = 'col'
    header.append(th)
  }
  const body = table.createTBody()
  frame.append(table)
  const footer = el('div', null, 'page-controls')
  const count = el('small')
  const size = 40
  const previous = button('上一页', () => {
    offset -= size
    paint()
  })
  const next = button('下一页', () => {
    offset += size
    paint()
  })
  const query = el('input')
  query.type = 'search'
  query.placeholder = '搜索表格…'
  query.setAttribute('aria-label', '搜索' + component.title)
  const heading = card.querySelector('h2')
  heading.append(query)
  let rows = [],
    offset = 0
  function paint() {
    const term = query.value.trim().toLowerCase()
    const matches = term
      ? rows.filter((row) => Object.values(row).some((v) => scalar(v).toLowerCase().includes(term)))
      : rows
    offset = Math.max(0, Math.min(offset, Math.floor((matches.length - 1) / size) * size))
    body.replaceChildren()
    for (const row of matches.slice(offset, offset + size)) {
      const tr = body.insertRow()
      for (const col of component.columns) {
        const value = row[col.id]
        const cell = tr.insertCell()
        cell.textContent = scalar(value)
        if (typeof value === 'number') cell.className = 'numeric'
      }
    }
    if (!matches.length) {
      const cell = body.insertRow().insertCell()
      cell.colSpan = component.columns.length
      cell.className = 'no-data'
      cell.textContent = term ? '没有匹配的内容' : '暂无记录'
    }
    previous.disabled = !offset
    next.disabled = offset + size >= matches.length
    count.textContent = offset + 1 + '–' + Math.min(offset + size, matches.length) + ' / ' + matches.length
    footer.hidden = matches.length <= size
  }
  query.oninput = () => {
    offset = 0
    paint()
  }
  footer.append(count, previous, next)
  card.append(frame, footer)
  return (value) => {
    rows = value.rows
    query.hidden = rows.length < 8 && !query.value && document.activeElement !== query
    paint()
  }
}

function content(component) {
  if (component.kind === 'facts') {
    const group = el('div', null, 'fact-list')
    group.append(...component.items.map((item, index) => metricCard(item, index)))
    return group
  }
  if (component.kind === 'grid') {
    const frame = el('div', null, 'data-frame')
    const grid = el('div', null, 'cell-grid')
    grid.style.setProperty('--cols', component.columns)
    for (const cell of component.cells) {
      const item = el('div', null, 'cell')
      item.dataset.tone = cell.tone
      item.append(el('strong', cell.label))
      if (cell.detail) item.append(el('small', cell.detail))
      grid.append(item)
    }
    frame.append(grid)
    return grid.childElementCount ? frame : el('small', '暂无数据')
  }
  const events = el('ol', null, 'events')
  for (const event of component.events) {
    const entry = el('li')
    const date = new Date(event.at * 1000)
    const time = el('time', stamp.format(date))
    time.dateTime = date.toISOString()
    entry.dataset.tone = event.tone
    entry.append(time, el('span', event.text))
    events.append(entry)
  }
  return events.childElementCount ? events : el('small', '暂无运行记录')
}

// Keep filters, page position and focus on periodic refreshes of a live snapshot.
export function pageRenderer(parent) {
  const note = el('div', null, 'page-note')
  const sections = el('div', null, 'components')
  parent.replaceChildren(note, sections)
  const parts = new Map()
  let previous
  return (page) => {
    const signature = JSON.stringify(page)
    if (previous === signature) return
    previous = signature
    note.dataset.status = page.status
    note.textContent = [labels[page.status], page.hint].filter(Boolean).join(' · ')
    note.hidden = !note.textContent
    if (!note.hidden) note.prepend(icon(page.status === 'ok' ? 'CircleCheck' : 'CircleAlert'))
    const live = new Set(page.components.map((c) => c.id))
    for (const [key, part] of parts) {
      if (!live.has(key)) {
        part.card.remove()
        parts.delete(key)
      }
    }
    let single = null
    page.components.forEach((c, i) => {
      const key = JSON.stringify([c.kind, c.title, c.columns])
      let part = parts.get(c.id)
      if (part?.key !== key) {
        part?.card.remove()
        const card = box('', 'component ' + c.kind)
        const heading = el('h2')
        heading.append(icon(kinds[c.kind]), el('span', c.title))
        card.append(heading)
        const update =
          c.kind === 'table'
            ? renderTable(card, c)
            : (value) => {
                const old = card.lastChild
                const scroll = old.scrollLeft
                if (old !== heading) old.remove()
                const child = content(value)
                card.append(child)
                child.scrollLeft = scroll
              }
        part = { card, key, update }
        parts.set(c.id, part)
      }
      const wide = c.kind === 'facts' || c.kind === 'grid' || (c.kind === 'table' && c.columns.length >= 4)
      part.card.classList.toggle('wide', wide)
      if (wide || single) {
        if (wide && single) single.classList.add('wide')
        single = null
      } else single = part.card
      if (sections.children[i] !== part.card) sections.insertBefore(part.card, sections.children[i] || null)
      const sig = JSON.stringify(c)
      if (part.sig !== sig) {
        part.update(c)
        part.sig = sig
      }
    })
    if (single) single.classList.add('wide')
  }
}

export function showPreview(page, name, count) {
  const dialog = el('dialog', null, 'preview')
  dialog.setAttribute('aria-labelledby', 'preview-title')
  const header = el('div', null, 'preview-title')
  const title = el('h2', page.title)
  title.id = 'preview-title'
  title.prepend(icon(page.icon))
  const close = button('关闭试算', () => dialog.close(), 'secondary')
  close.prepend(icon('X'))
  header.append(title, close)
  const area = el('div', null, 'preview-content')
  pageRenderer(area)(page)
  dialog.append(
    header,
    el('small', name + ' · ' + (count ? count + ' 项草稿' : '当前配置') + ' · 仅试算，未保存'),
    area,
  )
  dialog.onclose = () => dialog.remove()
  document.body.append(dialog)
  dialog.showModal()
}
