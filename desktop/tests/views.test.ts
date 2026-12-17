/**
 * 视图层静态验证：不点界面，直接检查渲染出来的 DOM 结构。
 *
 * 这里钉住的是「长了哪些元素、带什么 class / data 属性」——
 * 之前「三个点不显示」那类问题就是结构问题，测试能抓到。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'

// 视图模块会 import ipc；在测试里挡掉真实 invoke
vi.mock('../src/core/ipc', () => ({
  hasRuntime: () => false,
  MOCK_RUNS: [
    {
      id: 'misc9-A-r0', model: 'deepseek-flash', ok: true, reason: 'success',
      steps: 17, elapsedS: 98.1, cost: 0.2081, cacheHitRate: 0.927,
      title: 'misc9', subtitle: '档位 A', suspicious: false,
      answer: 'flag{x}', error: null, raw: {},
    },
    {
      id: 'misc11-A', model: 'deepseek-flash', ok: false, reason: 'steps',
      steps: 30, elapsedS: 200, cost: 0.44, cacheHitRate: 0.5,
      title: 'misc11', subtitle: '档位 A', suspicious: true,
      answer: null, error: null, raw: {},
    },
  ],
  listRuns: vi.fn(async () => []),
  readTranscript: vi.fn(async () => ({ lines: [], nextBytes: 0, eof: true })),
  defaultRoot: vi.fn(async () => 'D:/piwork/agent'),
  sessionStart: vi.fn(),
  sessionSend: vi.fn(),
  sessionStop: vi.fn(),
  sessionStatus: vi.fn(async () => null),
  onSessionLine: vi.fn(async () => () => {}),
  deleteRun: vi.fn(),
  archiveRun: vi.fn(),
  revealRun: vi.fn(),
}))

vi.mock('../src/mock-transcript', () => ({
  MOCK_TRANSCRIPT: [
    JSON.stringify({ kind: 'message', step: 0, data: { role: 'user', content: '你好' } }),
    JSON.stringify({
      kind: 'message', step: 1,
      data: { role: 'assistant', content: '', tool_calls: [{ function: { name: 'exec' } }] },
    }),
    JSON.stringify({
      kind: 'message', step: 1,
      data: { role: 'tool', tool_call_id: 'c1', content: '工具内部错误: boom' },
    }),
    JSON.stringify({
      kind: 'message', step: 2,
      data: { role: 'assistant', content: '做完了' },
    }),
    JSON.stringify({ kind: 'escape', step: 3, data: { text: '【提示】试试 XOR' } }),
    JSON.stringify({ kind: 'done', step: 3, data: { reason: 'success' } }),
  ],
}))

import { renderSidebar } from '../src/views/sidebar'
import { renderBubbles } from '../src/views/bubbles'
import { errMsg } from '../src/views/composer'
import { MOCK_RUNS } from '../src/core/ipc'

const engine = 'cc' as const
const root = 'D:/piwork/agent'

beforeEach(() => {
  document.body.replaceChildren()
  localStorage.clear()
})

describe('左栏会话列表', () => {
  it('每个会话都有三个点按钮和 data-run', async () => {
    const el = await renderSidebar({
      engine, root, selected: null, activeRun: null, collapsed: false,
      onToggleCollapse: () => {},
      onSelect: () => {}, onNew: () => {}, groups: [], assignments: {},
      onNewGroup: () => {}, onNewInGroup: () => {}, onPromoteGroup: () => {}, onRenameGroup: () => {}, onDeleteGroup: () => {}, onArchiveGroup: () => {}, onAssign: () => {},
    })
    const sessions = el.querySelectorAll('.session')
    expect(sessions).toHaveLength(MOCK_RUNS.length)

    for (const s of Array.from(sessions)) {
      expect(s.getAttribute('data-run')).toBeTruthy()
      const more = s.querySelector('.session-more')
      expect(more, '缺少三个点按钮').toBeTruthy()
    }
  })

  it('三个点带 svg 图标（不是空按钮）', async () => {
    const el = await renderSidebar({
      engine, root, selected: null, activeRun: null, collapsed: false,
      onToggleCollapse: () => {},
      onSelect: () => {}, onNew: () => {}, groups: [], assignments: {},
      onNewGroup: () => {}, onNewInGroup: () => {}, onPromoteGroup: () => {}, onRenameGroup: () => {}, onDeleteGroup: () => {}, onArchiveGroup: () => {}, onAssign: () => {},
    })
    const more = el.querySelector('.session-more')
    expect(more?.querySelector('svg')).toBeTruthy()
  })

  it('标题用 session-name 包裹（这样省略号不会裁掉按钮）', async () => {
    const el = await renderSidebar({
      engine, root, selected: null, activeRun: null, collapsed: false,
      onToggleCollapse: () => {},
      onSelect: () => {}, onNew: () => {}, groups: [], assignments: {},
      onNewGroup: () => {}, onNewInGroup: () => {}, onPromoteGroup: () => {}, onRenameGroup: () => {}, onDeleteGroup: () => {}, onArchiveGroup: () => {}, onAssign: () => {},
    })
    const name = el.querySelector('.session-title .session-name')
    expect(name?.textContent).toBe('misc9')
  })

  it('选中 / 运行中有对应 class', async () => {
    const el = await renderSidebar({
      engine, root, selected: 'misc9-A-r0', activeRun: 'misc11-A', collapsed: false,
      onToggleCollapse: () => {},
      onSelect: () => {}, onNew: () => {}, groups: [], assignments: {},
      onNewGroup: () => {}, onNewInGroup: () => {}, onPromoteGroup: () => {}, onRenameGroup: () => {}, onDeleteGroup: () => {}, onArchiveGroup: () => {}, onAssign: () => {},
    })
    expect(el.querySelector('.session.selected')?.getAttribute('data-run')).toBe('misc9-A-r0')
    expect(el.querySelector('.session.active')?.getAttribute('data-run')).toBe('misc11-A')
  })

  it('点会话会回调 onSelect', async () => {
    const picked: string[] = []
    const el = await renderSidebar({
      engine, root, selected: null, activeRun: null, collapsed: false,
      onToggleCollapse: () => {},
      onSelect: (r) => picked.push(r.id), onNew: () => {}, groups: [], assignments: {},
      onNewGroup: () => {}, onNewInGroup: () => {}, onPromoteGroup: () => {}, onRenameGroup: () => {}, onDeleteGroup: () => {}, onArchiveGroup: () => {}, onAssign: () => {},
    })
    const first = el.querySelector('.session') as HTMLElement
    first.click()
    expect(picked).toEqual(['misc9-A-r0'])
  })

  it('+ 按钮会回调 onNew', async () => {
    let called = 0
    const el = await renderSidebar({
      engine, root, selected: null, activeRun: null, collapsed: false,
      onToggleCollapse: () => {},
      onSelect: () => {}, onNew: () => { called += 1 }, groups: [], assignments: {},
      onNewGroup: () => {}, onNewInGroup: () => {}, onPromoteGroup: () => {}, onRenameGroup: () => {}, onDeleteGroup: () => {}, onArchiveGroup: () => {}, onAssign: () => {},
    })
    // 标题栏现在有两个按钮：新建分组 / 新建对话，按 title 找
    const newChat = Array.from(el.querySelectorAll('.sidebar-new'))
      .find((b) => (b as HTMLElement).title === '新建对话') as HTMLElement
    newChat.click()
    expect(called).toBe(1)
  })
})

describe('气泡视图', () => {
  it('user / assistant 渲染成气泡，工具渲染成小字，事件渲染成提示', async () => {
    const el = await renderBubbles({
      engine, root,
      run: MOCK_RUNS[0]!,
      onBack: () => {},
    })
    expect(el.querySelector('.msg.role-user')?.textContent).toContain('你好')
    // 只有 tool_calls、没有正文的 assistant 不再单独占一行（下面直接是工具行）
    const asst = Array.from(el.querySelectorAll('.msg.role-assistant'))
    expect(asst.some((n) => (n.textContent ?? '').trim().startsWith('→'))).toBe(false)
    expect(el.querySelector('.tool-line')?.textContent).toContain('工具内部错误')
    expect(el.querySelector('.note-line')?.textContent).toContain('【提示】')
  })

  it('工具行带可展开的详情', async () => {
    const el = await renderBubbles({ engine, root, run: MOCK_RUNS[0]!, onBack: () => {} })
    const detail = el.querySelector('.tool-line .tool-detail')
    expect(detail).toBeTruthy()
    expect(detail?.querySelector('pre')?.textContent).toContain('工具内部错误')
  })

  it('只有 tool_calls 的助手行被跳过，工具行照常渲染', async () => {
    const el = await renderBubbles({ engine, root, run: MOCK_RUNS[0]!, onBack: () => {} })
    const asst = Array.from(el.querySelectorAll('.msg.role-assistant'))
    expect(asst.some((n) => (n.textContent ?? '').trim().startsWith('→'))).toBe(false)
    expect(el.querySelectorAll('.tool-line').length).toBeGreaterThan(0)
  })

  it('末尾有运行总结卡片', async () => {
    const el = await renderBubbles({ engine, root, run: MOCK_RUNS[0]!, onBack: () => {} })
    const card = el.querySelector('.done-card')
    expect(card).toBeTruthy()
    expect(card?.textContent).toContain('完成')
  })

  it('头部有返回按钮和统计', async () => {
    let back = 0
    const el = await renderBubbles({
      engine, root, run: MOCK_RUNS[0]!, onBack: () => { back += 1 },
    })
    const btn = el.querySelector('.bubbles-head button') as HTMLElement
    btn.click()
    expect(back).toBe(1)
    expect(el.querySelector('.bubbles-head')?.textContent).toContain('17 步')
  })
})

describe('错误处理', () => {
  it('errMsg 认字符串 / Error / 其它', () => {
    expect(errMsg('已有会话在跑')).toBe('已有会话在跑')
    expect(errMsg(new Error('boom'))).toBe('boom')
    expect(errMsg({ code: 1 })).toBe('{"code":1}')
    expect(errMsg(null)).toBe('null')
    expect(errMsg(undefined)).toBe('undefined')
  })
})

describe('思考过程折叠', () => {
  it('reasoning 事件渲染成可折叠的 details', async () => {
    const mod = await import('../src/mock-transcript')
    const orig = mod.MOCK_TRANSCRIPT.slice()
    mod.MOCK_TRANSCRIPT.push(JSON.stringify({
      kind: 'reasoning', step: 1, data: { text: '先看目录，再读文件。' },
    }))
    const el = await renderBubbles({ engine, root, run: MOCK_RUNS[0]!, onBack: () => {} })
    const think = el.querySelector('details.think')
    expect(think, '缺少思考块').toBeTruthy()
    expect(think?.querySelector('.think-summary')?.textContent).toBe('思考')
    expect(think?.querySelector('.think-body')?.textContent).toContain('先看目录')
    expect((think as HTMLDetailsElement).open).toBe(false)   // 默认折叠
    mod.MOCK_TRANSCRIPT.length = 0
    mod.MOCK_TRANSCRIPT.push(...orig)
  })
})

describe('尾部跟随', () => {
  it('渲染时在底部就贴到底；往上滑后不再跟', async () => {
    const mod = await import('../src/mock-transcript')
    const run = MOCK_RUNS[0]!
    const st = { atBottom: true }

    const el = await renderBubbles({ engine, root, run, scrollState: st, onBack: () => {} })
    // 真正滚动的是外层 .content（气泡容器撑高）
    const scroller = document.createElement('div')
    scroller.className = 'content'
    scroller.append(el)
    document.body.append(scroller)

    // happy-dom 没有真布局，scrollHeight 是 0；手动造一个可滚动的场景
    Object.defineProperty(scroller, 'scrollHeight', { value: 1000, configurable: true })
    Object.defineProperty(scroller, 'clientHeight', { value: 200, configurable: true })

    // 等 rAF：监听是在下一帧绑上去的
    await new Promise((r) => setTimeout(r, 30))

    // 模拟"用户在底部"：scrollTop 是 800
    scroller.scrollTop = 800
    scroller.dispatchEvent(new Event('scroll'))
    expect(st.atBottom).toBe(true)

    // 模拟"用户往上滑"：scrollTop 100，距底 700
    scroller.scrollTop = 100
    scroller.dispatchEvent(new Event('scroll'))
    expect(st.atBottom).toBe(false)

    // 滑回底部又恢复
    scroller.scrollTop = 800
    scroller.dispatchEvent(new Event('scroll'))
    expect(st.atBottom).toBe(true)

    void mod
  })
})
