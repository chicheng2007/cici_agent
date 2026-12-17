/**
 * 小输入框：新建分组 / 重命名时用。
 *
 * 不用 window.prompt —— Tauri 的 WebView2 里对 prompt 支持不一致，
 * 自己画一个 <dialog> 更稳，也好看。
 */
export interface PromptOptions {
  title: string
  label?: string
  value?: string
  placeholder?: string
  confirmText?: string
}

export function askText(opts: PromptOptions): Promise<string | null> {
  return new Promise((resolve) => {
    const dlg = document.createElement('dialog')
    dlg.className = 'prompt-dlg'

    const head = document.createElement('div')
    head.className = 'prompt-head'
    const h = document.createElement('h2')
    h.textContent = opts.title
    head.append(h)
    dlg.append(head)

    const body = document.createElement('div')
    body.className = 'prompt-body'
    if (opts.label) {
      const lab = document.createElement('label')
      lab.className = 'set-label'
      lab.textContent = opts.label
      body.append(lab)
    }
    const input = document.createElement('input')
    input.type = 'text'
    input.value = opts.value ?? ''
    input.placeholder = opts.placeholder ?? ''
    input.spellcheck = false
    body.append(input)
    dlg.append(body)

    const foot = document.createElement('div')
    foot.className = 'prompt-foot'
    const cancel = document.createElement('button')
    cancel.textContent = '取消'
    const ok = document.createElement('button')
    ok.className = 'primary'
    ok.textContent = opts.confirmText ?? '确定'
    foot.append(cancel, ok)
    dlg.append(foot)

    let settled = false
    const done = (v: string | null): void => {
      if (settled) return
      settled = true
      resolve(v)
      dlg.close()
    }

    cancel.addEventListener('click', () => done(null))
    ok.addEventListener('click', () => {
      const v = input.value.trim()
      done(v || null)
    })
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault()
        const v = input.value.trim()
        done(v || null)
      } else if (e.key === 'Escape') {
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
    input.focus()
    input.select()
  })
}
