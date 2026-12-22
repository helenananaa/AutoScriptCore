// Injected into the opaque application frame before any package code.
;(() => {
  if (parent === window) return
  const { port1, port2 } = new MessageChannel()
  const waiting = new Map()
  const listeners = new Set()
  let sequence = 0
  let current
  let resolve
  const ready = new Promise((done) => (resolve = done))
  port1.onmessage = ({ data }) => {
    if (data.context) {
      current = data.context
      document.documentElement.dataset.theme = current.theme
      resolve(current)
      for (const listener of listeners) listener(current)
      return
    }
    const call = waiting.get(data.id)
    if (!call) return
    waiting.delete(data.id)
    clearTimeout(call.timer)
    if (data.error) call.reject(Error(data.error))
    else call.resolve(data.value)
  }
  async function request(op, payload) {
    await ready
    const id = ++sequence
    return new Promise((resolve, reject) => {
      port1.postMessage({ id, op, payload })
      const timer = setTimeout(() => {
        waiting.delete(id)
        reject(Error('应用请求超时，请核实状态'))
      }, 65000)
      waiting.set(id, { resolve, reject, timer })
    })
  }
  function element(tag, text, cls) {
    const node = document.createElement(tag)
    node.className = cls
    node.textContent = text
    return node
  }
  async function compute(payload) {
    const task = await request('compute', payload)
    // Existing 3.0 clients poll while state is running.
    return task.state === 'queued' ? { ...task, state: 'running', queued: true } : task
  }
  window.AutoScript = Object.freeze({
    version: '3.1.0',
    ready,
    get context() { return current },
    subscribe(listener) {
      listeners.add(listener)
      if (current) listener(current)
      return () => listeners.delete(listener)
    },
    settings: () => request('settings'),
    workspace: () => request('workspace'),
    navigate: (view) => request('navigate', view),
    preview: (revision, changes) => request('preview', { revision, changes }),
    save: (revision, changes) => request('save', { revision, changes }),
    start: (method, params = {}) => compute({ op: 'start', method, params }),
    poll: (job) => compute({ op: 'poll', job }),
    cancel: (job) => compute({ op: 'cancel', job }),
    ui: Object.freeze({
      button(label, click) {
        const node = element('button', label, 'asc-button')
        node.type = 'button'
        node.onclick = click
        return node
      },
      card(title, ...children) {
        const node = element('section', '', 'asc-card')
        node.append(element('h2', title, 'asc-title'), ...children)
        return node
      },
      metric(label, value) {
        const node = element('div', label, 'asc-metric')
        node.append(element('strong', value, 'asc-value'))
        return node
      },
    }),
  })
  parent.postMessage('autoscript:v3', location.origin, [port2])
})()
