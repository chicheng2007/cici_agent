/**
 * 数据模型：与 Cici 两个引擎的输出格式对齐。
 *
 * 两个引擎（cc = Cici CTF 版，ncc = Normal Cici 通用版）共用同一套内核，
 * 所以 transcript.jsonl 的格式完全一致；只有 summary.json 的字段不同。
 * 差异在 `engines/` 里吸收，上层只看到归一化后的 `RunSummary`。
 */

// ---------- 引擎 ----------

export type EngineId = 'cc' | 'ncc'

export interface EngineInfo {
  readonly id: EngineId
  readonly label: string
  readonly description: string
  /** 该引擎的 summary.json 里，哪一类字段是「标题」（cc: challenge，ncc: task） */
  readonly titleField: string
}

// ---------- 归一化后的运行 ----------

export interface RunSummary {
  /** runs/ 下的目录名 */
  readonly id: string
  readonly model: string
  readonly ok: boolean
  readonly reason: string
  readonly steps: number
  readonly elapsedS: number
  readonly cost: number
  readonly cacheHitRate: number
  /** 一行标题：cc 用 challenge，ncc 用 task 前 60 字 */
  readonly title: string
  /** 二行副标题：cc 用「档位 A/B/C」，ncc 用 check_cmd 或 model */
  readonly subtitle: string
  readonly suspicious: boolean
  readonly answer: string | null
  readonly error: string | null
  /** 工作区路径：桌面端按它给会话分组；老 run 没有这个字段 */
  readonly workdir?: string | null
  /** 原始 summary.json，给详情面板用 */
  readonly raw: Readonly<Record<string, unknown>>
}

// ---------- transcript ----------

/** 内核事件类型（两个引擎共用） */
export type EventKind =
  | 'step_start'
  | 'message'
  | 'assistant'
  | 'reasoning'
  | 'tool_start'
  | 'tool_end'
  | 'stagnation'
  | 'escape'
  | 'budget'
  | 'fatal'
  | 'healed'
  | 'done'
  | 'external_usage'
  | 'metering_gap'

export interface TranscriptRow {
  readonly kind: EventKind
  readonly step: number
  readonly data: unknown
}

// ---------- 轨迹视图的单元格（照 ui-trajectory 的设计） ----------

export type CellKind =
  | 'user'
  | 'reasoning'
  | 'assistant'
  | 'tool'
  | 'escape'
  | 'stagnation'
  | 'budget'
  | 'fatal'
  | 'done'

export interface Cell {
  /** 1-based，显示为 #N */
  readonly index: number
  /** 前插更早记录时不漂移的身份 */
  readonly id: string
  readonly kind: CellKind
  /** 单行摘要（列表只渲染这个） */
  readonly text: string
  /** 详情面板：完整输入 / 输出；undefined 表示没有 */
  readonly inputDetail?: string
  readonly outputDetail?: string
  readonly isError?: boolean
  /** 自身耗时；null = 未知（显示 `—`，不是 0） */
  readonly timeSeconds: number | null
  readonly startedAt?: number | null
  readonly tokens?: { input: number; output: number; cacheRead: number }
}

// ---------- IPC 契约（与 src-tauri 的 #[tauri::command] 一一对应） ----------

export interface ListRunsArgs {
  readonly engine: EngineId
  /** 引擎根目录；空则用设置里的默认值 */
  readonly root: string
}

export interface ReadTranscriptArgs {
  readonly engine: EngineId
  readonly root: string
  readonly runId: string
  /** 从第几个字节开始读（增量 tail 用） */
  readonly fromBytes: number
}

export interface ReadTranscriptResult {
  /** 新增的原始行（JSONL 文本，未解析） */
  readonly lines: string[]
  /** 下次调用传这个 */
  readonly nextBytes: number
  readonly eof: boolean
}

// ---------- 交互式会话 ----------

export interface SessionConfig {
  /** Cici 项目根（含 cici/ 包与 .env），空则用设置里的 */
  ciciRoot: string
  /** 干活的工作目录 */
  workdir: string
  model?: string
  tag?: string
  /** 开场白 */
  task?: string
  /** python 可执行文件（Windows 是 python，WSL 是 python3） */
  python?: string
  /** API key：前端填的，优先于引擎 .env */
  apiKey?: string
}

export interface SessionStarted {
  run: string
  workspace: string
  model: string
}

/** 桥发来的一行事件（ 的 stdout） */
export interface BridgeEvent {
  kind: string
  step?: number
  data?: unknown
}

/** bridge 的 finished 事件里带的交付物 */
export interface DeliveryFile {
  name: string
  path: string
  size: number
  /** 是这次新建的（false = 改过） */
  created: boolean
}

/** 一个技能（来自 skills/*.md） */
export interface SkillInfo {
  name: string
  when: string
  tags: string[]
  body: string
  path: string
  enabled: boolean
}
