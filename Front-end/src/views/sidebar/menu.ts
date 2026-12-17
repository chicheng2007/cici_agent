//! 右键菜单：会话菜单（显示/复制/移动/归档/删除）与分组菜单。

import { archiveRun, deleteRun, revealRun } from '../../core/ipc'
import type { RunSummary } from '../../core/types'
import { el } from '../../ui/dom'
import type { GroupSpec, SidebarOptions } from './types'

export function errText(e: unknown): string {
  if (e instanceof Error) return e.message
  if (typeof e === 'string') return e
  return String(e)
}

/** 把菜单贴到 anchor 下方，点别处关闭。 */
function mountMenu(anchor: HTMLElement): HTMLElement {
  const old = document.querySelector('.session-menu')
  if (old) old.remove()

  const menu = el('div', 'session-menu')
  const rect = anchor.getBoundingClientRect()
  menu.style.top = rect.bottom + 4 + 'px'
  menu.style.left = Math.max(8, rect.right - 180) + 'px'
  document.body.append(menu)

  const close = (ev: MouseEvent): void => {
    if (!menu.contains(ev.target as Node)) {
      menu.remove()
      document.removeEventListener('click', close, true)
    }
  }
  setTimeout(() => document.addEventListener('click', close, true), 0)
  return menu
}

export function openMenu(anchor: HTMLElement, run: RunSummary, opts: SidebarOptions): void {
  const menu = mountMenu(anchor)

  function item(label: string, danger: boolean, run_: () => void | Promise<void>): void {
    const b = el('button', danger ? 'menu-item danger' : 'menu-item', label)
    b.addEventListener('click', async (ev) => {
      ev.stopPropagation()
      menu.remove()
      await run_()
    })
    menu.append(b)
  }

  item('在文件夹中显示', false, async () => {
    try {
      await revealRun(opts.engine, opts.root, run.id)
    } catch (e) {
      alert(errText(e))
    }
  })

  item('复制运行 ID', false, async () => {
    try {
      await navigator.clipboard.writeText(run.id)
    } catch {
      alert('复制失败：' + run.id)
    }
  })

  if (opts.groups.length > 0) {
    const current = opts.assignments[run.id] ?? ''
    for (const g of opts.groups) {
      const mark = g.id === current ? '✓ ' : ''
      item(mark + '移到：' + g.name, false, () => opts.onAssign(run.id, g.id))
    }
    if (current) item('移出分组', false, () => opts.onAssign(run.id, null))
  }

  item('归档', false, async () => {
    try {
      await archiveRun(opts.engine, opts.root, run.id)
      location.reload()
    } catch (e) {
      alert(errText(e))
    }
  })

  item('删除', true, async () => {
    const msg = '删除会话「' + run.title + '」？' + String.fromCharCode(10, 10)
      + '会删掉整个 runs/' + run.id + ' 目录，不可恢复。'
    if (!confirm(msg)) return
    try {
      await deleteRun(opts.engine, opts.root, run.id)
      location.reload()
    } catch (e) {
      alert(errText(e))
    }
  })
}

export function openGroupMenu(anchor: HTMLElement, group: GroupSpec, opts: SidebarOptions): void {
  const menu = mountMenu(anchor)
  const item = (label: string, danger: boolean, fn: () => void): void => {
    const b = el('button', danger ? 'menu-item danger' : 'menu-item', label)
    b.addEventListener('click', (ev) => {
      ev.stopPropagation()
      menu.remove()
      fn()
    })
    menu.append(b)
  }

  if (group.custom) {
    item('在此新建对话', false, () => opts.onNewInGroup(group.key))
    item('重命名', false, () => opts.onRenameGroup(group.key, group.label))
    item('归档分组', false, () => opts.onArchiveGroup(group.key, true))
    item('删除分组', true, () => opts.onDeleteGroup(group.key))
  } else if (group.workdir) {
    // 自动组：绑着一个工作区，转成正式分组后就能改名/归档
    item('在此新建对话', false, () => opts.onPromoteGroup(group.workdir!, group.label, true))
    item('转为分组', false, () => opts.onPromoteGroup(group.workdir!, group.label, false))
  } else {
    // 未分组：没有具体归属，直接开新对话就行
    item('新建对话', false, () => opts.onNew())
  }
}
