/**
 * 轨迹视图：把 transcript.jsonl 变成「按 turn 分组的事件账本」。
 *
 * 设计参照 DeepSeek Harness 的 ui-trajectory（见 docs/research-deepseek-harness.md §5）：
 *   - 记录类型是闭集（CellKind）
 *   - 摘要与详情分离：列表只渲染 text，点开才读 inputDetail / outputDetail
 *   - 稳定身份：seq / callId 派生，前插不漂移
 *   - 固定行高，不测 DOM
 *   - 耗时未知显示 `—`，不编造
 *   - 流式跟随尾部；用户一往上滚就停
 */
import { hasRuntime, readTranscript } from '../core/ipc'
import { MOCK_TRANSCRIPT } from '../mock-transcript'
import { icon, type IconName } from '../ui/icon'
import type { Cell, CellKind, EngineId, RunSummary, TranscriptRow } from '../core/types'

export interface TrajectoryViewOptions {
  engine: EngineId
  root: string
  run: RunSummary
  /** 正在等模型/工具时，列表末尾显示一行提示 */
  thinking?: boolean
  onBack(): void
}

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K, cls?: string, text?: string,
): HTMLElementTagNameMap[K] {
  const n = document.createElement(tag)
  if (cls) n.className = cls
  if (text !== undefined) n.textContent = text
  return n
}

/** 把一行内核事件投影成轨迹单元格。unknown 一律丢弃。 */
export function project(row: TranscriptRow, index: number): Cell | null {
  const d = (row.data ?? {}) as Record<string, unknown>
  const step = row.step

  switch (row.kind) {
    case 'message': {
      const role = String(d.role ?? '')
      const content = typeof d.content === 'string' ? d.content : ''
      const calls = Array.isArray(d.tool_calls) ? d.tool_calls : []
      if (role === 'user') {
        return {
          index, id: `user:${step}`, kind: 'user',
          text: content.split('\n')[0]?.slice(0, 120) ?? '',
          inputDetail: content,
          timeSeconds: null,
        }
      }
      if (role === 'assistant') {
        const names = calls.map((c) => {
          const fn = (c as { function?: { name?: string } }).function
          return fn?.name ?? '?'
        })
        return {
          index, id: `asst:${step}`,
          kind: 'assistant',
          text: content.trim() ? content.split('\n')[0]!.slice(0, 120) : `→ ${names.join(', ')}`,
          outputDetail: content || undefined,
          timeSeconds: null,
        }
      }
      if (role === 'tool') {
        return {
          index, id: `tool:${step}:${String(d.tool_call_id ?? '')}`, kind: 'tool',
          text: content.split('\n')[0]?.slice(0, 120) ?? '',
          outputDetail: content,
          // 工具层的错误文本以「工具内部错误 / 拒绝」开头；两者都算失败
          isError: /^(工具|拒绝)/.test(content),
          timeSeconds: null,
        }
      }
      return null
    }
    case 'reasoning':
      return {
        index, id: `reasoning:${step}`, kind: 'reasoning',
        text: String(d.text ?? '').slice(0, 120),
        outputDetail: String(d.text ?? ''),
        timeSeconds: null,
      }
    case 'escape':
      return {
        index, id: `escape:${step}`, kind: 'escape',
        text: String(d.text ?? '脱困提示已注入').slice(0, 120),
        timeSeconds: null,
      }
    case 'stagnation':
      return {
        index, id: `stag:${step}`, kind: 'stagnation',
        text: `停滞：连续 ${String(d.streak ?? '?')} 步相似`,
        timeSeconds: null,
      }
    case 'budget':
      return {
        index, id: `budget:${step}:${String(d.limit ?? '')}`, kind: 'budget',
        text: `预算用尽：${String(d.limit ?? '?')}`,
        isError: true,
        timeSeconds: null,
      }
    case 'fatal':
      return {
        index, id: `fatal:${step}`, kind: 'fatal',
        text: `致命错误：${String(d.error ?? '?')}`,
        isError: true,
        timeSeconds: null,
      }
    case 'done':
      return {
        index, id: `done:${step}`, kind: 'done',
        text: `结束：${String(d.reason ?? '?')}`,
        timeSeconds: null,
      }
    default:
      return null
  }
}

const KIND_LABEL: Record<CellKind, string> = {
  user: '用户',
  reasoning: '思考',
  assistant: '模型',
  tool: '工具',
  escape: '脱困',
  stagnation: '停滞',
  budget: '预算',
  fatal: '错误',
  done: '结束',
}

/** 每种事件在图标库里的对应图标 */
const KIND_ICON: Record<CellKind, IconName> = {
  user: 'user',
  reasoning: 'brain',
  assistant: 'brain',
  tool: 'terminal',
  escape: 'sparkle',
  stagnation: 'status-idle',
  budget: 'coins',
  fatal: 'shield-alert',
  done: 'check',
}

/** 读一个 run 的 transcript 并投影成单元格。轨迹和气泡两个视图共用。 */
export async function loadCells(opts: {
  engine: EngineId
  root: string
  run: RunSummary
}): Promise<Cell[]> {
  const res = hasRuntime()
    ? await readTranscript(opts.engine, opts.root, opts.run.id, 0)
    : { lines: MOCK_TRANSCRIPT, nextBytes: 0, eof: true }
  const cells: Cell[] = []
  res.lines.forEach((line) => {
    try {
      const row = JSON.parse(line) as TranscriptRow
      if (typeof row.kind !== 'string') return
      const cell = project(row, cells.length + 1)
      if (cell) cells.push(cell)
    } catch {
      // 坏行（写入中）跳过
    }
  })
  return cells
}

export async function renderTrajectory(opts: TrajectoryViewOptions): Promise<HTMLElement> {
  const box = el('div')
  const head = el('div', 'topbar')
  const back = el('button')
  back.append(icon('arrow-left', { size: 14 }), document.createTextNode(' 返回'))
  back.addEventListener('click', opts.onBack)
  head.append(back, el('h1', '', opts.run.title), el('div', 'spacer'),
    el('span', 'dim', `${opts.run.model} · ${opts.run.steps} 步 · ${opts.run.cost.toFixed(4)} 元`))
  box.append(head)

  const list = el('div', 'content')
  box.append(list)

  const cells = await loadCells(opts)

  if (cells.length === 0) {
    list.append(el('div', 'hint', '没有可显示的事件。'))
  }

  for (const c of cells) {
    const row = el('div', `cell kind-${c.kind}${c.isError ? ' is-error' : ''}`)
    row.dataset.id = c.id
    row.append(el('span', 'cell-idx', `#${c.index}`))
    const kindCell = el('span', 'cell-kind')
    kindCell.append(
      icon(KIND_ICON[c.kind], { size: 13 }),
      document.createTextNode(` ${KIND_LABEL[c.kind]}`),
    )
    row.append(kindCell)
    row.append(el('span', 'cell-text', c.text))
    const time = c.timeSeconds === null ? '—' : `${c.timeSeconds.toFixed(2)}s`
    row.append(el('span', 'cell-time', time))
    list.append(row)
  }

  if (opts.thinking) {
    const row = el('div', 'cell thinking-cell')
    const kind = el('span', 'cell-kind')
    kind.append(icon('brain', { size: 13 }), document.createTextNode(' 思考'))
    row.append(el('span', 'cell-idx', ''), kind)
    const text = el('span', 'cell-text', '思考中')
    const dots = el('span', 'dots')
    for (let i = 0; i < 3; i += 1) dots.append(el('i'))
    text.append(dots)
    row.append(text, el('span', 'cell-time', '—'))
    list.append(row)
  }

  return box
}
