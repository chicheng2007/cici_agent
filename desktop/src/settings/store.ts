/**
 * 设置的状态：默认值、读取、校验、持久化。
 *
 * 视图层（sections/*）只负责画控件，值从这里的 draft 来、写回 draft，
 * 具体怎么存、怎么校验都在本模块——加一个设置项只需要改这一个文件 + 加个 section。
 */
import { ENGINE_IDS, getEngine } from '../engines'
import type { EngineId } from '../core/types'

export type ViewMode = 'bubbles' | 'trajectory'

/** 一个会话分组。workdir 可选：绑定后，该工作区跑的会话自动归进来。 */
export interface Group {
  id: string
  name: string
  workdir?: string
  /** 归档的分组不显示（数据还在，可恢复） */
  archived?: boolean
}

export interface Settings {
  engine: EngineId
  /** 每个引擎各自的根目录 */
  roots: Record<EngineId, string>
  workdir: string
  /** 模型名（传给 cici bridge --model） */
  model: string
  /** python 可执行文件（Windows 一般是 python，WSL 是 python3） */
  python: string
  /** 各 provider 的 API key（空则退回引擎的 .cici/config.json / .env） */
  apiKeys: Record<string, string>
  viewMode: ViewMode
  sidebarCollapsed: boolean
  /** 用户建的分组 */
  groups: Group[]
  /** runId -> groupId 的手动指派（优先级高于 workdir 匹配） */
  assignments: Record<string, string>
}

const STORE_KEY = 'cici.desktop.settings'

/** 后端（Rust）在安装包模式下会把默认根设成应用数据目录，这里先给空串，
 *  由 main.ts 调 app_home / default_root 回填。源码模式才用引擎硬编码的路径。 */
export function defaultSettings(): Settings {
  return {
    engine: 'ncc',
    // 留空：由 Rust 侧 app_home 回填到 %APPDATA%\dev.cici.desktop；
    // 不要写开发机路径（0.4.x 的默认值就是 D:/piwork/...，换机即坏）。
    roots: { cc: '', ncc: '' },
    workdir: '',
    model: 'deepseek-chat',
    python: '',
    apiKeys: {},
    viewMode: 'bubbles',
    sidebarCollapsed: false,
    groups: [],
    assignments: {},
  }
}

function str(v: unknown, fallback: string): string {
  return typeof v === 'string' && v.trim() ? v.trim() : fallback
}

/** 任何来源（localStorage / 旧格式 / 坏数据）都收敛成合法的 Settings。 */
export function normalizeSettings(raw: unknown): Settings {
  const base = defaultSettings()
  if (!raw || typeof raw !== 'object') return base
  const r = raw as Record<string, unknown>

  // 没填或填了未知值都落到默认的 ncc
  const engine: EngineId = r.engine === 'cc' ? 'cc' : 'ncc'

  const rootsRaw = (r.roots ?? {}) as Record<string, unknown>
  const roots: Record<EngineId, string> = { ...base.roots }
  for (const id of ENGINE_IDS) {
    roots[id] = str(rootsRaw[id], base.roots[id])
  }

  const viewRaw = r.viewMode
  const viewMode: ViewMode = viewRaw === 'trajectory' ? 'trajectory' : 'bubbles'

  // API key：只保留非空字符串，其它一律丢掉
  const apiKeys: Record<string, string> = {}
  const keysRaw = (r.apiKeys ?? {}) as Record<string, unknown>
  if (keysRaw && typeof keysRaw === 'object') {
    for (const [k, v] of Object.entries(keysRaw)) {
      if (typeof v === 'string' && v.trim()) apiKeys[k] = v.trim()
    }
  }

  let workdir = typeof r.workdir === 'string' ? r.workdir.trim() : '' 
  // 老默认值是开发机上的绝对路径；没改过的用户跟着换成新的
  if (!workdir || workdir === 'D:/piwork/workspace' || workdir === 'D:\piwork\workspace'
      || workdir === 'D:/ccWorkspace') {
    workdir = base.workdir
  }

  return {
    engine,
    roots,
    workdir,
    model: str(r.model, base.model),
    python: (() => {
      // 旧版默认值是裸 "python"；它会让引擎被跳过，这里当作没填
      const v = typeof r.python === 'string' ? r.python.trim() : ''
      return v === 'python' || v === 'python3' ? '' : v
    })(),
    apiKeys,
    viewMode,
    sidebarCollapsed: r.sidebarCollapsed === true,
    groups: normalizeGroups(r.groups),
    assignments: normalizeAssignments(r.assignments),
  }
}

/** 分组：只保留 id/name 合法的，workdir 去掉首尾空格。 */
export function normalizeGroups(raw: unknown): Group[] {
  if (!Array.isArray(raw)) return []
  const out: Group[] = []
  const seen = new Set<string>()
  for (const g of raw) {
    if (!g || typeof g !== 'object') continue
    const r = g as Record<string, unknown>
    const id = typeof r.id === 'string' ? r.id.trim() : ''
    const name = typeof r.name === 'string' ? r.name.trim() : ''
    if (!id || !name || seen.has(id)) continue
    seen.add(id)
    const group: Group = { id, name }
    if (typeof r.workdir === 'string' && r.workdir.trim()) group.workdir = r.workdir.trim()
    if (r.archived === true) group.archived = true
    out.push(group)
  }
  return out
}

/** 指派表：只保留字符串到字符串。 */
export function normalizeAssignments(raw: unknown): Record<string, string> {
  if (!raw || typeof raw !== 'object') return {}
  const out: Record<string, string> = {}
  for (const [k, v] of Object.entries(raw as Record<string, unknown>)) {
    if (typeof v === 'string' && v.trim()) out[k] = v.trim()
  }
  return out
}

export function loadSettings(): Settings {
  try {
    const raw = localStorage.getItem(STORE_KEY)
    if (!raw) return defaultSettings()
    return normalizeSettings(JSON.parse(raw))
  } catch {
    return defaultSettings()
  }
}

export function saveSettings(s: Settings): void {
  try {
    localStorage.setItem(STORE_KEY, JSON.stringify(s))
  } catch { /* 无 localStorage 时静默 */ }
}

/** 从一份旧的扁平 state（v0.2.1 之前的格式）迁移。 */

/** 按模型名挑对应的 provider key（没填就返回 undefined，让引擎退回 .env）。 */
export function pickKey(s: Settings): string | undefined {
  const model = s.model || ''
  const provider = model.startsWith('qwen') ? 'qwen'
    : model.startsWith('deepseek') ? 'deepseek'
      : ''

  // 1) 首选：模型对应的那栏
  if (provider) {
    const direct = s.apiKeys[provider]
    if (direct && direct.trim()) return direct.trim()
  }

  // 2) 兜底：只填了一个 key 就用它——用户很可能填到了另一栏
  const filled = Object.entries(s.apiKeys)
    .filter(([, v]) => typeof v === 'string' && v.trim())
    .map(([, v]) => v.trim())
  if (filled.length === 1) return filled[0]

  return undefined
}

