import { describe, expect, it } from 'vitest'
import { renderMarkdown } from '../src/ui/markdown'

function mount(md: string): HTMLElement {
  const box = document.createElement('div')
  box.append(renderMarkdown(md))
  return box
}

describe('轻量 Markdown', () => {
  it('代码块渲染成 pre > code，保留原文', () => {
    const box = mount('```\nflag{abc}\n```')
    const pre = box.querySelector('pre.md-pre')
    expect(pre).toBeTruthy()
    expect(pre?.querySelector('code')?.textContent).toBe('flag{abc}')
  })

  it('粗体 / 行内代码 / 斜体', () => {
    const box = mount('这是 **重点** 和 `code` 以及 *斜体*')
    expect(box.querySelector('strong')?.textContent).toBe('重点')
    expect(box.querySelector('code.md-code')?.textContent).toBe('code')
    expect(box.querySelector('em')?.textContent).toBe('斜体')
  })

  it('无序列表与有序列表', () => {
    const ul = mount('- 一\n- 二')
    expect(ul.querySelectorAll('ul.md-list li')).toHaveLength(2)
    const ol = mount('1. 先看\n2. 再跑')
    expect(ol.querySelectorAll('ol.md-list li')).toHaveLength(2)
  })

  it('标题、粗体行与段落', () => {
    const h = mount('## 小标题')
    expect(h.querySelector('.md-h')?.textContent).toBe('小标题')

    // 粗体独立行按段落渲染（strong）
    const box = mount('**解题过程**\n\n第一段\n第二行')
    expect(box.querySelector('strong')?.textContent).toBe('解题过程')
    const ps = Array.from(box.querySelectorAll('.md-p'))
    expect(ps.map((p) => p.textContent).join('\n')).toContain('第一段')
    expect(ps[ps.length - 1]?.querySelector('br')).toBeTruthy()
  })

  it('不会把 HTML 当标签执行', () => {
    const box = mount('<img src=x onerror=alert(1)>')
    expect(box.querySelector('img')).toBeNull()
    expect(box.textContent).toContain('<img')
  })
})
