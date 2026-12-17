/**
 * 技能面板：管理引擎根下 `skills/*.md`。
 *
 * 后端（Rust `skills.rs`）负责读写；这里只管展示和交互。
 */
import { skillsDelete, skillsList, skillsSave, skillsToggle } from '../core/ipc'
import { editSkill, toMarkdown } from '../ui/skill-editor'
import { icon } from '../ui/icon'
import type { SkillInfo } from '../core/types'

export interface SkillsPanelOptions {
  ciciRoot: string
  /** 改完通知上层刷新（比如会话那边要重新加载技能） */
  onChanged(): void
}

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K, cls?: string, text?: string,
): HTMLElementTagNameMap[K] {
  const n = document.createElement(tag)
  if (cls) n.className = cls
  if (text !== undefined) n.textContent = text
  return n
}

export async function renderSkillsPanel(opts: SkillsPanelOptions): Promise<HTMLElement> {
  const box = el('div', 'skills-panel')

  const head = el('div', 'sidebar-head')
  head.append(el('span', 'sidebar-title', '技能'))
  const addBtn = el('button', 'sidebar-new')
  addBtn.title = '新建技能'
  addBtn.append(icon('plus', { size: 14 }))
  addBtn.addEventListener('click', () => { void createSkill() })
  head.append(addBtn)
  box.append(head)

  const list = el('div', 'skills-list')
  box.append(list)

  let skills: SkillInfo[] = []
  try {
    skills = await skillsList(opts.ciciRoot)
  } catch (e) {
    list.append(el('div', 'hint', '读取失败：' + (e instanceof Error ? e.message : String(e))))
    return box
  }

  if (skills.length === 0) {
    const empty = el('div', 'skills-empty')
    empty.append(el('div', 'skills-empty-title', '还没有技能'))
    empty.append(el('div', 'skills-empty-sub', '点右上角 + 新建一个'))
    list.append(empty)
    return box
  }

  for (const s of skills) {
    list.append(renderSkill(s))
  }

  return box

  function renderSkill(s: SkillInfo): HTMLElement {
    const item = el('div', 'skill' + (s.enabled ? '' : ' disabled'))
    item.dataset.skill = s.name

    const title = el('div', 'skill-title')
    title.append(icon('sparkle', { size: 12 }))
    title.append(el('span', 'skill-name', s.name))
    if (!s.enabled) title.append(el('span', 'skill-off', '已停用'))
    item.append(title)

    if (s.when) item.append(el('div', 'skill-when', s.when))
    if (s.tags.length > 0) {
      const tags = el('div', 'skill-tags')
      for (const t of s.tags) tags.append(el('span', 'skill-tag', t))
      item.append(tags)
    }

    const actions = el('div', 'skill-actions')
    const toggle = el('button', '', s.enabled ? '停用' : '启用')
    toggle.addEventListener('click', (ev) => {
      ev.stopPropagation()
      void skillsToggle(s.path, !s.enabled)
        .then(() => opts.onChanged())
        .catch((e) => alert(String(e)))
    })
    const del = el('button', 'danger', '删除')
    del.addEventListener('click', (ev) => {
      ev.stopPropagation()
      if (!confirm('删除技能「' + s.name + '」？')) return
      void skillsDelete(s.path)
        .then(() => opts.onChanged())
        .catch((e) => alert(String(e)))
    })
    actions.append(toggle, del)
    item.append(actions)

    // 点开看正文 + 编辑
    const body = el('pre', 'skill-body', s.body)
    body.hidden = true
    item.append(body)

    const edit = el('button', 'skill-edit', '编辑')
    edit.addEventListener('click', (ev) => {
      ev.stopPropagation()
      void openEditor(s)
    })
    actions.append(edit)

    item.addEventListener('click', () => { body.hidden = !body.hidden })
    return item
  }

  async function createSkill(): Promise<void> {
    const draft = await editSkill({
      title: '新建技能',
      editableName: true,
      confirmText: '创建',
      draft: { name: '', when: '', tags: '', body: '' },
    })
    if (!draft) return
    try {
      await skillsSave(opts.ciciRoot, draft.name, toMarkdown(draft))
      opts.onChanged()
    } catch (e) {
      alert('创建失败：' + (e instanceof Error ? e.message : String(e)))
    }
  }

  async function openEditor(s: SkillInfo): Promise<void> {
    const draft = await editSkill({
      title: '编辑技能',
      name: s.name,
      editableName: false,
      confirmText: '保存',
      draft: { name: s.name, when: s.when, tags: s.tags.join(', '), body: s.body },
    })
    if (!draft) return
    try {
      await skillsSave(opts.ciciRoot, s.name, toMarkdown(draft))
      opts.onChanged()
    } catch (e) {
      alert('保存失败：' + (e instanceof Error ? e.message : String(e)))
    }
  }
}
