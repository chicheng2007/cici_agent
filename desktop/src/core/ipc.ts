/**
 * 与 Rust 侧的 IPC 封装。
 *
 * Tauri v2 的正确用法是 `import { invoke } from '@tauri-apps/api/core'`，
 * **不能**依赖 `window.__TAURI__`（默认没开 withGlobalTauri）。
 * 浏览器 dev 模式下这些 import 不会真的执行——用 hasRuntime() 挡住。
 */
import type {
  EngineId, ListRunsArgs, ReadTranscriptArgs, ReadTranscriptResult, RunSummary,
  SessionConfig, SessionStarted, SkillInfo,
} from './types'

/** Tauri v2 运行时的标志 */
export function hasRuntime(): boolean {
  return typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window
}

async function invokeCmd<T>(cmd: string, args?: unknown): Promise<T> {
  if (!hasRuntime()) throw new Error(`no tauri runtime: ${cmd}`)
  const { invoke } = await import('@tauri-apps/api/core')
  return invoke<T>(cmd, args as Record<string, unknown>)
}

// ---------- 只读浏览 ----------

export async function listRuns(engine: EngineId, root: string): Promise<RunSummary[]> {
  const args: ListRunsArgs = { engine, root }
  return invokeCmd<RunSummary[]>('list_runs', args)
}

export async function readTranscript(
  engine: EngineId, root: string, runId: string, fromBytes: number,
): Promise<ReadTranscriptResult> {
  const args: ReadTranscriptArgs = { engine, root, runId, fromBytes }
  return invokeCmd<ReadTranscriptResult>('read_transcript', args)
}

export async function pickDir(): Promise<string | null> {
  if (!hasRuntime()) return null
  return invokeCmd<string | null>('pick_dir')
}

export async function defaultRoot(engine: EngineId): Promise<string> {
  return invokeCmd<string>('default_root', { engine })
}

// ---------- 交互式会话 ----------

export async function sessionStart(config: SessionConfig): Promise<SessionStarted> {
  return invokeCmd<SessionStarted>('session_start', { config })
}

export async function sessionSend(text: string): Promise<void> {
  return invokeCmd<void>('session_send', { text })
}

export async function sessionStop(): Promise<boolean> {
  return invokeCmd<boolean>('session_stop')
}

/** 订阅桥发来的事件行（已解析成对象）。返回取消函数。 */
export async function onSessionLine(
  handler: (msg: { kind: string; step?: number; data?: unknown }) => void,
): Promise<() => void> {
  if (!hasRuntime()) return () => {}
  const { listen } = await import('@tauri-apps/api/event')
  const un1 = await listen<string>('session:line', (e) => {
    try {
      handler(JSON.parse(e.payload))
    } catch {
      handler({ kind: 'raw', data: e.payload })
    }
  })
  const un2 = await listen<string>('session:stderr', (e) => {
    handler({ kind: 'stderr', data: e.payload })
  })
  return () => { un1(); un2() }
}

// ---------- dev 模式的假数据 ----------

export const MOCK_RUNS: RunSummary[] = [
  {
    id: 'misc9-deepseek-flash-A-r0',
    model: 'deepseek-flash', ok: true, reason: 'success', steps: 17,
    elapsedS: 98.1, cost: 0.2081, cacheHitRate: 0.927,
    title: 'misc9', subtitle: '档位 A · deepseek-flash',
    suspicious: false, answer: 'flag{v4ult_p4rt_tw0_0k}', error: null, raw: {},
  },
  {
    id: 'misc8-deepseek-flash-B-r1',
    model: 'deepseek-flash', ok: true, reason: 'success', steps: 14,
    elapsedS: 71.4, cost: 0.0683, cacheHitRate: 0.88,
    title: 'misc8', subtitle: '档位 B · deepseek-flash',
    suspicious: false, answer: 'flag{ch41n_0f_f1v3}', error: null, raw: {},
  },
  {
    id: 'm11-check-deepseek-flash-A',
    model: 'deepseek-flash', ok: true, reason: 'success', steps: 12,
    elapsedS: 40.2, cost: 0.0669, cacheHitRate: 0.76,
    title: 'misc11', subtitle: '档位 A · deepseek-flash',
    suspicious: true, answer: 'flag{r3t2w1n_0ffset_4b}', error: null, raw: {},
  },
]

/** 当前会话状态（前端重载后同步用） */
export async function sessionStatus(): Promise<SessionStarted | null> {
  return invokeCmd<SessionStarted | null>('session_status')
}

// ---------- 会话管理 ----------

export async function deleteRun(engine: EngineId, root: string, runId: string): Promise<void> {
  return invokeCmd<void>('delete_run', { engine, root, runId })
}

export async function archiveRun(engine: EngineId, root: string, runId: string): Promise<string> {
  return invokeCmd<string>('archive_run', { engine, root, runId })
}

export async function revealRun(engine: EngineId, root: string, runId: string): Promise<void> {
  return invokeCmd<void>('reveal_run', { engine, root, runId })
}

// ---------- 文件 ----------

/** 用系统默认程序打开一个文件 */
export async function openPath(path: string): Promise<void> {
  return invokeCmd<void>('open_path', { path })
}

/** 把前端选/拖的文件写进工作区 */
export async function saveAttachment(
  workdir: string, name: string, base64: string,
): Promise<string> {
  return invokeCmd<string>('save_attachment', { workdir, name, base64 })
}

// ---------- 技能 ----------

export async function skillsList(ciciRoot: string): Promise<SkillInfo[]> {
  return invokeCmd<SkillInfo[]>('skills_list', { ciciRoot })
}

export async function skillsToggle(path: string, enabled: boolean): Promise<string> {
  return invokeCmd<string>('skills_toggle', { path, enabled })
}

export async function skillsSave(
  ciciRoot: string, name: string, content: string,
): Promise<string> {
  return invokeCmd<string>('skills_save', { ciciRoot, name, content })
}

export async function skillsDelete(path: string): Promise<void> {
  return invokeCmd<void>('skills_delete', { path })
}

/** 用户数据目录布局（安装包模式） */
export async function appHome(): Promise<{
  root: string; runs: string; workspace: string; skills: string; engine: string
}> {
  return invokeCmd('app_home')
}
