/**
 * 底部输入条 + 会话管理。
 *
 * 一个按钮两种身份：空闲时「发送」，运行中变「停止」。
 * 消息流由右侧视图渲染（数据源是 transcript.jsonl，历史和实时统一）。
 */
import {
  hasRuntime, onSessionLine, sessionSend, sessionStart, sessionStatus, sessionStop,
} from '../core/ipc'
import type { BridgeEvent, SessionConfig, SessionStarted } from '../core/types'
import { saveAttachment } from '../core/ipc'
import { icon } from '../ui/icon'

export interface ComposerOptions {
  /** 每次启动会话时现取：不同分组用不同工作区 */
  getConfig(): SessionConfig
  /** 每条桥事件（上层用来刷新右侧 / 更新状态） */
  onEvent(ev: BridgeEvent): void
  /** 会话启动成功 */
  onStarted(s: SessionStarted): void
  /** 发出一条用户消息（上层用它给新会话起标题） */
  onUserMessage(text: string): void
  /** 会话结束（finished / fatal / 手动停） */
  onStopped(run: string | null): void
}

export interface Composer {
  footer: HTMLElement
  /** 当前活跃的会话（没有则 null） */
  activeRun(): string | null
  /** 停掉会话 */
  stop(): Promise<void>
  /** 把焦点给输入框 */
  focus(): void
}

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K, cls?: string, text?: string,
): HTMLElementTagNameMap[K] {
  const n = document.createElement(tag)
  if (cls) n.className = cls
  if (text !== undefined) n.textContent = text
  return n
}

/** Tauri 的 invoke 失败时抛的是**字符串**，不是 Error。 */
export function errMsg(e: unknown): string {
  if (e instanceof Error) return e.message
  if (typeof e === 'string') return e
  try {
    // JSON.stringify(undefined) 返回 undefined（不是字符串），要兜住
    const j = JSON.stringify(e)
    return j === undefined ? String(e) : j
  } catch {
    return String(e)
  }
}

