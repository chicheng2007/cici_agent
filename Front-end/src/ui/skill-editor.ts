/**
 * 技能编辑框：新建 / 编辑技能时用。
 *
 * 技能 = skills/<name>.md，带极简 frontmatter（name / when / tags）+ 正文。
 * 这里只负责拼文本，落盘仍走后端 skillsSave。
 */
export interface SkillDraft {
  name: string
  when: string
  tags: string
  body: string
}

export interface SkillEditorOptions {
  title: string
  /** 新建时为空；编辑时只读 */
  name?: string
  draft?: SkillDraft
  confirmText?: string
  /** 文件名（不含 .md）在保存时能改 */
  editableName?: boolean
}

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K, cls?: string, text?: string,
): HTMLElementTagNameMap[K] {
  const n = document.createElement(tag)
  if (cls) n.className = cls
  if (text !== undefined) n.textContent = text
  return n
}

/** 拼成 .md 文本 */
export function toMarkdown(d: SkillDraft): string {
  const tags = d.tags.trim()
  return `---\nname: ${d.name.trim() || '新技能'}\nwhen: ${d.when.trim()}\n`
    + (tags ? `tags: ${tags}\n` : '')
    + `---\n${d.body.trim()}\n`
}

/** 打开编辑框；取消返回 null。 */
export function editSkill(opts: SkillEditorOptions): Promise<SkillDraft | null> {
  return new Promise((resolve) => {
    const dlg = el('dialog', 'prompt-dlg skill-editor')

    const head = el('div', 'prompt-head')
    head.append(el('h2', '', opts.title))
    dlg.append(head)

    const body = el('div', 'prompt-body')

    const nameInput = el('input')
    nameInput.type = 'text'
    nameInput.value = opts.draft?.name ?? opts.name ?? ''
    nameInput.placeholder = 'my-skill（文件名，不含 .md）'
    nameInput.spellcheck = false
    if (!opts.editableName && opts.name) nameInput.disabled = true
    const nameRow = el('label', 'skill-field')
    nameRow.append(el('span', 'set-label', '名字'), nameInput)
    body.append(nameRow)

    const whenInput = el('input')
    whenInput.type = 'text'
    whenInput.value = opts.draft?.when ?? ''
    whenInput.placeholder = '什么时候用它（一句话）'
    whenInput.spellcheck = false
    const whenRow = el('label', 'skill-field')
    whenRow.append(el('span', 'set-label', '适用'), whenInput)
    body.append(whenRow)

    const tagsInput = el('input')
    tagsInput.type = 'text'
    tagsInput.value = opts.draft?.tags ?? ''
    tagsInput.placeholder = '分类1, 分类2'
    tagsInput.spellcheck = false
    const tagsRow = el('label', 'skill-field')
    tagsRow.append(el('span', 'set-label', '标签'), tagsInput)
    body.append(tagsRow)

    const bodyInput = el('textarea')
    bodyInput.value = opts.draft?.body ?? ''
    bodyInput.rows = 10
    bodyInput.placeholder = '步骤：\n1. 先看目录\n2. 再读文件\n3. 总结'
    bodyInput.spellcheck = false
    const bodyRow = el('label', 'skill-field')
    bodyRow.append(el('span', 'set-label', '正文'), bodyInput)
    body.append(bodyRow)
    dlg.append(body)

    const foot = el('div', 'prompt-foot')
    const cancel = el('button', '', '取消')
    const ok = el('button', 'primary', opts.confirmText ?? '保存')
    foot.append(cancel, ok)
    dlg.append(foot)

    let settled = false
    const done = (v: SkillDraft | null): void => {
      if (settled) return
      settled = true
      resolve(v)
      dlg.close()
    }
    cancel.addEventListener('click', () => done(null))
    ok.addEventListener('click', () => {
      const name = nameInput.value.trim()
      if (!name) {
        nameInput.focus()
        return
      }
      done({
        name,
        when: whenInput.value.trim(),
        tags: tagsInput.value.trim(),
        body: bodyInput.value,
      })
    })
    dlg.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        e.preventDefault()
        done(null)
      }
    })
    dlg.addEventListener('close', () => {
      if (!settled) done(null)
      dlg.remove()
    })

    document.body.append(dlg)
    dlg.showModal()
    ;(opts.draft?.body ? bodyInput : nameInput).focus()
  })
}
