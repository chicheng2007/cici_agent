/**
 * 事件投影（project）的全分支。
 *
 * 这是「transcript 行 → 视图单元格」的唯一入口，漏一个分支就少显示一类事件。
 */
import { describe, expect, it } from 'vitest'

// trajectory 依赖 ipc 与 mock-transcript，project 本身是纯函数
import { project } from '../src/views/trajectory'
import type { TranscriptRow } from '../src/core/types'

const row = (kind: string, step: number, data: unknown): TranscriptRow =>
  ({ kind, step, data } as TranscriptRow)

describe('事件投影全分支', () => {
  it('user 消息：首行做摘要，全文进 detail', () => {
    const c = project(row('message', 0, { role: 'user', content: '第一行\n第二行' }), 1)
    expect(c?.kind).toBe('user')
    expect(c?.text).toBe('第一行')
    expect(c?.inputDetail).toBe('第一行\n第二行')
    expect(c?.timeSeconds).toBeNull()
  })

  it('assistant 有内容：首行摘要 + 全文 detail', () => {
    const c = project(row('message', 1, { role: 'assistant', content: '结论\n细节' }), 2)
    expect(c?.kind).toBe('assistant')
    expect(c?.text).toBe('结论')
    expect(c?.outputDetail).toBe('结论\n细节')
  })

  it('assistant 只有 tool_calls：显示 → 工具名', () => {
    const c = project(row('message', 1, {
      role: 'assistant', content: null,
      tool_calls: [{ function: { name: 'exec' } }, { function: { name: 'read_file' } }],
    }), 3)
    expect(c?.text).toBe('→ exec, read_file')
  })

  it('tool 消息：首行摘要 + 全文 + 错误识别', () => {
    const ok = project(row('message', 2, {
      role: 'tool', content: '$ ls\na.txt', tool_call_id: 'c1',
    }), 4)
    expect(ok?.kind).toBe('tool')
    expect(ok?.text).toBe('$ ls')
    expect(ok?.isError).toBe(false)

    const bad = project(row('message', 3, {
      role: 'tool', content: '工具内部错误: boom', tool_call_id: 'c2',
    }), 5)
    expect(bad?.isError).toBe(true)

    const refused = project(row('message', 4, {
      role: 'tool', content: '拒绝：路径越界', tool_call_id: 'c3',
    }), 6)
    expect(refused?.isError).toBe(true)
  })

  it('reasoning：摘要 120 字，全文进 detail', () => {
    const long = 'x'.repeat(300)
    const c = project(row('reasoning', 1, { text: long }), 7)
    expect(c?.kind).toBe('reasoning')
    expect(c?.text.length).toBe(120)
    expect(c?.outputDetail).toBe(long)
  })

  it('escape / stagnation / budget / fatal / done 各自成形', () => {
    expect(project(row('escape', 8, { text: '【提示】试试 XOR' }), 1)?.kind).toBe('escape')
    expect(project(row('stagnation', 9, { streak: 4 }), 2)?.text).toContain('4')
    const budget = project(row('budget', 10, { limit: 'cost' }), 3)
    expect(budget?.isError).toBe(true)
    expect(budget?.text).toContain('cost')
    expect(project(row('fatal', 11, { error: 'empty answer' }), 4)?.isError).toBe(true)
    expect(project(row('done', 12, { reason: 'success' }), 5)?.text).toContain('success')
  })

  it('无关事件返回 null', () => {
    for (const k of ['step_start', 'tool_end', 'metering_gap', 'assistant', 'healed']) {
      expect(project(row(k, 1, {}), 1), k).toBeNull()
    }
  })

  it('缺字段不崩', () => {
    for (const data of [null, undefined, {}, { role: 'unknown' }]) {
      expect(() => project(row('message', 1, data), 1)).not.toThrow()
    }
  })
})
