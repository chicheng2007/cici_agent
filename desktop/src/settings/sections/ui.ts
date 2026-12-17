/** 分区：界面（默认视图 / 启动时收起会话栏）。 */
import type { Settings, ViewMode } from '../store'
import type { Section, SectionDeps } from './types'

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K, cls?: string, text?: string,
): HTMLElementTagNameMap[K] {
  const n = document.createElement(tag)
  if (cls) n.className = cls
  if (text !== undefined) n.textContent = text
  return n
}

export function uiSection(deps: SectionDeps): Section {
  const draft = deps.draft as Settings

  const root = el('section', 'set-card')
  root.append(el('h3', 'set-title', '界面'))

  const viewRow = el('div', 'set-row')
  viewRow.append(el('span', 'set-label', '默认视图'))
  const select = el('select')
  for (const [v, label] of [['bubbles', '气泡'], ['trajectory', '轨迹']] as const) {
    const o = el('option', '', label)
    o.value = v
    o.selected = draft.viewMode === v
    select.append(o)
  }
  viewRow.append(select)
  root.append(viewRow)

  const collapseRow = el('label', 'set-row set-check')
  const box = document.createElement('input')
  box.type = 'checkbox'
  box.checked = draft.sidebarCollapsed
  collapseRow.append(box, el('span', 'set-label', '启动时收起会话栏'))
  root.append(collapseRow)

  return {
    title: '界面',
    el: root,
    commit(d) {
      const s = d as Settings
      s.viewMode = (select.value === 'trajectory' ? 'trajectory' : 'bubbles') as ViewMode
      s.sidebarCollapsed = box.checked
    },
  }
}
