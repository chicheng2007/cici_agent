/**
 * 分区：API Keys。
 *
 * 按 provider 分别填；留空则退回引擎的 .cici/config.json（兼容旧 .env）。
 * key 存在浏览器 localStorage 里（明文）——这是本地桌面应用，
 * 但界面上要提示一句，别让人以为它加密了。
 */
import type { Settings } from '../store'
import type { Section, SectionDeps } from './types'

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K, cls?: string, text?: string,
): HTMLElementTagNameMap[K] {
  const n = document.createElement(tag)
  if (cls) n.className = cls
  if (text !== undefined) n.textContent = text
  return n
}

/** 已知 provider（和引擎侧的 provider_of 对应） */
export const KNOWN_PROVIDERS: Array<{ id: string; label: string; hint: string }> = [
  { id: 'deepseek', label: 'DeepSeek', hint: 'deepseek-chat / deepseek-reasoner' },
  { id: 'qwen', label: '通义千问', hint: 'qwen4-max（走百炼）' },
]

export function apiSection(deps: SectionDeps): Section {
  const draft = deps.draft as Settings
  const inputs: Record<string, HTMLInputElement> = {}

  const root = el('section', 'set-card')
  root.append(el('h3', 'set-title', 'API 密钥'))

  for (const p of KNOWN_PROVIDERS) {
    const row = el('label', 'set-row')
    row.append(el('span', 'set-label', p.label))

    const wrap = el('div', 'key-wrap')
    const input = el('input')
    input.type = 'password'
    input.value = draft.apiKeys[p.id] ?? ''
    input.placeholder = '留空则用引擎的 .cici/config.json 或 .env'
    input.spellcheck = false
    input.autocomplete = 'off'
    inputs[p.id] = input

    const eye = el('button', 'key-eye')
    eye.type = 'button'
    eye.textContent = '显示'
    eye.addEventListener('click', () => {
      const show = input.type === 'password'
      input.type = show ? 'text' : 'password'
      eye.textContent = show ? '隐藏' : '显示'
    })

    wrap.append(input, eye)
    row.append(wrap)
    root.append(row)
    root.append(el('p', 'set-hint', p.hint))
  }

  root.append(el('p', 'set-hint',
    '密钥只存在本机（localStorage，明文）。留空的项会退回引擎的 .cici/config.json。'))

  return {
    title: 'API 密钥',
    el: root,
    commit(d) {
      const s = d as Settings
      const next: Record<string, string> = { ...s.apiKeys }
      for (const [id, input] of Object.entries(inputs)) {
        const v = input.value.trim()
        if (v) next[id] = v
        else delete next[id]
      }
      s.apiKeys = next
    },
  }
}
