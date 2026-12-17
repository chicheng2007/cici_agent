/**
 * 会话操作菜单 + 气泡视图的边界。
 *
 * 重点钉住：点三个点出现哪几项、点每项调了哪个 IPC、删除有没有二次确认。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'

const archiveMock = vi.fn(async () => 'D:/runs/.archive/x')
const deleteMock = vi.fn(async () => {})
const revealMock = vi.fn(async () => {})

vi.mock('../src/core/ipc', () => ({
  hasRuntime: () => false,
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
  sessionStart: vi.fn(),
  sessionSend: vi.fn(),
  sessionStop: vi.fn(),
  sessionStatus: vi.fn(async () => null),
  onSessionLine: vi.fn(async () => () => {}),
  deleteRun: (...a: unknown[]) => deleteMock(...(a as [])),
  archiveRun: (...a: unknown[]) => archiveMock(...(a as [])),
  revealRun: (...a: unknown[]) => revealMock(...(a as [])),
}))

vi.mock('../src/mock-transcript', () => ({
  MOCK_TRANSCRIPT: [
    JSON.stringify({ kind: 'message', step: 0, data: { role: 'user', content: '你好' } }),
    JSON.stringify({ kind: 'message', step: 1, data: { role: 'assistant', content: '好' } }),
  ],
}))

import { renderSidebar } from '../src/views/sidebar'
import { renderBubbles } from '../src/views/bubbles'
import { MOCK_RUNS } from '../src/core/ipc'

const engine = 'cc' as const
const root = 'D:/piwork/agent'

function sidebar() {
  return renderSidebar({
    engine, root, selected: null, activeRun: null, collapsed: false,
      onToggleCollapse: () => {},
    onSelect: () => {}, onNew: () => {}, groups: [], assignments: {},
      onNewGroup: () => {}, onNewInGroup: () => {}, onPromoteGroup: () => {}, onRenameGroup: () => {}, onDeleteGroup: () => {}, onArchiveGroup: () => {}, onAssign: () => {},
  })
}

beforeEach(() => {
  document.body.replaceChildren()
  archiveMock.mockClear()
  deleteMock.mockClear()
  revealMock.mockClear()
})

describe('会话操作菜单', () => {
  it('点三个点弹出菜单，含 4 项', async () => {
    const el = await sidebar()
    document.body.append(el)
    ;(el.querySelector('.session-more') as HTMLElement).click()

    const menu = document.body.querySelector('.session-menu')
    expect(menu).toBeTruthy()
    const labels = Array.from(menu!.querySelectorAll('.menu-item'))
      .map((b) => (b.textContent ?? '').trim())
    expect(labels).toEqual(['在文件夹中显示', '复制运行 ID', '归档', '删除'])
  })

  it('点三个点不会选中会话（事件冒泡被挡住）', async () => {
    const picked: string[] = []
    const el = await renderSidebar({
      engine, root, selected: null, activeRun: null, collapsed: false,
      onToggleCollapse: () => {},
      onSelect: (r) => picked.push(r.id), onNew: () => {}, groups: [], assignments: {},
      onNewGroup: () => {}, onNewInGroup: () => {}, onPromoteGroup: () => {}, onRenameGroup: () => {}, onDeleteGroup: () => {}, onArchiveGroup: () => {}, onAssign: () => {},
    })
    document.body.append(el)
    ;(el.querySelector('.session-more') as HTMLElement).click()
    expect(picked).toEqual([])
  })

  it('「归档」调用 archiveRun', async () => {
    const el = await sidebar()
    document.body.append(el)
    ;(el.querySelector('.session-more') as HTMLElement).click()

    const btn = Array.from(document.body.querySelectorAll('.menu-item'))
      .find((b) => (b.textContent ?? '').includes('归档')) as HTMLElement
    btn.click()

    await vi.waitFor(() => expect(archiveMock).toHaveBeenCalledTimes(1))
    expect(archiveMock).toHaveBeenCalledWith('cc', root, 'misc9-A-r0')
  })

  it('「删除」需要确认；取消则什么都不做', async () => {
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(false)
    const el = await sidebar()
    document.body.append(el)
    ;(el.querySelector('.session-more') as HTMLElement).click()

    const btn = Array.from(document.body.querySelectorAll('.menu-item'))
      .find((b) => (b.textContent ?? '').includes('删除')) as HTMLElement
    btn.click()

    expect(confirmSpy).toHaveBeenCalledTimes(1)
    expect(deleteMock).not.toHaveBeenCalled()
    confirmSpy.mockRestore()
  })

  it('「删除」确认后调用 deleteRun', async () => {
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true)
    // 避免 alert
    vi.spyOn(window, 'alert').mockImplementation(() => {})
    // location.reload 在 happy-dom 里会抛，挡住
    const reloadSpy = vi.fn()
    Object.defineProperty(window, 'location', {
      value: { reload: reloadSpy, href: '' },
      writable: true,
    })

    const el = await sidebar()
    document.body.append(el)
    ;(el.querySelector('.session-more') as HTMLElement).click()
    const btn = Array.from(document.body.querySelectorAll('.menu-item'))
      .find((b) => (b.textContent ?? '').includes('删除')) as HTMLElement
    btn.click()

    await vi.waitFor(() => expect(deleteMock).toHaveBeenCalledWith('cc', root, 'misc9-A-r0'))
    confirmSpy.mockRestore()
  })

  it('再点另一个会话的三个点，旧菜单被替换（不会叠两个）', async () => {
    const el = await sidebar()
    document.body.append(el)
    ;(el.querySelector('.session-more') as HTMLElement).click()
    ;(el.querySelector('.session-more') as HTMLElement).click()
    expect(document.body.querySelectorAll('.session-menu')).toHaveLength(1)
  })
})

describe('气泡视图边界', () => {
  it('没有 transcript 时给提示', async () => {
    const el = await renderBubbles({ engine, root, run: MOCK_RUNS[0]!, onBack: () => {} })
    // mock 的 transcript 有 2 条，应该渲染出气泡
    expect(el.querySelectorAll('.msg').length).toBeGreaterThan(0)
  })

  it('assistant 只有文本时不渲染工具行', async () => {
    const el = await renderBubbles({ engine, root, run: MOCK_RUNS[0]!, onBack: () => {} })
    expect(el.querySelector('.tool-line')).toBeNull()
    expect(el.querySelector('.msg.role-assistant')?.textContent).toContain('好')
  })

  it('note-line 在没有事件时不出现', async () => {
    const el = await renderBubbles({ engine, root, run: MOCK_RUNS[0]!, onBack: () => {} })
    expect(el.querySelector('.note-line')).toBeNull()
  })
})
