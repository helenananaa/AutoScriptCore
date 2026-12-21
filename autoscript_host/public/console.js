import { $, el, button, box, icon } from './ui.js'
import { showPreview } from './workspace.js'
let noticeTimer
function info(text = '', bad = false) {
  clearTimeout(noticeTimer)
  if (text && !bad) noticeTimer = setTimeout(() => info(), 3600)
  const bar = $('#notice')
  bar.hidden = !text
  bar.textContent = text
  bar.classList.toggle('bad', bad)
}
const body = $('#body')
const drafts = new Map()
let session
function setSession(value) {
  session = value
}
async function api(path, command) {
  const headers = { 'X-ALAS-Client': '1' }
  if (command) Object.assign(headers, { 'X-ALAS-Session': session, 'Content-Type': 'application/json' })
  const response = await fetch('/api/' + path, {
    headers,
    method: command ? 'POST' : 'GET',
    signal: AbortSignal.timeout(path === 'preview' ? 60000 : 10000),
    body: command ? JSON.stringify({ ...command, confirmed: true }) : undefined,
  })
  const data = await response.json()
  if (!response.ok)
    throw Object.assign(Error(data.message || '操作失败，请重新载入'), { status: response.status })
  return data
}
function confirmAction(title, detail) {
  const dialog = $('#confirm')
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
function display(item, value) {
  if (typeof value === 'boolean') return value ? '开启' : '关闭'
  return item.options?.find(([key]) => key === value)?.[1] ?? String(value ?? '—')
}
function editor(doc, row, load, isActive, saveState, canPreview = false) {
  let saving = false
  if (!doc.panels.length) {
    body.replaceChildren(el('div', doc.note || '暂无配置', 'box'))
    return
  }
  const wrap = el('div', null, 'editor')
  const fields = el('div', null, 'fields')
  const savebar = box(null, 'savebar')
  const save = button('保存修改', () => submit(false), 'primary')
  const preview = button('试算草稿', () => submit(true), doc.writable ? 'secondary' : 'primary')
  const reset = button('重新载入', async () => {
    if (!drafts.size || (await confirmAction('放弃未保存的修改？', '将获取最新配置。'))) {
      if (isActive()) load()
    }
  })
  const note = el('small', doc.note)
  note.title = doc.note || ''
  const conflict = box(null, 'conflict')
  conflict.hidden = true
  savebar.append(note, reset)
  if (canPreview) savebar.append(preview)
  if (doc.writable || !canPreview) savebar.append(save)
  wrap.append(fields)
  body.replaceChildren(conflict, wrap, savebar)
  function count() {
    fields.inert = saving || !conflict.hidden
    save.disabled = saving || !doc.writable || !drafts.size || !conflict.hidden
    reset.disabled = saving
    save.textContent = doc.writable ? '保存修改 (' + drafts.size + ')' : '当前只读'
    preview.disabled = saving || !conflict.hidden
    preview.replaceChildren(icon('ChartColumnBig'), el('span', drafts.size ? '试算草稿' : '试算当前配置'))
    if (canPreview && !doc.writable)
      note.textContent = '仅供试算 · 不会保存' + (drafts.size ? ' · ' + drafts.size + ' 项修改' : '')
  }
  count()
  async function checkVersion() {
    const latest = await api('instance/' + row.id + '/settings')
    if (!isActive() || latest.revision === doc.revision) return
    const items = new Map(
      latest.panels.flatMap((p) => p.groups.flatMap((g) => g.items.map((i) => [i.path, i]))),
    )
    const compare = button(
      '对比修改',
      async () => {
        const rows = [...drafts.values()].map(({ title, item, value }) => {
          const now = items.get(item.path)
          return (
            title +
            ' · ' +
            item.title +
            '\n当前值　' +
            (now ? display(now, now.value) : '字段已移除') +
            '\n草稿值　' +
            display(item, value)
          )
        })
        if ((await confirmAction('放弃草稿并载入最新配置？', rows.join('\n\n'))) && isActive()) load()
      },
      'secondary',
    )
    conflict.replaceChildren(
      icon('CircleAlert'),
      el('span', '配置版本已变化。草稿已保留，请核对后重新载入。'),
    )
    if (drafts.size) conflict.append(compare)
    conflict.hidden = false
  }
  async function submit(trial) {
    if (saving || !conflict.hidden || (!trial && (!doc.writable || !drafts.size))) return
    const batch = [...drafts.values()]
    if (batch.length > 32) return info('一次最多处理 32 项修改', true)
    for (const { item, value } of batch) {
      if (
        item.type === 'integer' &&
        (!Number.isSafeInteger(value) || value < item.min || value > item.max)
      ) {
        info(item.title + ' 需要填写 ' + item.min + ' 到 ' + item.max + ' 的整数', true)
        return
      }
    }
    if (!trial) {
      const diff = batch
        .map(
          ({ title, item, value }) =>
            title + ' · ' + item.title + '    ' + display(item, item.value) + ' → ' + display(item, value),
        )
        .join('\n')
      if (!(await confirmAction('确认保存 · ' + row.name, diff)) || !isActive()) return
    }
    saving = true
    saveState(true)
    count()
    if (trial) preview.textContent = '正在试算…'
    info()
    try {
      const result = await api(trial ? 'preview' : 'settings', {
        id: row.id,
        revision: doc.revision,
        changes: batch.map(({ item, value }) => ({ path: item.path, value })),
      })
      if (!isActive()) return
      if (trial) return showPreview(result, row.name, batch.length)
      drafts.clear()
      saveState(false)
      saving = false
      await load(result.message)
    } catch (e) {
      if (!isActive()) return
      if (e.status === 409) await checkVersion().catch(() => {})
      if (isActive() && conflict.hidden) info(e.message + (drafts.size ? ' · 已保留草稿' : ''), true)
    } finally {
      if (isActive()) {
        saveState(false)
        saving = false
        count()
      }
    }
  }
  function show(panel) {
    fields.replaceChildren(el('h2', panel.title))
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
          (!doc.writable && !canPreview) ||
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
          label.classList.toggle('modified', drafts.has(item.path))
          input.oninput = () => {
            const value =
              item.type === 'checkbox'
                ? input.checked
                : item.type === 'integer'
                  ? input.valueAsNumber
                  : input.value
            if (value === item.value) drafts.delete(item.path)
            else drafts.set(item.path, { title: panel.title, item, value })
            label.classList.toggle('modified', drafts.has(item.path))
            count()
          }
          label.append(input)
        }
        card.append(label)
      }
      fields.append(card)
    }
  }
  return show
}

function plugins(data, isActive) {
  $('#context').textContent = data.cluster
    ? '插件由各执行节点在本机安装和授权。'
    : data.manage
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
        if (
          !(await confirmAction(
            action + ' · ' + p.name,
            '下次启动服务时生效。启用本机插件将以当前用户权限执行插件代码。',
          )) ||
          !isActive()
        )
          return
        b.disabled = true
        try {
          const result = await api('plugins', {
            id: p.id,
            action: p.enabled ? 'disable' : 'enable',
            revision: data.revision,
          })
          if (isActive()) plugins(result, isActive)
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
  if (data.cluster) {
    body.replaceChildren(...cards)
    return
  }
  const guide = box('安装本机插件')
  guide.append(
    el('p', '仅安装你信任的本地代码。打开项目目录，在终端执行以下命令，安装后默认禁用。'),
    el('div', '.\\AutoScript.cmd plugins install "插件目录"', 'entry log'),
    el('div', '.\\AutoScript.cmd plugins enable 插件ID', 'log'),
  )
  body.replaceChildren(...cards, guide)
}

export { $, api, button, box, confirmAction, drafts, editor, el, info, plugins, setSession }
