/** 分区：模型。 */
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

/** 已知模型（价格表里有；也可手填别的名字）。 */
export const KNOWN_MODELS = ['deepseek-flash', 'deepseek-v4-pro', 'qwen4-max']

export function modelSection(deps: SectionDeps): Section {
  const draft = deps.draft as Settings

  const root = el('section', 'set-card')
  root.append(el('h3', 'set-title', '模型'))

  const r = el('label', 'set-row')
  r.append(el('span', 'set-label', '默认模型'))
  const input = el('input')
  input.value = draft.model
  input.spellcheck = false
  input.setAttribute('list', 'cici-models')

  const list = document.createElement('datalist')
  list.id = 'cici-models'
  for (const m of KNOWN_MODELS) {
    const opt = document.createElement('option')
    opt.value = m
    list.append(opt)
  }
  r.append(input, list)

  root.append(r)
  root.append(el('p', 'set-hint', '也可以直接填别的名字（需要对应 provider 的 key 和 OpenAI 兼容接口）。'))

  return {
    title: '模型',
    el: root,
    commit(d) {
      const s = d as Settings
      s.model = input.value.trim() || 'deepseek-flash'
    },
  }
}
