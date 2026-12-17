//! 侧栏面板：会话列表 / 技能 / 插件 / MCP + 分组增删改。
//! 只负责"左栏显示什么"，渲染由 views/* 完成。

import type { State } from '../core/state'
import { saveState } from '../core/state'
import { groupWorkdir } from '../settings/groupdir'
import { askText } from '../ui/prompt'
import { renderSidebar } from '../views/sidebar'
import { renderSkillsPanel } from '../views/skills-panel'

export interface PanelsDeps {
  state: State
  refreshAll: () => Promise<void>
  focusComposer: () => void
  /** 选中一条会话：只更新选中态 + 重画右侧 */
  selectRun: () => void | Promise<void>
}

export interface Panels {
  renderSidePanel(): Promise<HTMLElement>
  currentWorkdir(): string
  createGroup(): Promise<void>
  promoteGroup(workdir: string, label: string, createNow: boolean): Promise<void>
  renameGroup(id: string, current: string): Promise<void>
  deleteGroup(id: string): Promise<void>
}

let groupSeq = 0
function newGroupId(): string {
  groupSeq += 1
  return 'g' + Date.now().toString(36) + groupSeq.toString(36)
}

export function createPanels(deps: PanelsDeps): Panels {
  const { state } = deps

  /** 当前该用哪个工作区：分组有自己的目录就用它。 */
  function currentWorkdir(): string {
    if (state.pendingGroupId) {
      const g = state.groups.find((x) => x.id === state.pendingGroupId)
      if (g?.workdir) return g.workdir
    }
    return state.workdir
  }

  async function createGroup(): Promise<void> {
    const name = await askText({
      title: '新建分组',
      label: '名字',
      placeholder: '例如：逆向练习',
      confirmText: '创建',
    })
    if (!name) return
    const workdir = groupWorkdir(state.workdir, name)
    state.groups = [...state.groups, { id: newGroupId(), name, workdir }]
    saveState()
    void deps.refreshAll()
  }

  /** 把按工作区自动生成的分组转成正式分组（绑同一个 workdir）。 */
  async function promoteGroup(workdir: string, label: string, createNow: boolean): Promise<void> {
    const existing = state.groups.find((g) => g.workdir === workdir)
    if (existing) {
      if (createNow) {
        state.pendingGroupId = existing.id
        deps.focusComposer()
      }
      return
    }
    const name = await askText({
      title: '转为分组',
      label: '分组名字',
      value: label,
      confirmText: '创建',
    })
    if (!name) return
    const id = newGroupId()
    state.groups = [...state.groups, { id, name, workdir }]
    if (createNow) state.pendingGroupId = id
    saveState()
    void deps.refreshAll()
    if (createNow) deps.focusComposer()
  }

  async function renameGroup(id: string, current: string): Promise<void> {
    const name = await askText({
      title: '重命名分组', label: '名字', value: current, confirmText: '保存',
    })
    if (!name || name === current) return
    state.groups = state.groups.map((g) => (g.id === id ? { ...g, name } : g))
    saveState()
    void deps.refreshAll()
  }

  async function deleteGroup(id: string): Promise<void> {
    const group = state.groups.find((g) => g.id === id)
    if (!group) return
    const ok = await askText({
      title: '删除分组',
      label: '输入分组名确认（' + group.name + '）',
      placeholder: group.name,
      confirmText: '删除',
    })
    if (ok !== group.name) return
    state.groups = state.groups.filter((g) => g.id !== id)
    // 组里的会话回到「未分组」
    for (const [runId, gid] of Object.entries(state.assignments)) {
      if (gid === id) delete state.assignments[runId]
    }
    saveState()
    void deps.refreshAll()
  }

  async function renderSidePanel(): Promise<HTMLElement> {
    if (state.panel === 'sessions') {
      return renderSidebar({
        engine: state.engine,
        root: state.roots[state.engine],
        selected: state.selected?.id ?? null,
        activeRun: state.activeRun,
        collapsed: false,
        activeTitle: state.pendingTitle,
        groups: state.groups,
        assignments: state.assignments,
        onNewGroup: () => { void createGroup() },
        onRenameGroup: (id, name) => { void renameGroup(id, name) },
        onPromoteGroup: (workdir, label, createNow) => {
          void promoteGroup(workdir, label, createNow)
        },
        onNewInGroup: (id) => {
          state.pendingGroupId = id
          state.selected = null
          state.panel = 'sessions'
          state.sidebarCollapsed = false
          void deps.refreshAll()
          deps.focusComposer()
        },
        onArchiveGroup: (id, archived) => {
          state.groups = state.groups.map((g) => (g.id === id ? { ...g, archived } : g))
          saveState()
          void deps.refreshAll()
        },
        onDeleteGroup: (id) => { void deleteGroup(id) },
        onAssign: (runId, groupId) => {
          if (groupId) state.assignments[runId] = groupId
          else delete state.assignments[runId]
          saveState()
          void deps.refreshAll()
        },
        onToggleCollapse: () => {
          state.sidebarCollapsed = true
          saveState()
          void deps.refreshAll()
        },
        onSelect: (r) => {
          state.selected = r
          state.scroll = { atBottom: true }     // 换会话：回到底部
          void deps.selectRun()
        },
        onNew: () => {
          state.selected = null
          void deps.refreshAll()
          deps.focusComposer()
        },
      })
    }

    return renderSkillsPanel({
      ciciRoot: state.roots[state.engine],
      onChanged: () => { void deps.refreshAll() },
    })
  }

  return {
    renderSidePanel,
    currentWorkdir,
    createGroup,
    promoteGroup,
    renameGroup,
    deleteGroup,
  }
}
