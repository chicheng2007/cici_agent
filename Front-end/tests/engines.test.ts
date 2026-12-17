/** 引擎归一化 + 事件投影的单元测试（纯函数，不碰 Tauri）。 */
import { describe, expect, it } from 'vitest'

import { ENGINES, getEngine } from '../src/engines'
import { project } from '../src/views/trajectory'
import type { TranscriptRow } from '../src/core/types'

describe('引擎归一化', () => {
  it('cc 用 challenge 做标题、hint_name 做副标题', () => {
    const run = ENGINES.cc.normalize('misc9-A-r0', {
      challenge: 'misc9', model: 'deepseek-flash', hint_name: 'A',
      ok: true, reason: 'success', steps: 17, elapsed_s: 98.1,
      cost: 0.2081, cache_hit_rate: 0.927, suspicious: false,
    })
    expect(run.title).toBe('misc9')
    expect(run.subtitle).toBe('档位 A · deepseek-flash')
    expect(run.ok).toBe(true)
    expect(run.steps).toBe(17)
  })

  it('cc 把 suspicious 透传出来', () => {
    const run = ENGINES.cc.normalize('x', { suspicious: true, ok: true })
    expect(run.suspicious).toBe(true)
  })

  it('ncc 用 task 做标题并截断', () => {
    const long = '把 data.csv 转成 out.json，' + '要求很多'.repeat(20)
    const run = ENGINES.ncc.normalize('t1', {
      task: long, model: 'deepseek-flash', reason: 'success', cost: 0.01,
    })
    expect(run.title.length).toBeLessThanOrEqual(61)
    expect(run.title.endsWith('…')).toBe(true)
    expect(run.ok).toBe(true)     // 只有 reason=success 也算 ok
  })

  it('ncc 把 check_cmd 放进副标题', () => {
    const run = ENGINES.ncc.normalize('t1', {
      task: '写个文件', check_cmd: 'test -f out.txt', reason: 'answer',
    })
    expect(run.subtitle).toContain('test -f out.txt')
  })

  it('缺字段不炸', () => {
    const run = ENGINES.ncc.normalize('t1', {})
    expect(run.steps).toBe(0)
    expect(run.cost).toBe(0)
    expect(run.ok).toBe(false)
    expect(run.answer).toBeNull()
  })

  it('getEngine 未知 id 回落到 cc', () => {
    expect(getEngine('nope').id).toBe('cc')
    expect(getEngine('ncc').id).toBe('ncc')
  })
})

describe('事件投影', () => {
  const row = (kind: string, step: number, data: unknown): TranscriptRow =>
    ({ kind, step, data } as TranscriptRow)

  it('assistant 消息渲染成一行摘要', () => {
    const cell = project(row('message', 3, {
      role: 'assistant', content: '我来看看文件\n第二行',
    }), 1)
    expect(cell?.kind).toBe('assistant')
    expect(cell?.text).toBe('我来看看文件')
    expect(cell?.timeSeconds).toBeNull()     // 未知不是 0
  })

  it('assistant 只有 tool_calls 时显示 → 工具名', () => {
    const cell = project(row('message', 4, {
      role: 'assistant', content: null,
      tool_calls: [{ function: { name: 'exec' } }],
    }), 2)
    expect(cell?.text).toBe('→ exec')
  })

  it('tool 消息识别工具失败', () => {
    const cell = project(row('message', 5, {
      role: 'tool', content: '工具内部错误: RuntimeError: boom', tool_call_id: 'c1',
    }), 3)
    expect(cell?.kind).toBe('tool')
    expect(cell?.isError).toBe(true)
  })

  it('escape / stagnation / fatal / done 各自成形', () => {
    expect(project(row('escape', 8, { text: '【提示】试试 XOR' }), 1)?.kind).toBe('escape')
    expect(project(row('stagnation', 9, { streak: 4 }), 2)?.text).toContain('4')
    expect(project(row('fatal', 10, { error: 'empty answer' }), 3)?.isError).toBe(true)
    expect(project(row('done', 11, { reason: 'success' }), 4)?.text).toContain('success')
  })

  it('无关事件被丢弃', () => {
    expect(project(row('step_start', 1, {}), 1)).toBeNull()
    expect(project(row('metering_gap', 2, {}), 2)).toBeNull()
  })
})
