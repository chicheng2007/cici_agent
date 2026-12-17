/**
 * 主界面状态机：选中 / 运行中 / 新建 / 结束 的流转。
 *
 * 这里不碰 Tauri——ipc 全 mock，只验证「点了之后状态和 DOM 对不对」。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'

const sessionHandlers: Array<(ev: { kind: string; step?: number; data?: unknown }) => void> = []

vi.mock('../src/core/ipc', () => ({
  hasRuntime: () => true,
  MOCK_RUNS: [
    {
      id: 'misc9-A-r0', model: 'deepseek-flash', ok: true, reason: 'success',
      steps: 17, elapsedS: 98.1, cost: 0.2081, cacheHitRate: 0.927,
      title: 'misc9', subtitle: '档位 A', suspicious: false,
      answer: 'flag{x}', error: null, raw: {},
    },
  ],
  listRuns: vi.fn(async () => []),
  readTranscript: vi.fn(async () => ({ lines: [], nextBytes: 0, eof: true })),
  defaultRoot: vi.fn(async () => 'D:/piwork/agent'),
  sessionStart: vi.fn(async () => ({
    run: 'desktop-123', workspace: 'D:/piwork/workspace', model: 'deepseek-flash',
  })),
  sessionSend: vi.fn(async () => {}),
  sessionStop: vi.fn(async () => true),
  sessionStatus: vi.fn(async () => null),
  onSessionLine: vi.fn(async (h: (ev: unknown) => void) => {
    sessionHandlers.push(h as never)
    return () => {}
  }),
  deleteRun: vi.fn(),
  archiveRun: vi.fn(),
  revealRun: vi.fn(),
}))

vi.mock('../src/mock-transcript', () => ({
  MOCK_TRANSCRIPT: [JSON.stringify({ kind: 'message', step: 0, data: { role: 'user', content: '你好' } })],
}))

import { renderComposer } from '../src/views/composer'

const config = { ciciRoot: 'D:/piwork/agent', workdir: 'D:/piwork/workspace', apiKey: 'sk-test' }

beforeEach(() => {
  document.body.replaceChildren()
  sessionHandlers.length = 0
})

describe('输入条的会话状态机', () => {
  it('没配 key 也启动引擎（key 由引擎自己的 config 决定）', async () => {
    const started: string[] = []
    const c = renderComposer({
      getConfig: () => ({ ciciRoot: 'x', workdir: 'y' }),   // 没有 apiKey
      onEvent: () => {}, onStarted: (s) => started.push(s.run), onUserMessage: () => {}, onStopped: () => {},
    })
    const input = c.footer.querySelector('textarea') as HTMLTextAreaElement
    input.value = '你好'
    ;(c.footer.querySelector('button.primary') as HTMLButtonElement).click()
    await vi.waitFor(() => {
      expect(started).toEqual(['desktop-123'])
    })
    expect(c.activeRun()).toBe('desktop-123')
  })

  it('未启动时按钮是「发送」，activeRun 为 null', () => {
    const c = renderComposer({
      getConfig: () => config, onEvent: () => {}, onStarted: () => {}, onUserMessage: () => {}, onStopped: () => {},
    })
    expect(c.activeRun()).toBeNull()
    const btn = c.footer.querySelector('button.primary') as HTMLButtonElement
    expect(btn.textContent).toContain('发送')
    expect(btn.classList.contains('stop')).toBe(false)
  })

  it('发送后启动会话并回调 onStarted', async () => {
    const started: string[] = []
    const c = renderComposer({
      getConfig: () => config,
      onEvent: () => {},
      onStarted: (s) => started.push(s.run),
      onUserMessage: () => {},
      onStopped: () => {},
    })
    const input = c.footer.querySelector('textarea') as HTMLTextAreaElement
    input.value = '你好'
    ;(c.footer.querySelector('button.primary') as HTMLButtonElement).click()

    await vi.waitFor(() => {
      expect(started).toEqual(['desktop-123'])
    })
    expect(c.activeRun()).toBe('desktop-123')
  })

  it('收到 awaiting_input 后停止键恢复可用（等下一句）', async () => {
    const c = renderComposer({
      getConfig: () => config, onEvent: () => {}, onStarted: () => {}, onUserMessage: () => {}, onStopped: () => {},
    })
    const input = c.footer.querySelector('textarea') as HTMLTextAreaElement
    input.value = '你好'
    ;(c.footer.querySelector('button.primary') as HTMLButtonElement).click()

    await vi.waitFor(() => expect(c.activeRun()).toBe('desktop-123'))
    const btn = c.footer.querySelector('button.primary') as HTMLButtonElement
    expect(btn.textContent).toContain('停止')      // 运行中变停止
    expect(btn.classList.contains('stop')).toBe(true)

    for (const h of sessionHandlers) h({ kind: 'awaiting_input', step: 1 })
    expect(btn.textContent).toContain('发送')      // 等下一句时变回发送
    expect(btn.classList.contains('stop')).toBe(false)
  })

  it('finished 后清空 activeRun 并回调 onStopped', async () => {
    const stopped: Array<string | null> = []
    const c = renderComposer({
      getConfig: () => config, onEvent: () => {}, onStarted: () => {},
      onStopped: (run) => stopped.push(run),
      onUserMessage: () => {},
    })
    const input = c.footer.querySelector('textarea') as HTMLTextAreaElement
    input.value = '你好'
    ;(c.footer.querySelector('button.primary') as HTMLButtonElement).click()
    await vi.waitFor(() => expect(c.activeRun()).toBe('desktop-123'))

    for (const h of sessionHandlers) h({ kind: 'finished', data: { steps: 3, cost: 0.01 } })
    await vi.waitFor(() => expect(stopped).toEqual(['desktop-123']))
    expect(c.activeRun()).toBeNull()
  })

  it('每条事件都转给 onEvent', async () => {
    const seen: string[] = []
    const c = renderComposer({
      getConfig: () => config, onEvent: (ev) => seen.push(ev.kind), onStarted: () => {}, onUserMessage: () => {}, onStopped: () => {},
    })
    const input = c.footer.querySelector('textarea') as HTMLTextAreaElement
    input.value = '你好'
    ;(c.footer.querySelector('button.primary') as HTMLButtonElement).click()
    await vi.waitFor(() => expect(c.activeRun()).toBe('desktop-123'))

    for (const h of sessionHandlers) {
      h({ kind: 'tool_start', step: 1, data: { name: 'exec' } })
      h({ kind: 'assistant', step: 1, data: { content: '好' } })
    }
    expect(seen).toContain('tool_start')
    expect(seen).toContain('assistant')
  })
})
