//! 单条会话行：标题、时间、状态点、更多按钮。

import type { RunSummary } from '../../core/types'
import { el } from '../../ui/dom'
import { icon } from '../../ui/icon'
import { openMenu } from './menu'
import type { SidebarOptions } from './types'

const pad = (n: number): string => String(n).padStart(2, '0')

/** 会话时间：兼容 20261209-183000 与 desktop-<unix秒> 两种 run id。 */
export function fmtTime(id: string): string {
  const m = /(\d{8})-(\d{6})/.exec(id)
  if (m && m[1] && m[2]) {
    const d = m[1]
    const t = m[2]
    return d.slice(4, 6) + '-' + d.slice(6, 8) + ' ' + t.slice(0, 2) + ':' + t.slice(2, 4)
  }
  const ts = /(?:^|-)(\d{10})$/.exec(id)
  if (ts && ts[1]) {
    const d = new Date(Number(ts[1]) * 1000)
    return pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes())
  }
  return ''
}

export function renderSession(r: RunSummary, opts: SidebarOptions): HTMLElement {
  let cls = 'session'
  if (r.id === opts.selected) cls += ' selected'
  if (r.id === opts.activeRun) cls += ' active'
  const item = el('div', cls)
  item.dataset.run = r.id

  const line1 = el('div', 'session-title')
  if (r.id === opts.activeRun) line1.append(icon('status-online', { size: 11 }))
  line1.append(el('span', 'session-name', r.title))

  const more = el('button', 'session-more')
  more.append(icon('more-horizontal', { size: 14 }))
  more.title = '更多操作'
  more.addEventListener('click', (ev) => {
    ev.stopPropagation()
    openMenu(more, r, opts)
  })
  line1.append(more)

  const line2 = el('div', 'session-meta')
  if (r.id === opts.activeRun) {
    line2.append(el('span', 'dot live', '●'))
  } else {
    line2.append(el('span', r.ok ? 'dot ok' : 'dot err', '●'))
  }
  if (r.subtitle) line2.append(el('span', 'session-sub', r.subtitle))
  const t = fmtTime(r.id)
  if (t) line2.append(el('span', 'session-time', t))

  item.append(line1, line2)
  item.title = r.id + '\n' + r.subtitle
  item.addEventListener('click', () => opts.onSelect(r))
  return item
}
