/**
 * 边界：空数据、坏行、超大内容。
 *
 * 这些是「真跑起来才会遇到」的情况，全在视图层和投影层兜。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'

// 每个用例用 vi.resetModules + doMock 换 transcript 内容
const MOCK_RUN = {
  id: 'r1', model: 'm', ok: true, reason: 'success', steps: 1,
  elapsedS: 1, cost: 0.01, cacheHitRate: 0.5, title: 't', subtitle: '',
  suspicious: false, answer: null, error: null, raw: {},
}

function mockWith(lines: string[]) {
  vi.resetModules()
  vi.doMock('../src/core/ipc', () => ({
    hasRuntime: () => false,
    MOCK_RUNS: [MOCK_RUN],
    listRuns: vi.fn(async () => []),
    readTranscript: vi.fn(async () => ({ lines: [], nextBytes: 0, eof: true })),
    defaultRoot: vi.fn(async () => ''),
    sessionStart: vi.fn(), sessionSend: vi.fn(), sessionStop: vi.fn(),
    sessionStatus: vi.fn(async () => null),
    onSessionLine: vi.fn(async () => () => {}),
    deleteRun: vi.fn(), archiveRun: vi.fn(), revealRun: vi.fn(),
  }))
  vi.doMock('../src/mock-transcript', () => ({ MOCK_TRANSCRIPT: lines }))
}

beforeEach(() => {
  document.body.replaceChildren()
})

describe('空与坏数据', () => {
  it('空 transcript：气泡视图给提示，不崩', async () => {
    mockWith([])
    const { renderBubbles } = await import('../src/views/bubbles')
    const el = await renderBubbles({
      engine: 'cc', root: '', run: MOCK_RUN, onBack: () => {},
    })
    expect(el.querySelector('.hint')?.textContent).toContain('没有可显示的内容')
    expect(el.querySelectorAll('.msg')).toHaveLength(0)
  })

  it('坏行（写入中的半行）被跳过，其它行照常渲染', async () => {
    mockWith([
      JSON.stringify({ kind: 'message', step: 0, data: { role: 'user', content: '第一句' } }),
      '{"kind":"message","step":1,"data":{"role":"assis',   // 截断
      JSON.stringify({ kind: 'message', step: 2, data: { role: 'assistant', content: '答' } }),
    ])
    const { renderBubbles } = await import('../src/views/bubbles')
    const el = await renderBubbles({
      engine: 'cc', root: '', run: MOCK_RUN, onBack: () => {},
    })
    expect(el.querySelectorAll('.msg')).toHaveLength(2)
  })

  it('全空 transcript 的轨迹视图也不崩', async () => {
    mockWith([])
    const { renderTrajectory } = await import('../src/views/trajectory')
    const el = await renderTrajectory({
      engine: 'cc', root: '', run: MOCK_RUN, onBack: () => {},
    })
    expect(el.textContent).toContain('没有可显示的事件')
  })

  it('data 为 null 的事件行不崩', async () => {
    mockWith([
      JSON.stringify({ kind: 'message', step: 0, data: null }),
      JSON.stringify({ kind: 'escape', step: 1, data: null }),
      JSON.stringify({ kind: 'message', step: 2, data: { role: 'user', content: 'ok' } }),
    ])
    const { renderBubbles } = await import('../src/views/bubbles')
    const el = await renderBubbles({
      engine: 'cc', root: '', run: MOCK_RUN, onBack: () => {},
    })
    expect(el.querySelectorAll('.msg').length).toBeGreaterThanOrEqual(1)
  })

  it('超长单行不会把页面撑爆（投影时截断到 120 字）', async () => {
    const huge = 'x'.repeat(50000)
    mockWith([
      JSON.stringify({ kind: 'message', step: 0, data: { role: 'user', content: huge } }),
    ])
    const { renderBubbles } = await import('../src/views/bubbles')
    const el = await renderBubbles({
      engine: 'cc', root: '', run: MOCK_RUN, onBack: () => {},
    })
    const text = el.querySelector('.msg-text')?.textContent ?? ''
    expect(text.length).toBe(120)
  })

  it('工具结果超长时详情可展开（不截断 detail）', async () => {
    const big = 'y'.repeat(5000)
    mockWith([
      JSON.stringify({ kind: 'message', step: 0, data: { role: 'user', content: 'q' } }),
      JSON.stringify({
        kind: 'message', step: 1,
        data: { role: 'tool', tool_call_id: 'c1', content: big },
      }),
    ])
    const { renderBubbles } = await import('../src/views/bubbles')
    const el = await renderBubbles({
      engine: 'cc', root: '', run: MOCK_RUN, onBack: () => {},
    })
    const pre = el.querySelector('.tool-line pre')
    expect(pre?.textContent?.length).toBe(5000)
  })
})
