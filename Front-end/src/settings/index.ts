/**
 * 设置面板：组装各个分区 + 保存。
 *
 * 本文件只做三件事：拼骨架、串分区、调 onSave。
 * 具体控件在 sections/*，状态与校验在 store.ts。
 */
import { icon } from '../ui/icon'
import type { Settings } from './store'

import { aboutSection } from './sections/about'
import { apiSection } from './sections/api'
import { modelSection } from './sections/model'
import { pathsSection } from './sections/paths'
import { uiSection } from './sections/ui'
import type { Section } from './sections/types'

// 让 main.ts 从 './settings' 一处导入即可
export { defaultSettings, loadSettings, normalizeSettings, pickKey, saveSettings } from './store'
export type { Settings, ViewMode } from './store'

export interface SettingsOptions {
  values: Settings
  version: string
  onSave(next: Settings): void
}

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K, cls?: string, text?: string,
): HTMLElementTagNameMap[K] {
  const n = document.createElement(tag)
  if (cls) n.className = cls
  if (text !== undefined) n.textContent = text
  return n
}

/** 构建全部分区（顺序即界面顺序）。 */
export function buildSections(draft: Settings, version: string): Section[] {
  const deps = { draft }
  return [
    pathsSection(deps),
    modelSection(deps),
    apiSection(deps),
    uiSection(deps),
    aboutSection(version),
  ]
}

export function renderSettings(opts: SettingsOptions): HTMLDialogElement {
  // 草稿：保存前不动真实配置，取消就丢掉
  const draft: Settings = JSON.parse(JSON.stringify(opts.values)) as Settings

  const dlg = document.createElement('dialog')
  dlg.className = 'settings'

  const head = el('div', 'settings-head')
  const titleBox = el('div', 'settings-titles')
  titleBox.append(el('h2', '', '设置'))
  titleBox.append(el('p', 'settings-sub', '引擎、路径与界面偏好'))
  head.append(titleBox)
  const close = el('button', 'settings-close')
  close.append(icon('close', { size: 14 }))
  close.title = '关闭'
  head.append(close)
  dlg.append(head)

  const body = el('div', 'settings-body')
  const sections = buildSections(draft, opts.version)
  for (const s of sections) body.append(s.el)
  dlg.append(body)

  const foot = el('div', 'settings-foot')
  const cancel = el('button', '', '取消')
  const save = el('button', 'primary', '保存')
  foot.append(el('div', 'spacer'), cancel, save)
  dlg.append(foot)

  close.addEventListener('click', () => dlg.close())
  cancel.addEventListener('click', () => dlg.close())
  save.addEventListener('click', () => {
    for (const s of sections) s.commit(draft)
    opts.onSave(draft)
    dlg.close()
  })
  dlg.addEventListener('close', () => dlg.remove())

  return dlg
}
