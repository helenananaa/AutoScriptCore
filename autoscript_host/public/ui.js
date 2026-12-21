import { icons } from './icons.js'

export function icon(name) {
  const wrapper = el('span', null, 'icon')
  // Only the static Lucide library supplies markup. Plugin data stays in textContent.
  wrapper.innerHTML = Object.hasOwn(icons, name) ? icons[name] : icons.Activity
  return wrapper
}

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

export { $, el, button, box }
