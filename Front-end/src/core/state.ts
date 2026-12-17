//! 全局状态：设置（持久化）+ 本次会话的 UI 态（不持久化）。
//! 只做状态存取，不碰 DOM。

import { appHome, hasRuntime } from './ipc'
import { loadSettings, saveSettings, type Settings } from '../settings'
import type { DeliveryFile, RunSummary } from './types'

export interface State extends Settings {
  selected: RunSummary | null
  activeRun: string | null
  /** 正在等模型或工具：右侧显示「思考中…」 */
  thinking: boolean
  /** 左栏当前显示哪个面板 */
  panel: 'sessions' | 'skills'
  /** 当前会话的第一句话（给左栏起标题用） */
  pendingTitle: string
  /** 本次会话产出的文件 */
  delivered: DeliveryFile[]
  /** 下一个新会话要归到哪个分组 */
  pendingGroupId: string | null
  /** 气泡列表的滚动状态（跨渲染保持，换会话时重置） */
  scroll: { atBottom: boolean }
}

/** 持久化部分（settings） */
export const settings = loadSettings()

export const state: State = {
  ...settings,
  selected: null,
  activeRun: null,
  thinking: false,
  panel: 'sessions',
  pendingTitle: '',
  delivered: [],
  pendingGroupId: null,
  scroll: { atBottom: true },
}

/** 只持久化 Settings 的字段；panel / thinking / scroll 等 UI 态不落盘。 */
const SETTING_KEYS: (keyof Settings)[] = [
  'engine', 'roots', 'workdir', 'model', 'python', 'apiKeys',
  'viewMode', 'sidebarCollapsed', 'groups', 'assignments',
]

export function saveState(): void {
  const out: Record<string, unknown> = {}
  for (const k of SETTING_KEYS) out[k] = state[k]
  saveSettings(out as unknown as Settings)
}

/** 安装包模式下，后端知道用户数据目录在哪；源码模式拿不到就保持原样。 */
export async function hydrateDefaults(): Promise<void> {
  if (!hasRuntime()) return
  try {
    const home = await appHome()
    const needRoots = !settings.roots.cc || !settings.roots.ncc
      || settings.roots.cc.includes('piwork') || settings.roots.ncc.includes('piwork')
    if (needRoots) {
      settings.roots = { cc: home.root, ncc: home.root }
      state.roots = { cc: home.root, ncc: home.root }
    }
    if (!settings.workdir || settings.workdir.includes('ccWorkspace') || settings.workdir.includes('piwork')) {
      settings.workdir = home.workspace
      state.workdir = home.workspace
    }
    console.log('hydrate:', JSON.stringify({ root: home.root, workdir: home.workspace }))
    saveState()
  } catch (e) {
    // 源码模式（没有 app_data_dir）就保持原样
    console.log('hydrate failed:', String(e))
  }
}
