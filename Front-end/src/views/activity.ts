/**
 * 左侧活动栏：最窄的一列图标，切换第二栏显示哪个面板。
 *
 * 和 VS Code 的活动栏一个意思——图标竖排，选中态高亮，点一下切面板。
 */
import { icon, type IconName } from '../ui/icon'

export type PanelId = 'sessions' | 'skills'

export interface ActivityItem {
  id: PanelId
  label: string
  icon: IconName
}

export const ACTIVITIES: ActivityItem[] = [
  { id: 'sessions', label: '会话', icon: 'chat' },
  { id: 'skills', label: '技能', icon: 'sparkle' },
]

export interface ActivityOptions {
  active: PanelId
  /** 会话面板的未读数（可选） */
  badge?: Partial<Record<PanelId, number>>
  onSelect(id: PanelId): void
}

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K, cls?: string, text?: string,
): HTMLElementTagNameMap[K] {
  const n = document.createElement(tag)
  if (cls) n.className = cls
  if (text !== undefined) n.textContent = text
  return n
}

export function renderActivity(opts: ActivityOptions): HTMLElement {
  const bar = el('nav', 'activity')

  for (const item of ACTIVITIES) {
    const btn = el('button', item.id === opts.active ? 'act-btn active' : 'act-btn')
    btn.title = item.label
    btn.dataset.panel = item.id
    btn.append(icon(item.icon, { size: 16 }))
    btn.append(el('span', 'act-label', item.label))

    const count = opts.badge?.[item.id]
    if (count && count > 0) {
      btn.append(el('span', 'act-badge', String(count)))
    }

    btn.addEventListener('click', () => opts.onSelect(item.id))
    bar.append(btn)
  }

  return bar
}
