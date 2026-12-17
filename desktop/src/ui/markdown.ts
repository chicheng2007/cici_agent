/**
 * 轻量 Markdown 渲染（不引依赖）。
 *
 * 支持：``` 代码块、# 标题、- / 1. 列表、**粗体**、*斜体*、`行内代码`、段落与换行。
 * 只用来渲染模型输出，全部走 textContent，不拼 innerHTML。
 */

type Block =
  | { kind: 'code'; lang: string; text: string }
  | { kind: 'heading'; level: number; text: string }
  | { kind: 'ul' | 'ol'; items: string[] }
  | { kind: 'p'; text: string }

function parse(src: string): Block[] {
  const lines = src.replace(/\r\n?/g, '\n').split('\n')
  const out: Block[] = []
  let i = 0

  while (i < lines.length) {
    const line = lines[i] ?? ''

    // 代码块
    if (line.trimStart().startsWith('```')) {
      const lang = line.trim().slice(3).trim()
      const buf: string[] = []
      i += 1
      while (i < lines.length && !(lines[i] ?? '').trimStart().startsWith('```')) {
        buf.push(lines[i] ?? '')
        i += 1
      }
      i += 1 // 跳过结束 fence
      out.push({ kind: 'code', lang, text: buf.join('\n') })
      continue
    }

    // 标题
    const h = /^(#{1,4})\s+(.*)$/.exec(line)
    if (h) {
      out.push({ kind: 'heading', level: h[1]!.length, text: h[2] ?? '' })
      i += 1
      continue
    }

    // 无序列表
    if (/^\s*[-*+]\s+/.test(line)) {
      const items: string[] = []
      while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i] ?? '')) {
        items.push((lines[i] ?? '').replace(/^\s*[-*+]\s+/, ''))
        i += 1
      }
      out.push({ kind: 'ul', items })
      continue
    }

    // 有序列表
    if (/^\s*\d+[.)]\s+/.test(line)) {
      const items: string[] = []
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i] ?? '')) {
        items.push((lines[i] ?? '').replace(/^\s*\d+[.)]\s+/, ''))
        i += 1
      }
      out.push({ kind: 'ol', items })
      continue
    }

    // 空行
    if (!line.trim()) {
      i += 1
      continue
    }

    // 段落（连续非空行）
    const buf: string[] = [line]
    i += 1
    while (i < lines.length) {
      const next = lines[i] ?? ''
      if (!next.trim() || next.trimStart().startsWith('```') || /^(#{1,4})\s+/.test(next)
        || /^\s*[-*+]\s+/.test(next) || /^\s*\d+[.)]\s+/.test(next)) {
        break
      }
      buf.push(next)
      i += 1
    }
    out.push({ kind: 'p', text: buf.join('\n') })
  }
  return out
}

/** 行内格式：`code` / **粗体** / *斜体* */
function inline(text: string, parent: Node): void {
  const re = /(`[^`\n]+`|\*\*[^*\n]+\*\*|\*[^*\n]+\*)/g
  let last = 0
  for (const m of text.matchAll(re)) {
    const idx = m.index ?? 0
    if (idx > last) parent.appendChild(document.createTextNode(text.slice(last, idx)))
    const token = m[0]
    let node: HTMLElement
    if (token.startsWith('`')) {
      node = document.createElement('code')
      node.className = 'md-code'
      node.textContent = token.slice(1, -1)
    } else if (token.startsWith('**')) {
      node = document.createElement('strong')
      node.textContent = token.slice(2, -2)
    } else {
      node = document.createElement('em')
      node.textContent = token.slice(1, -1)
    }
    parent.appendChild(node)
    last = idx + token.length
  }
  if (last < text.length) parent.appendChild(document.createTextNode(text.slice(last)))
}

export function renderMarkdown(src: string): DocumentFragment {
  const frag = document.createDocumentFragment()
  for (const b of parse(src)) {
    switch (b.kind) {
      case 'code': {
        const pre = document.createElement('pre')
        pre.className = 'md-pre'
        if (b.lang) pre.dataset.lang = b.lang
        const code = document.createElement('code')
        code.textContent = b.text
        pre.appendChild(code)
        frag.appendChild(pre)
        break
      }
      case 'heading': {
        const h = document.createElement(`h${Math.min(4, Math.max(2, b.level))}`)
        h.className = 'md-h'
        inline(b.text, h)
        frag.appendChild(h)
        break
      }
      case 'ul':
      case 'ol': {
        const list = document.createElement(b.kind)
        list.className = 'md-list'
        for (const item of b.items) {
          const li = document.createElement('li')
          inline(item, li)
          list.appendChild(li)
        }
        frag.appendChild(list)
        break
      }
      case 'p': {
        const p = document.createElement('p')
        p.className = 'md-p'
        // 段内保留换行
        b.text.split('\n').forEach((line, i) => {
          if (i > 0) p.appendChild(document.createElement('br'))
          inline(line, p)
        })
        frag.appendChild(p)
        break
      }
    }
  }
  return frag
}
