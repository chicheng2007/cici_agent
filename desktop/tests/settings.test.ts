/**
 * 设置模块：默认值、坏数据收敛、API key 选择、分区渲染。
 *
 * 这一层不碰 Tauri，纯函数 + DOM，能直接跑。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'

import {
  defaultSettings, loadSettings, normalizeSettings, pickKey, saveSettings,
} from '../src/settings/store'
import { buildSections, renderSettings } from '../src/settings/index'

beforeEach(() => {
  localStorage.clear()
  document.body.replaceChildren()
})

describe('normalizeSettings：坏数据都收敛成合法设置', () => {
  it('null / 非对象 → 默认值', () => {
    const base = defaultSettings()
    expect(normalizeSettings(null)).toEqual(base)
    expect(normalizeSettings('x')).toEqual(base)
    expect(normalizeSettings(42)).toEqual(base)
  })

  it('未知引擎回落到默认的 ncc', () => {
    expect(normalizeSettings({ engine: 'weird' }).engine).toBe('ncc')
    expect(normalizeSettings({ engine: 'cc' }).engine).toBe('cc')
    expect(normalizeSettings({ engine: 'ncc' }).engine).toBe('ncc')
  })

  it('空字符串用默认值填', () => {
    const s = normalizeSettings({ workdir: '   ', model: '', python: '' })
    const base = defaultSettings()
    expect(s.workdir).toBe(base.workdir)
    expect(s.model).toBe(base.model)
    expect(s.python).toBe(base.python)
  })

  it('roots 缺一边时补默认', () => {
    const s = normalizeSettings({ roots: { cc: 'D:/only-cc' } })
    expect(s.roots.cc).toBe('D:/only-cc')
    expect(s.roots.ncc).toBe(defaultSettings().roots.ncc)
  })

  it('viewMode 只认 bubbles / trajectory', () => {
    expect(normalizeSettings({ viewMode: 'trajectory' }).viewMode).toBe('trajectory')
    expect(normalizeSettings({ viewMode: 'nope' }).viewMode).toBe('bubbles')
  })

  it('apiKeys 只保留非空字符串', () => {
    const s = normalizeSettings({
      apiKeys: { deepseek: 'sk-1', qwen: '   ', bad: 123, empty: '' },
    })
    expect(s.apiKeys).toEqual({ deepseek: 'sk-1' })
  })

  it('sidebarCollapsed 只认 true', () => {
    expect(normalizeSettings({ sidebarCollapsed: true }).sidebarCollapsed).toBe(true)
    expect(normalizeSettings({ sidebarCollapsed: 'yes' }).sidebarCollapsed).toBe(false)
  })
})

describe('load / save', () => {
  it('没存过 → 默认值', () => {
    expect(loadSettings()).toEqual(defaultSettings())
  })

  it('存了能读回来', () => {
    const s = { ...defaultSettings(), workdir: 'D:/w', model: 'qwen4-max' }
    saveSettings(s)
    expect(loadSettings().workdir).toBe('D:/w')
    expect(loadSettings().model).toBe('qwen4-max')
  })

  it('localStorage 里是坏 JSON → 默认值', () => {
    localStorage.setItem('cici.desktop.settings', '{not json')
    expect(loadSettings()).toEqual(defaultSettings())
  })
})

describe('pickKey：按模型名挑 provider', () => {
  const base = { ...defaultSettings() }

  it('deepseek 模型取 deepseek key', () => {
    const s = { ...base, model: 'deepseek-flash', apiKeys: { deepseek: 'sk-d', qwen: 'sk-q' } }
    expect(pickKey(s)).toBe('sk-d')
  })

  it('qwen 模型取 qwen key', () => {
    const s = { ...base, model: 'qwen4-max', apiKeys: { deepseek: 'sk-d', qwen: 'sk-q' } }
    expect(pickKey(s)).toBe('sk-q')
  })

  it('对应 provider 没填、但有且仅有一个别的 key → 用那个（填错栏也能跑）', () => {
    const s = { ...base, model: 'qwen4-max', apiKeys: { deepseek: 'sk-d' } }
    expect(pickKey(s)).toBe('sk-d')
  })

  it('一栏都没填 → undefined（退回 .env）', () => {
    expect(pickKey({ ...base, model: 'qwen4-max', apiKeys: {} })).toBeUndefined()
  })

  it('完全没填 → undefined', () => {
    expect(pickKey({ ...base, apiKeys: {} })).toBeUndefined()
  })

  it('未知模型名 → 取第一个有值的 key', () => {
    const s = { ...base, model: 'mystery-model', apiKeys: { deepseek: 'sk-d' } }
    expect(pickKey(s)).toBe('sk-d')
  })

  it('空白 key 视为没填', () => {
    const s = { ...base, model: 'deepseek-flash', apiKeys: { deepseek: '   ' } }
    expect(pickKey(s)).toBeUndefined()
  })
})

describe('设置面板', () => {
  const values = { ...defaultSettings(), apiKeys: { deepseek: 'sk-old' } }

  it('分区都在（路径 / 模型 / API / 界面 / 关于）', () => {
    const sections = buildSections(values, '9.9.9')
    const titles = sections.map((s) => s.title)
    expect(titles).toEqual(['路径', '模型', 'API 密钥', '界面', '关于'])
  })

  it('每个分区都产出 DOM', () => {
    for (const s of buildSections(values, '9.9.9')) {
      expect(s.el.children.length).toBeGreaterThan(0)
    }
  })

  it('渲染出 dialog，含标题和按钮', () => {
    const dlg = renderSettings({ values, version: '9.9.9', onSave: () => {} })
    expect(dlg.tagName).toBe('DIALOG')
    expect(dlg.querySelector('.settings-head h2')?.textContent).toBe('设置')
    const buttons = Array.from(dlg.querySelectorAll('.settings-foot button'))
      .map((b) => (b.textContent ?? '').trim())
    expect(buttons).toEqual(['取消', '保存'])
  })

  it('保存时把草稿交给 onSave，且 API key 原样带回', () => {
    let saved: unknown = null
    const dlg = renderSettings({ values, version: '9.9.9', onSave: (n) => { saved = n } })
    document.body.append(dlg)
    ;(dlg.querySelector('.settings-foot .primary') as HTMLButtonElement).click()
    expect(saved).not.toBeNull()
    expect((saved as { apiKeys: Record<string, string> }).apiKeys.deepseek).toBe('sk-old')
  })

  it('取消不触发 onSave', () => {
    const onSave = vi.fn()
    const dlg = renderSettings({ values, version: '9.9.9', onSave })
    document.body.append(dlg)
    const cancel = Array.from(dlg.querySelectorAll('.settings-foot button'))
      .find((b) => (b.textContent ?? '').trim() === '取消') as HTMLButtonElement
    cancel.click()
    expect(onSave).not.toHaveBeenCalled()
  })

  it('API key 输入框可切换明文', () => {
    const dlg = renderSettings({ values, version: '9.9.9', onSave: () => {} })
    const input = dlg.querySelector('.key-wrap input') as HTMLInputElement
    expect(input.type).toBe('password')
    const eye = dlg.querySelector('.key-eye') as HTMLButtonElement
    eye.click()
    expect(input.type).toBe('text')
    eye.click()
    expect(input.type).toBe('password')
  })
})

describe('思考中占位', () => {
  it('thinkingBubble 渲染出三个点和文案', async () => {
    const { thinkingBubble } = await import('../src/views/bubbles')
    const el = thinkingBubble()
    expect(el.classList.contains('thinking')).toBe(true)
    expect(el.textContent).toContain('思考中')
    expect(el.querySelectorAll('.dots i')).toHaveLength(3)
  })

  it('只在 thinking=true 时出现在气泡列表末尾', async () => {
    const { renderBubbles } = await import('../src/views/bubbles')
    const run = { ...defaultSettings(), id: 'r', title: 't', model: 'm', ok: true,
      reason: 'success', steps: 1, elapsedS: 1, cost: 0, cacheHitRate: 0,
      subtitle: '', suspicious: false, answer: null, error: null, raw: {} } as never

    const off = await renderBubbles({ engine: 'cc', root: '', run, onBack: () => {} })
    expect(off.querySelector('.thinking')).toBeNull()

    const on = await renderBubbles({
      engine: 'cc', root: '', run, thinking: true, onBack: () => {},
    })
    expect(on.querySelector('.thinking')).toBeTruthy()
    // 占位之后还有运行总结卡片；末尾是 summary
    expect(on.querySelector('.bubbles-list')?.lastElementChild?.classList.contains('done-card')).toBe(true)
  })
})

describe('分组工作区目录', () => {
  it('普通名字直接用', async () => {
    const { safeDirName, groupWorkdir } = await import('../src/settings/groupdir')
    expect(safeDirName('逆向练习')).toBe('逆向练习')
    expect(groupWorkdir('D:/ccWorkspace', '逆向练习')).toBe('D:/ccWorkspace/逆向练习')
  })

  it('路径分隔符和非法字符换成短横线', async () => {
    const { safeDirName } = await import('../src/settings/groupdir')
    const bs = String.fromCharCode(92)          // 反斜杠，避开转义歧义
    expect(safeDirName('a/b' + bs + 'c:d*e?f"g<h>i|j')).toBe('a-b-c-d-e-f-g-h-i-j')
  })

  it('空白变短横线，首尾的点和横线去掉', async () => {
    const { safeDirName } = await import('../src/settings/groupdir')
    expect(safeDirName('  my project  ')).toBe('my-project')
    expect(safeDirName('..hidden..')).toBe('hidden')
  })

  it('清洗完是空的就退回 group', async () => {
    const { safeDirName } = await import('../src/settings/groupdir')
    expect(safeDirName('///')).toBe('group')
    expect(safeDirName('...')).toBe('group')
  })

  it('base 末尾多余的分隔符会被吃掉', async () => {
    const { groupWorkdir } = await import('../src/settings/groupdir')
    expect(groupWorkdir('D:/ccWorkspace/', 'x')).toBe('D:/ccWorkspace/x')
    expect(groupWorkdir('D:/ccWorkspace///', 'x')).toBe('D:/ccWorkspace/x')
  })
})

describe('pickKey 的兜底：只填了一个 key 就用它', () => {
  const base = { ...defaultSettings() }

  it('模型是 deepseek，但只填了 qwen 栏 → 用 qwen 的', () => {
    const s = { ...base, model: 'deepseek-flash', apiKeys: { qwen: 'sk-q' } }
    expect(pickKey(s)).toBe('sk-q')
  })

  it('两栏都填 → 严格按模型选', () => {
    const s = { ...base, model: 'deepseek-flash', apiKeys: { deepseek: 'sk-d', qwen: 'sk-q' } }
    expect(pickKey(s)).toBe('sk-d')
  })

  it('一栏都没有 → undefined', () => {
    expect(pickKey({ ...base, apiKeys: {} })).toBeUndefined()
  })
})