export function renderComposer(opts: ComposerOptions): Composer {
  const footer = el('footer', 'chat-input')

  const input = el('textarea')
  input.rows = 3
  input.placeholder = '说点什么…（Enter 发送 / Shift+Enter 换行）'

  // 附件：选中的文件先落到工作区，再作为消息的一部分发出去
  const attachBtn = el('button', 'attach-btn')
  attachBtn.title = '添加文件到工作区'
  attachBtn.append(icon('attach', { size: 14 }))
  const fileInput = document.createElement('input')
  fileInput.type = 'file'
  fileInput.multiple = true
  fileInput.style.display = 'none'
  footer.append(attachBtn, fileInput)

  const pending: string[] = []             // 已落到工作区的附件名

  attachBtn.addEventListener('click', () => fileInput.click())
  fileInput.addEventListener('change', () => {
    const files = Array.from(fileInput.files ?? [])
    fileInput.value = ''                    // 允许重复选同一个文件
    void addFiles(files)
  })

  async function addFiles(files: File[]): Promise<void> {
    if (files.length === 0) return
    if (!hasRuntime()) {
      showError('没有运行时，加不了文件')
      return
    }
    for (const f of files) {
      try {
        const buf = new Uint8Array(await f.arrayBuffer())
        // 大文件挡一下（64MB），base64 传输太费
        if (buf.byteLength > 64 * 1024 * 1024) {
          showError('文件太大（>64MB）：' + f.name)
          continue
        }
        let binary = ''
        for (let i = 0; i < buf.byteLength; i += 1) binary += String.fromCharCode(buf[i]!)
        const saved = await saveAttachment(opts.getConfig().workdir, f.name, btoa(binary))
        pending.push(saved.split(/[\/]/).pop() ?? f.name)
        showAttachments()
      } catch (e) {
        showError('加文件失败：' + errMsg(e))
      }
    }
  }

  function showAttachments(): void {
    if (pending.length === 0) {
      hint.textContent = ''
      return
    }
    hint.textContent = '已加入工作区：' + pending.join('、')
    hint.classList.remove('is-error')
  }

  const sendBtn = el('button', 'primary')
  const hint = el('div', 'chat-hint')      // 只在出错时冒一行，平时不占位

  footer.append(input, sendBtn, hint)

  let current: SessionStarted | null = null
  let running = false

  /** 一个按钮两种身份：空闲=发送，运行中=停止。 */
  function setRunning(on: boolean): void {
    running = on
    sendBtn.replaceChildren(
      icon(on ? 'close' : 'send', { size: 13 }),
      document.createTextNode(on ? ' 停止' : ' 发送'),
    )
    sendBtn.classList.toggle('stop', on)
    sendBtn.title = on ? '停止这次运行' : '发送'
  }

  function showError(msg: string): void {
    hint.textContent = msg
    hint.classList.add('is-error')
    window.setTimeout(() => {
      if (hint.textContent === msg) {
        hint.textContent = ''
        hint.classList.remove('is-error')
      }
    }, 6000)
  }

  /** 启动会话；旧会话若已死自动清理。 */
  async function ensureStarted(): Promise<boolean> {
    if (current) return true
    if (!hasRuntime()) {
      showError('没有 Tauri 运行时，对话不可用')
      return false
    }
    // 不在前端拦 key：引擎会读自己的 .cici/config.json 或环境变量；
    // 真缺 key 时引擎会立刻 fatal，错误会显示在输入框下面。
    for (let attempt = 0; attempt < 2; attempt++) {
      try {
        const s = await sessionStart(opts.getConfig())
        current = s
        opts.onStarted(s)
        setRunning(true)
        return true
      } catch (e) {
        const msg = errMsg(e)
        if (attempt === 0 && msg.includes('已有会话')) {
          await sessionStop().catch(() => {})
          continue
        }
        showError('启动失败：' + msg)
        return false
      }
    }
    return false
  }

  async function submit(): Promise<void> {
    const text = input.value.trim()
    if (!text) return
    if (!(await ensureStarted())) return
    input.value = ''
    opts.onUserMessage(text)
    pending.length = 0
    hint.textContent = ''
    try {
      await sessionSend(text)
      setRunning(true)
    } catch (e) {
      showError('发送失败：' + errMsg(e))
    }
  }

  async function stop(): Promise<void> {
    const run = current?.run ?? null
    await sessionStop().catch(() => {})
    current = null
    setRunning(false)
    opts.onStopped(run)
  }

  // 运行中点按钮 = 停止；空闲时 = 发送
  sendBtn.addEventListener('click', () => {
    if (running) void stop()
    else void submit()
  })

  // 回车始终是发送（运行中也能继续把话排进队列）
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      void submit()
    }
  })

  void onSessionLine((ev) => {
    opts.onEvent(ev)

    // fatal 必须把原因说出来——否则用户只看到「没反应」
    if (ev.kind === 'fatal') {
      const d = (ev.data ?? {}) as Record<string, unknown>
      showError('引擎报错：' + String(d.error ?? '未知错误'))
    }
    // 引擎自己打的 stderr 也冒出来（安装包模式下这是唯一的线索来源）
    if (ev.kind === 'stderr') {
      const text = String(ev.data ?? '').trim()
      if (text) showError(text)
    }

    if (ev.kind === 'awaiting_input') setRunning(false)
    if (ev.kind === 'finished' || ev.kind === 'fatal') {
      setRunning(false)
      const run = current?.run ?? null
      current = null
      opts.onStopped(run)
    }
  })

  // 挂载时同步 Rust 侧状态（前端重载后 UI 会丢，Rust 还记着）
  if (hasRuntime()) {
    void sessionStatus().then((s) => {
      if (s) {
        current = s
        opts.onStarted(s)
        setRunning(true)
      }
    }).catch(() => {})
  }

  setRunning(false)

  return {
    footer,
    activeRun: () => current?.run ?? null,
    stop,
    focus: () => input.focus(),
  }
}
