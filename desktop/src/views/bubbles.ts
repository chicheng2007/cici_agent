/**
 * 气泡视图：把 transcript 渲染成一问一答。
 *
 * 和轨迹视图的关系：同一个数据源（transcript.jsonl）、同一份投影（loadCells），
 * 只是渲染方式不同——轨迹逐事件列成表，气泡把 user / assistant 摆成对话，
 * 工具调用折成一行小字。
 */
import { loadCells } from './trajectory'
import { openPath } from '../core/ipc'
import { icon } from '../ui/icon'
import { renderMarkdown } from '../ui/markdown'
import type { Cell, DeliveryFile, EngineId, RunSummary } from '../core/types'

export interface BubblesOptions {
  engine: EngineId
  root: string
  run: RunSummary
  /** 正在等模型/工具时显示「思考中…」占位 */
  thinking?: boolean
  /** 本次产出的文件：显示成可点击按钮 */
  files?: DeliveryFile[]
  /**
   * 滚动状态：由调用方跨渲染持有。
   * 在底部时，新内容自动跟到底；用户往上滑过就不再跟随。
   */
  scrollState?: { atBottom: boolean }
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

/** 哪些 cell 渲染成气泡，哪些渲染成小字。 */
function layout(cells: Cell[]): HTMLElement[] {
  const out: HTMLElement[] = []

  for (const c of cells) {
    if (c.kind === 'user' || c.kind === 'assistant') {
      // 只有工具调用、没有正文的助手行：下面紧跟 tool-line，不再重复一行「→ exec」
      if (c.kind === 'assistant' && !c.outputDetail && c.text.trim().startsWith('→')) {
        continue
      }
      const row = el('div', `msg role-${c.kind}`)
      if (c.index) row.append(el('span', 'msg-step', '#' + c.index))
      const text = el('div', 'msg-text')
      if (c.kind === 'assistant') {
        // 助手输出按 Markdown 渲染（代码块 / 列表 / 粗体），全文直出，不再折叠
        text.append(renderMarkdown(c.outputDetail ?? c.text))
        text.classList.add('md')
      } else {
        text.textContent = c.text
      }
      row.append(text)
      out.push(row)
      continue
    }

    if (c.kind === 'reasoning') {
      // 思考过程：默认折叠，点开看全文
      const think = el('details', 'think')
      think.append(el('summary', 'think-summary', '思考'))
      think.append(el('pre', 'think-body', c.outputDetail ?? c.text))
      out.push(think)
      continue
    }

    if (c.kind === 'tool') {
      // 工具：一行小字，点开看完整输出
      const line = el('div', 'tool-line')
      line.append(icon('terminal', { size: 12 }))
      line.append(el('span', 'tool-name', c.text))
      if (c.outputDetail) {
        const det = el('details', 'tool-detail')
        det.append(el('summary', '', ''), el('pre', '', c.outputDetail))
        line.append(det)
      }
      out.push(line)
      continue
    }

    // 其余（脱困 / 停滞 / 预算 / 错误 / 结束）都是居中提示行
    const note = el('div', 'note-line' + (c.isError ? ' is-error' : ''), c.text)
    out.push(note)
  }
  return out
}

/** 交付物：一行按钮，点开用系统默认程序打开。 */
export function fileList(files: DeliveryFile[]): HTMLElement {
  const box = el('div', 'files')
  box.append(el('div', 'files-title', '本次产出'))

  const row = el('div', 'files-row')
  for (const f of files) {
    const btn = el('button', 'file-chip')
    btn.title = f.path
    btn.append(icon('file-text', { size: 12 }))
    btn.append(el('span', 'file-name', f.name))
    btn.append(el('span', 'file-size', fmtSize(f.size)))
    btn.addEventListener('click', () => {
      void openPath(f.path).catch((e) => {
        btn.classList.add('is-error')
        btn.title = String(e)
      })
    })
    row.append(btn)
  }
  box.append(row)
  return box
}

function fmtSize(n: number): string {
  if (n < 1024) return n + 'B'
  if (n < 1024 * 1024) return (n / 1024).toFixed(1) + 'K'
  return (n / 1024 / 1024).toFixed(1) + 'M'
}

/** 本次运行的总结卡片：结果、步数、耗时、成本、答案。 */
export function summaryCard(run: RunSummary): HTMLElement {
  const card = el('div', 'done-card' + (run.ok ? '' : ' is-error'))
  const head = el('div', 'done-head')
  head.append(icon(run.ok ? 'check' : 'shield-alert', { size: 14 }))
  head.append(el('span', 'done-title', run.ok ? '完成' : '未完成'))
  head.append(el('span', 'done-reason', run.reason))
  card.append(head)

  const meta = el('div', 'done-meta')
  meta.append(el('span', '', run.steps + ' 步'))
  if (run.elapsedS > 0) meta.append(el('span', '', run.elapsedS.toFixed(1) + 's'))
  if (run.cost > 0) meta.append(el('span', '', '$' + run.cost.toFixed(4)))
  if (run.cacheHitRate > 0) meta.append(el('span', '', '缓存命中 ' + Math.round(run.cacheHitRate * 100) + '%'))
  card.append(meta)

  if (run.answer) {
    card.append(el('div', 'done-answer', run.answer))
  } else if (run.error) {
    card.append(el('div', 'done-answer', run.error))
  }
  return card
}

/** 「思考中…」占位：三个点依次亮起。 */
export function thinkingBubble(text = '思考中'): HTMLElement {
  const row = el('div', 'msg role-assistant thinking')
  const body = el('div', 'msg-text thinking-text')
  body.append(document.createTextNode(text))
  const dots = el('span', 'dots')
  for (let i = 0; i < 3; i += 1) dots.append(el('i'))
  body.append(dots)
  row.append(body)
  return row
}

export async function renderBubbles(opts: BubblesOptions): Promise<HTMLElement> {
  const box = el('div', 'bubbles')

  const head = el('div', 'bubbles-head')
  const back = el('button')
  back.append(icon('arrow-left', { size: 14 }), document.createTextNode(' 返回'))
  back.addEventListener('click', opts.onBack)
  head.append(back, el('span', 'bubbles-title', opts.run.title), el('div', 'spacer'),
    el('span', 'dim', opts.run.model + ' · ' + opts.run.steps + ' 步 · '
      + '$' + opts.run.cost.toFixed(4)))
  box.append(head)

  const list = el('div', 'bubbles-list')
  box.append(list)

  const cells = await loadCells(opts)
  if (cells.length === 0) {
    list.append(el('div', 'hint', '这条会话没有可显示的内容。'))
  } else {
    list.append(...layout(cells))
  }
  if (opts.thinking) list.append(thinkingBubble())
  if (opts.files && opts.files.length > 0) list.append(fileList(opts.files))
  if (opts.run.reason && opts.run.reason !== 'running') list.append(summaryCard(opts.run))

  // ---- 尾部跟随 ----
  // 真正滚动的是外层 .content（.bubbles 撑高），所以监听它；list 自己不滚。
  const state = opts.scrollState
  if (state) {
    const BOTTOM_GAP = 40
    requestAnimationFrame(() => {
      const scroller = (box.closest('.content') ?? box) as HTMLElement
      const atBottom = (): boolean =>
        scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight <= BOTTOM_GAP
      scroller.addEventListener('scroll', () => { state.atBottom = atBottom() }, { passive: true })
      if (state.atBottom) scroller.scrollTop = scroller.scrollHeight
    })
  }

  return box
}
