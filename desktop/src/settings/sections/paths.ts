/** 分区：路径（根目录 / 工作目录 / Python）。 */
import type { Settings } from '../store'
import { pickDir } from '../../core/ipc'
import type { Section, SectionDeps } from './types'

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K, cls?: string, text?: string,
): HTMLElementTagNameMap[K] {
  const n = document.createElement(tag)
  if (cls) n.className = cls
  if (text !== undefined) n.textContent = text
  return n
}

function row(
  labelText: string, value: string, placeholder: string, browsable = false,
): { row: HTMLElement; input: HTMLInputElement } {
  const r = el('label', 'set-row')
  r.append(el('span', 'set-label', labelText))
  const input = el('input')
  input.value = value
  input.spellcheck = false
  input.placeholder = placeholder
  r.append(input)
  if (browsable) {
    const browse = el('button', 'set-browse', '浏览…')
    browse.type = 'button'
    browse.addEventListener('click', (ev) => {
      ev.preventDefault()
      void pickDir().then((d) => {
        if (d) input.value = d
      })
    })
    r.append(browse)
  }
  return { row: r, input }
}

export function pathsSection(deps: SectionDeps): Section {
  const draft = deps.draft as Settings

  const root = el('section', 'set-card')
  root.append(el('h3', 'set-title', '路径'))

  const rootRow = row('根目录', draft.roots[draft.engine] ?? '', '引擎根（含 cici-engine.exe）', true)
  const wdRow = row('工作目录', draft.workdir, 'agent 在这里干活', true)


  root.append(rootRow.row, el('p', 'set-hint',
    '留空时首次启动会填成 %APPDATA%\\dev.cici.desktop；两个引擎各自记一份。'))
  root.append(wdRow.row)

  return {
    title: '路径',
    el: root,
    commit(d) {
      const s = d as Settings
      s.roots = { ...s.roots, [s.engine]: rootRow.input.value.trim() }
      s.workdir = wdRow.input.value.trim()
    },
  }
}
