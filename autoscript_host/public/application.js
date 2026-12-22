import { api, confirmAction, el } from './console.js'

// The port belongs to one mounted document, not to the selected game globally.
export function mountApplication(body, row, go) {
  const { id, app } = row
  const frame = document.createElement('iframe')
  frame.title = row.name + ' · 游戏应用'
  frame.sandbox = 'allow-scripts'
  frame.className = 'app-frame'
  frame.src = '/_apps/' + encodeURIComponent(id) + '/' + app.revision
  let port, current, context, closed = false, busy = false
  let computing = 0, tail = Promise.resolve()
  function fallback() {
    if (closed || port) return
    const link = el('button', '返回公共总览')
    link.onclick = () => go('overview')
    body.replaceChildren(el('p', '无法打开游戏应用。请核对主控和执行端的应用包及启用状态。'), link)
    dispose()
  }
  const timeout = setTimeout(fallback, 8000)
  async function dispatch(op, payload) {
    if (op === 'settings' || op === 'workspace') return api('instance/' + id + '/' + op)
    if (op === 'navigate' && ['overview', 'settings', 'queue', 'logs', 'history'].includes(payload)) {
      setTimeout(() => { if (!closed) go(payload, id) }, 0)
      return true
    }
    if (!current.available) throw Error('当前应用只读')
    if (op === 'compute')
      return api('compute', { id, revision: app.binding || app.revision, request: payload })
    if (op === 'preview' || op === 'save') {
      const { revision, changes } = payload
      if (op === 'save') {
        if (!Array.isArray(changes) || JSON.stringify(changes).length > 16384)
          throw Error('配置请求无效')
        const ok = await confirmAction('保存 ' + row.name + ' 的配置？', JSON.stringify(changes, null, 2))
        if (!ok || closed || !current.available) throw Error('已取消保存')
      }
      return api(op === 'save' ? 'settings' : 'preview', { id, revision, changes })
    }
    throw Error('未知应用操作')
  }
  function connect(event) {
    if (closed || port || event.source !== frame.contentWindow || event.origin !== 'null' ||
        event.data !== 'autoscript:v3' || event.ports.length !== 1) return
    clearTimeout(timeout)
    port = event.ports[0]
    port.onmessage = async ({ data }) => {
      if (closed || !Number.isSafeInteger(data?.id)) return
      const id = data.id
      if (busy || (computing && data.op !== 'compute')) return port.postMessage({ id, error: '请等待前一个请求完成' })
      if (data.op === 'compute') {
        if (computing >= 16) return port.postMessage({ id, error: '应用请求过多' })
        computing++
        // A Node accepts one wire command at a time. Serialize acknowledgements, not computations.
        tail = tail.then(async () => {
          try {
            if (closed) return
            const value = await dispatch('compute', data.payload)
            if (!closed) port.postMessage({ id, value })
          } catch (e) {
            if (!closed) port.postMessage({ id, error: e.message })
          } finally {
            computing--
          }
        })
        return
      }
      busy = true
      try {
        const value = await dispatch(data.op, data.payload)
        if (!closed) port.postMessage({ id, value })
      } catch (e) {
        if (!closed) port.postMessage({ id, error: e.message })
      } finally {
        busy = false
      }
    }
    if (current) port.postMessage({ context: current })
  }
  function update(profile, data, snapshot) {
    current = {
      id, game: profile.game, name: profile.name, node: profile.node_id || data.node,
      theme: document.documentElement.dataset.theme, phase: profile.phase, snapshot,
      simulation: data.demo || !!profile.simulation, methods: app.methods,
      available: !data.observe && !data.closing && (!data.cluster ||
        (profile.online && profile.ownership === '已分配' &&
          !data.nodes.find((n) => n.id === profile.node_id)?.maintenance)),
    }
    const stamp = JSON.stringify(current)
    if (stamp !== context) port?.postMessage({ context: current })
    context = stamp
  }
  function dispose() {
    closed = true
    clearTimeout(timeout)
    window.removeEventListener('message', connect)
    port?.close()
    document.body.classList.remove('app-full', 'app-menu')
  }
  window.addEventListener('message', connect)
  document.body.classList.toggle('app-full', app.mode === 'custom')
  body.replaceChildren(frame)
  return { binding: app.binding || app.revision, update, dispose }
}
