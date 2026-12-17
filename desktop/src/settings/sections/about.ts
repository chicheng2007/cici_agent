/** 分区：关于（只读）。 */
import type { Section } from './types'

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K, cls?: string, text?: string,
): HTMLElementTagNameMap[K] {
  const n = document.createElement(tag)
  if (cls) n.className = cls
  if (text !== undefined) n.textContent = text
  return n
}

export function aboutSection(version: string): Section {
  const root = el('section', 'set-card')
  root.append(el('h3', 'set-title', '关于'))
  root.append(el('p', 'set-hint', 'Cici Desktop v' + version))
  root.append(el('p', 'set-hint', '会话记录来自所选根目录下的 runs/。'))

  return {
    title: '关于',
    el: root,
    commit() { /* 只读 */ },
  }
}
