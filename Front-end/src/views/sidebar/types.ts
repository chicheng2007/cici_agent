//! 侧栏契约：选项与分组视图模型（不含实现，避免循环依赖）。

import type { EngineId, RunSummary } from '../../core/types'
import type { Group } from '../../settings/store'

export interface SidebarOptions {
  engine: EngineId
  root: string
  selected: string | null
  activeRun: string | null
  /** 收起成一条窄栏 */
  collapsed: boolean
  /** 运行中会话的标题（第一句话的摘要）；空则用「新会话」 */
  activeTitle?: string
  groups: Group[]
  assignments: Record<string, string>
  onSelect(run: RunSummary): void
  onNew(): void
  onNewGroup(): void
  onRenameGroup(id: string, name: string): void
  /** 在这个分组下开新对话（新会话建好后自动归进来） */
  onNewInGroup(id: string): void
  /**
   * 把按工作区自动生成的分组转成正式分组。
   * createNow=true 时顺带在里面开一个新对话。
   */
  onPromoteGroup(workdir: string, label: string, createNow: boolean): void
  onArchiveGroup(id: string, archived: boolean): void
  onDeleteGroup(id: string): void
  onAssign(runId: string, groupId: string | null): void
  onToggleCollapse(): void
}

export interface GroupSpec {
  key: string
  label: string
  items: RunSummary[]
  /** 用户建的组为 true（可改名/删除） */
  custom: boolean
  workdir?: string
}
