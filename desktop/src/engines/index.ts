/**
 * 引擎注册表：程序内切换 cc（Cici CTF 版）/ ncc（Normal Cici 通用版）。
 *
 * 一个引擎负责三件事：
 *   1. 说明自己是什么（label / description）
 *   2. 把 summary.json 归一化成 RunSummary
 *   3. 提供默认根目录
 *
 * 新增引擎只要实现 Engine 接口并在 ENGINES 里注册。
 */
import type { EngineId, EngineInfo, RunSummary } from '../core/types'

export interface Engine extends EngineInfo {
  /** 引擎默认根目录（用户可在设置里覆盖） */
  defaultRoot(): string
  /** 把一条原始 summary.json 归一化 */
  normalize(runId: string, raw: Record<string, unknown>): RunSummary
}

function str(v: unknown, fallback = ''): string {
  return typeof v === 'string' ? v : fallback
}

function num(v: unknown, fallback = 0): number {
  return typeof v === 'number' && Number.isFinite(v) ? v : fallback
}

function bool(v: unknown): boolean {
  return v === true
}

// ---------- cc：Cici（CTF 版） ----------

const cc: Engine = {
  id: 'cc',
  label: 'Cici CTF（旧记录）',
  description: '只读查看旧 Cici CTF 版留下的 runs；当前 Rust 引擎不跑 CTF 流程',
  titleField: 'challenge',
  defaultRoot: () => '',

  normalize(runId, raw) {
    const hint = str(raw.hint_name) || str(raw.hint, 'A')
    return {
      id: runId,
      model: str(raw.model, '?'),
      ok: bool(raw.ok),
      reason: str(raw.reason, '?'),
      steps: num(raw.steps),
      elapsedS: num(raw.elapsed_s),
      cost: num(raw.cost),
      cacheHitRate: num(raw.cache_hit_rate),
      title: str(raw.challenge, runId),
      subtitle: `档位 ${hint} · ${str(raw.model, '?')}`,
      suspicious: bool(raw.suspicious),
      answer: typeof raw.answer === 'string' ? raw.answer : null,
      error: typeof raw.error === 'string' ? raw.error : null,
      raw,
    }
  },
}

// ---------- ncc：Normal Cici（通用版） ----------

const ncc: Engine = {
  id: 'ncc',
  label: 'Cici（Rust 引擎）',
  description: '当前引擎：任意任务 + 工具调用（list_dir / read_file / write_file / search / exec）',
  titleField: 'task',
  defaultRoot: () => '',

  normalize(runId, raw) {
    const task = str(raw.task).trim().replace(/\s+/g, ' ')
    const check = str(raw.check_cmd)
    return {
      id: runId,
      model: str(raw.model, '?'),
      ok: bool(raw.ok) || str(raw.reason) === 'success',
      reason: str(raw.reason, '?'),
      steps: num(raw.steps),
      elapsedS: num(raw.elapsed_s),
      cost: num(raw.cost),
      cacheHitRate: num(raw.cache_hit_rate),
      title: task ? (task.length > 60 ? `${task.slice(0, 60)}…` : task) : runId,
      subtitle: check ? `检查：${check.slice(0, 50)}` : str(raw.model, '?'),
      // 通用版没有越界概念，但保留字段以便将来统一
      suspicious: bool(raw.suspicious),
      answer: typeof raw.answer === 'string' ? raw.answer : null,
      error: typeof raw.error === 'string' ? raw.error : null,
      raw,
    }
  },
}

// ---------- 注册表 ----------

export const ENGINES: Readonly<Record<EngineId, Engine>> = { cc, ncc }

export const ENGINE_IDS: readonly EngineId[] = ['cc', 'ncc']

export function getEngine(id: string | null | undefined): Engine {
  if (id === 'ncc') return ncc
  return cc
}
