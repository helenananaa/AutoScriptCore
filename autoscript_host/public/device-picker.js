import { $, button, el, icon } from './ui.js'

// The browser supplies the top layer and outside-click dismissal. Options stay in
// the document so they share AP's palette, focus styles and type scale.
export function devicePicker(
  onSelect,
  triggerId = '#device',
  listId = '#devices',
  symbol = 'Smartphone',
  all = true,
) {
  const trigger = $(triggerId)
  const list = $(listId)
  const caption = el('span')
  trigger.append(icon(symbol), caption, icon('ChevronDown'))
  let selected = 0
  const open = () => list.matches(':popover-open')
  function position() {
    const rect = trigger.getBoundingClientRect()
    const top = rect.bottom + 6
    list.style.minWidth = Math.min(rect.width, innerWidth - 24) + 'px'
    list.style.maxHeight = Math.min(368, Math.max(80, innerHeight - top - 12)) + 'px'
    list.style.top = top + 'px'
    list.style.left = Math.max(12, Math.min(rect.left, innerWidth - list.offsetWidth - 12)) + 'px'
  }
  function focus(index) {
    const target = list.children[index]
    if (!target) return
    target.focus({ preventScroll: true })
    target.scrollIntoView({ block: 'nearest' })
  }
  list.addEventListener('beforetoggle', (event) => {
    const showing = event.newState === 'open'
    trigger.setAttribute('aria-expanded', String(showing))
    if (showing) {
      requestAnimationFrame(() => {
        if (open()) {
          position()
          focus(selected)
        }
      })
    }
  })
  window.addEventListener('resize', () => {
    if (open()) position()
  })
  trigger.onkeydown = (event) => {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      if (!open()) list.showPopover()
      else focus(selected)
    }
  }
  list.onkeydown = (event) => {
    const i = [...list.children].indexOf(event.target)
    const n = list.children.length
    if (event.key === 'Escape' || event.key === 'Tab') {
      if (event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
      }
      list.hidePopover()
      trigger.focus({ preventScroll: true })
      return
    }
    const move = { Home: 0, End: n - 1, ArrowUp: (i + n - 1) % n, ArrowDown: (i + 1) % n }
    if (Object.hasOwn(move, event.key)) {
      event.preventDefault()
      focus(move[event.key])
    }
  }
  return (devices, current) => {
    if (open()) list.hidePopover()
    const options = [...new Set(Object.values(devices))]
    if (all) options.unshift('')
    selected = Math.max(0, options.indexOf(current))
    trigger.disabled = options.length <= (all ? 1 : 0)
    caption.textContent = current || (all ? '全部设备' : '暂无节点')
    trigger.title = caption.textContent
    list.replaceChildren(
      ...options.map((value, index) => {
        const option = button('', () => {
          list.hidePopover()
          trigger.focus({ preventScroll: true })
          if (value !== current) onSelect(value)
        })
        option.setAttribute('role', 'option')
        option.tabIndex = -1
        option.setAttribute('aria-selected', String(index === selected))
        option.append(icon(value ? symbol : 'MonitorSmartphone'), el('span', value || '全部设备'))
        if (index === selected) option.append(icon('Check'))
        return option
      }),
    )
  }
}
