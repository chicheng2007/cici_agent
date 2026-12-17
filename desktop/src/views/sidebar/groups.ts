//! 分组逻辑：手动指派 > 绑定工作区 > 未分组。

import type { RunSummary } from '../../core/types'
import type { Group } from '../../settings/store'
import type { GroupSpec } from './types'

/** 未分组的键 */
export const UNGROUPED = ''

/** 一组一个颜色：按 key 哈希取色相，同一工作区永远同色。 */
export function groupColor(key: string): string {
  if (key === UNGROUPED) return 'hsl(220 8% 58%)'   // 未分组用中性灰
  let h = 0
  for (const ch of key) {
    h = (h * 31 + (ch.codePointAt(0) ?? 0)) % 360
  }
  // 避开过亮的黄绿区间，视觉上更沉一点
  const hue = (h % 300) + 20
  return `hsl(${hue} 52% 52%)`
}

/** 工作区路径 → 显示名（取最后两段，太长只留末段） */
export function groupLabel(workdir: string): string {
  const parts = workdir.replace(/\\/g, '/').split('/').filter(Boolean)
  if (parts.length === 0) return workdir
  if (parts.length === 1) return parts[0]!
  return parts.slice(-2).join('/')
}

/**
 * 分组：优先级 **手动指派 > 绑定工作区 > 未分组**。
 *
 * - 用户建的组可绑一个 workdir
 * - assignments 是「这个 run 放到那个组」的手动覆盖
 * - 剩下按 run 自己的 workdir 找有没有绑定的组，再不行进未分组
 */
export function groupRuns(
  runs: RunSummary[],
  groups: Group[] = [],
  assignments: Record<string, string> = {},
): GroupSpec[] {
  const byId = new Map(groups.map((g) => [g.id, g]))
  const byWorkdir = new Map<string, Group>()
  for (const g of groups) {
    if (g.workdir) byWorkdir.set(g.workdir.toLowerCase(), g)
  }

  const buckets = new Map<string, RunSummary[]>()
  const bump = (key: string, r: RunSummary): void => {
    const list = buckets.get(key)
    if (list) list.push(r)
    else buckets.set(key, [r])
  }

  for (const r of runs) {
    const assigned = byId.get(assignments[r.id] ?? '')
    if (assigned) {
      bump(assigned.id, r)
      continue
    }
    const wd = (r.workdir ?? '').trim()
    const bound = wd ? byWorkdir.get(wd.toLowerCase()) : undefined
    if (bound) {
      bump(bound.id, r)
      continue
    }
    bump(wd, r)
  }

  const out: GroupSpec[] = []
  // 用户建的组：跳过归档的；空的也显示（方便往里拖）
  for (const g of groups) {
    if (g.archived) continue
    out.push({
      key: g.id,
      label: g.name,
      items: buckets.get(g.id) ?? [],
      custom: true,
      ...(g.workdir ? { workdir: g.workdir } : {}),
    })
  }
  // 自动组：按路径排，未分组最后
  const autoKeys = Array.from(buckets.keys())
    .filter((k) => !byId.has(k))
    .sort((a, b) => {
      if (a === UNGROUPED) return 1
      if (b === UNGROUPED) return -1
      return a.localeCompare(b)
    })
  for (const key of autoKeys) {
    out.push({
      key,
      label: key === UNGROUPED ? '未分组' : groupLabel(key),
      items: buckets.get(key)!,
      custom: false,
      ...(key ? { workdir: key } : {}),
    })
  }
  return out
}
