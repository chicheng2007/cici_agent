//! 左栏：侧栏骨架 + 分组渲染。逐条会话在 row.ts，菜单在 menu.ts。

import { hasRuntime, listRuns, MOCK_RUNS } from '../../core/ipc'
import type { RunSummary } from '../../core/types'
import { el } from '../../ui/dom'
import { icon } from '../../ui/icon'
import { UNGROUPED, groupColor, groupRuns } from './groups'
import { errText, openGroupMenu } from './menu'
import { renderSession } from './row'
import type { SidebarOptions } from './types'

export type { SidebarOptions, GroupSpec } from './types'
export { groupRuns, groupColor, groupLabel } from './groups'

/** 折叠的组（内存态，重载后恢复展开） */
const collapsed = new Set<string>()

export async function renderSidebar(opts: SidebarOptions): Promise<HTMLElement> {
  const aside = el('aside', opts.collapsed ? 'sidebar collapsed' : 'sidebar')

  // 收起后只留一个展开按钮
  const rail = el('button', 'sidebar-rail')
  rail.title = '展开会话列表'
  rail.append(icon('chevrons-right', { size: 14 }))
  rail.addEventListener('click', () => opts.onToggleCollapse())
  aside.append(rail)

  const head = el('div', 'sidebar-head')
  head.append(el('span', 'sidebar-title', '会话'))
  const collapseBtn = el('button', 'sidebar-collapse')
  collapseBtn.title = '收起会话列表'
  collapseBtn.append(icon('chevrons-left', { size: 14 }))
  collapseBtn.addEventListener('click', () => opts.onToggleCollapse())
  const newGroupBtn = el('button', 'sidebar-new')
  newGroupBtn.title = '新建分组'
  newGroupBtn.append(icon('folder-plus', { size: 14 }))
  newGroupBtn.addEventListener('click', () => opts.onNewGroup())

  const newBtn = el('button', 'sidebar-new')
  newBtn.title = '新建对话'
  newBtn.append(icon('plus', { size: 14 }))
  newBtn.addEventListener('click', () => opts.onNew())
  head.append(collapseBtn, newGroupBtn, newBtn)
  aside.append(head)

  const list = el('div', 'sidebar-list')
  aside.append(list)

  let runs: RunSummary[] = []
  let loadError = ''
  if (hasRuntime()) {
    try {
      runs = await listRuns(opts.engine, opts.root)
    } catch (e) {
      // 读不到 runs 也要把分组画出来，否则「新建分组」看起来像没生效
      loadError = errText(e)
    }
  } else {
    runs = MOCK_RUNS
  }

  // 运行中的会话：summary.json 要跑完才落盘，这里先补一条占位
  // （否则"刚发消息的会话"在左栏看不见）
  if (opts.activeRun && !runs.some((r) => r.id === opts.activeRun)) {
    runs = [{
      id: opts.activeRun,
      model: '—',
      ok: false,
      reason: 'running',
      steps: 0,
      elapsedS: 0,
      cost: 0,
      cacheHitRate: 0,
      title: opts.activeTitle?.trim() || '新会话',
      subtitle: '正在运行',
      suspicious: false,
      answer: null,
      error: null,
      raw: {},
    }, ...runs]
  }

  if (loadError) {
    list.append(el('div', 'hint', '读取会话失败：' + loadError))
  }

  const groups = groupRuns(runs, opts.groups, opts.assignments)
  if (groups.length === 0) {
    list.append(el('div', 'hint', '还没有会话。点右上角 + 开始。'))
    return aside
  }

  for (const group of groups) {
    const isCollapsed = collapsed.has(group.key)

    const color = groupColor(group.key)
    const header = el('div', 'group-head')
    header.style.setProperty('--group-color', color)
    const caret = el('span', 'group-caret')
    caret.append(icon(isCollapsed ? 'chevron-right' : 'chevron-down', { size: 12 }))
    header.append(
      el('span', 'group-bar'),
      caret,
      el('span', 'group-label', group.label),
      el('span', 'group-count', String(group.items.length)),
    )
    header.title = group.custom
      ? (group.workdir ? '绑定：' + group.workdir : '手动分组')
      : (group.key === UNGROUPED ? '没有 workdir 字段的会话' : group.key)

    // 每组都有「⋯」：自定义组能改名/删除，自动组能"转为分组"
    const gmore = el('button', 'group-more')
    gmore.append(icon('more-horizontal', { size: 12 }))
    gmore.title = '分组操作'
    gmore.addEventListener('click', (ev) => {
      ev.stopPropagation()
      openGroupMenu(gmore, group, opts)
    })
    header.append(gmore)
    // 自定义组和「未分组」接受拖入；自动组（绑 workdir）不接受
    const droppable = group.custom || group.key === UNGROUPED
    if (droppable) {
      header.addEventListener('dragover', (ev) => {
        ev.preventDefault()
        if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'move'
        header.classList.add('drop-target')
      })
      header.addEventListener('dragleave', () => header.classList.remove('drop-target'))
      header.addEventListener('drop', (ev) => {
        ev.preventDefault()
        header.classList.remove('drop-target')
        const runId = ev.dataTransfer?.getData('text/plain')
        if (!runId) return
        opts.onAssign(runId, group.custom ? group.key : null)
      })
    }

    header.addEventListener('click', () => {
      const nowCollapsed = !collapsed.has(group.key)
      if (nowCollapsed) collapsed.add(group.key)
      else collapsed.delete(group.key)
      // 就地切换，不重建整个侧栏（避免丢滚动位置）
      caret.replaceChildren(icon(nowCollapsed ? 'chevron-right' : 'chevron-down', { size: 12 }))
      // 不能用 querySelector：group.key 是工作区路径，反斜杠会被当转义符
      for (const node of Array.from(list.children)) {
        if (node instanceof HTMLElement && node.dataset.group === group.key) {
          node.style.display = nowCollapsed ? 'none' : ''
        }
      }
    })
    list.append(header)

    for (const r of group.items) {
      const node = renderSession(r, opts)
      node.dataset.group = group.key
      node.style.setProperty('--group-color', color)
      if (isCollapsed) node.style.display = 'none'
      list.append(node)
    }
  }

  return aside
}
