//! 应用装配：DOM 骨架、右侧渲染、composer 事件、顶栏按钮。
//! 业务面板在 app/panels.ts，状态在 core/state.ts。

import { createPanels } from './app/panels'
import { hasRuntime, MOCK_RUNS } from './core/ipc'
import { hydrateDefaults, saveState, state } from './core/state'
import type { BridgeEvent, DeliveryFile } from './core/types'
import { getEngine } from './engines'
import { pickKey } from './settings'
import { renderSettings } from './settings/index'
import { el } from './ui/dom'
import { icon } from './ui/icon'
import { renderActivity } from './views/activity'
import { renderBubbles } from './views/bubbles'
import { renderComposer } from './views/composer'
import { renderTrajectory } from './views/trajectory'

// ---------- 骨架 ----------

const app = document.getElementById('app') ?? document.body

const topbar = el('div', 'topbar')
const brand = el('div', 'brand')
brand.append(el('span', 'brand-mark', 'C'), el('h1', '', 'Cici'))
topbar.append(brand, el('div', 'spacer'))

const settingsBtn = el('button')
settingsBtn.append(icon('settings', { size: 14 }))
settingsBtn.title = '设置'
topbar.append(settingsBtn)

const viewWrap = el('div', 'engine-switch')
const btnBubbles = el('button', 'seg')
btnBubbles.append(icon('chat', { size: 13 }), document.createTextNode(' 气泡'))
const btnTrajectory = el('button', 'seg')
btnTrajectory.append(icon('list', { size: 13 }), document.createTextNode(' 轨迹'))
viewWrap.append(btnBubbles, btnTrajectory)
topbar.append(viewWrap)

const reloadBtn = el('button')
reloadBtn.append(icon('refresh', { size: 14 }))
reloadBtn.title = '刷新会话列表'
topbar.append(reloadBtn)

const body = el('div', 'app-body')
const mainCol = el('div', 'main-col')
const main = el('main', 'content')
mainCol.append(main)
app.append(topbar, body)

// ---------- 组件 ----------

let sidebar: HTMLElement | null = null
let activityBar: HTMLElement | null = null
let composer: ReturnType<typeof renderComposer> | null = null

const panels = createPanels({
  state,
  refreshAll: () => refreshAll(),
  focusComposer: () => composer?.focus(),
  selectRun: () => {
    updateSelection()
    void renderMain()
  },
})

function ensureComposer(): void {
  if (composer) return
  composer = renderComposer({
    getConfig: () => ({
      ciciRoot: state.roots[state.engine],
      workdir: panels.currentWorkdir(),
      model: state.model,
      python: state.python,
      apiKey: pickKey(state),
    }),
    onEvent: (ev: BridgeEvent) => {
      // 「思考中…」什么时候亮 / 灭
      switch (ev.kind) {
        case 'step_start':
        case 'tool_start':
        case 'user_input':
          state.thinking = true
          break
        case 'assistant': {
          const d = (ev.data ?? {}) as Record<string, unknown>
          const hasText = typeof d.content === 'string' && d.content.trim().length > 0
          const hasCalls = Array.isArray(d.tool_calls) && d.tool_calls.length > 0
          // 有工具要跑 → 继续 thinking；只是说话 → 灭了
          state.thinking = hasCalls && !hasText
          break
        }
        case 'tool_end':
        case 'awaiting_input':
        case 'finished':
        case 'fatal':
        case 'done':
          state.thinking = false
          break
        default:
          break
      }

      if (ev.kind === 'finished') {
        const d = (ev.data ?? {}) as Record<string, unknown>
        if (Array.isArray(d.files)) state.delivered = d.files as DeliveryFile[]
      }

      if (ev.kind === 'finished' || ev.kind === 'fatal') {
        state.activeRun = null
        void refreshAll()
      } else if (state.activeRun && state.selected?.id === state.activeRun) {
        scheduleRenderMain()
      }
    },
    onUserMessage: (text) => {
      // 只有本次会话的第一句才当标题
      if (!state.pendingTitle) {
        state.pendingTitle = text.replace(/\s+/g, ' ').slice(0, 40)
      }
    },
    onStarted: (s) => {
      state.activeRun = s.run
      state.thinking = true
      // 从分组菜单里发起的：新会话建好就归到那个组
      if (state.pendingGroupId) {
        state.assignments[s.run] = state.pendingGroupId
        state.pendingGroupId = null
        saveState()
      }
      // 新会话还没有 summary.json，先让它以"进行中"出现在左栏
      state.panel = 'sessions'
      state.sidebarCollapsed = false
      // 新会话的 summary.json 要跑完才写，先造一个占位让右侧能显示它的轨迹
      state.selected = {
        id: s.run,
        model: s.model,
        ok: false,
        reason: 'running',
        steps: 0,
        elapsedS: 0,
        cost: 0,
        cacheHitRate: 0,
        title: s.run,
        subtitle: s.workspace,
        suspicious: false,
        answer: null,
        error: null,
        raw: {},
      }
      void refreshAll()
    },
    onStopped: () => {
      state.activeRun = null
      state.thinking = false
      state.pendingTitle = ''
      // 跑完了：summary.json 已落盘，刷新后按 id 换成真实数据
      const finishedId = state.selected?.id ?? null
      void refreshAll().then(() => {
        if (!finishedId) return
        // 让列表里的同名条目成为选中项（标题/步数/成本都正确）
        const found = document.querySelector('.session[data-run="' + finishedId + '"]')
        if (found instanceof HTMLElement) found.click()
      })
    },
  })
  mainCol.append(composer.footer)
}

// ---------- 渲染 ----------

/** 只改选中态，不重建左栏（重建会让 hover/过渡重算，看着闪）。 */
function updateSelection(): void {
  const id = state.selected?.id ?? null
  for (const node of document.querySelectorAll<HTMLElement>('.session[data-run]')) {
    node.classList.toggle('selected', node.dataset.run === id)
  }
}

/** 右侧渲染节流：一帧内多次事件只渲染一次。 */
let mainRenderPending = false
function scheduleRenderMain(): void {
  if (mainRenderPending) return
  mainRenderPending = true
  requestAnimationFrame(() => {
    mainRenderPending = false
    void renderMain()
  })
}

async function renderMain(): Promise<void> {
  if (!state.selected) {
    const box = el('div', 'empty')
    box.append(icon('chat', { size: 40 }))
    box.append(el('h2', '', state.activeRun ? '会话已启动' : '开始一个新的对话'))
    box.append(el('p', '', state.activeRun
      ? `会话 ${state.activeRun} 正在运行，说一句话让它开始干活。`
      : '在底部输入任务，或从左侧选一条历史会话。'))
    box.append(el('div', 'empty-tips', 'Enter 发送 · Shift+Enter 换行 · 右上角 ⚙ 改模型与密钥'))
    main.replaceChildren(box)
    return
  }
  const opts = {
    engine: state.engine,
    root: state.roots[state.engine],
    run: state.selected,
    thinking: state.thinking && state.selected.id === state.activeRun,
    files: state.selected.id === state.activeRun ? state.delivered : [],
    scrollState: state.scroll,
    onBack: () => { state.selected = null; void refreshAll() },
  }
  main.replaceChildren(
    state.viewMode === 'trajectory'
      ? await renderTrajectory(opts)
      : await renderBubbles(opts),
  )
}

async function refreshAll(): Promise<void> {
  ensureComposer()
  // 重建期间关掉过渡：否则新元素插入时 hover/选中态会从无到有地"淡入"，看着像闪
  body.classList.add('no-anim')
  if (sidebar) sidebar.remove()
  if (activityBar) activityBar.remove()

  activityBar = renderActivity({
    active: state.panel,
    onSelect: (id) => {
      if (id === state.panel) {
        // 再点一次同面板 = 收起 / 展开左栏
        state.sidebarCollapsed = !state.sidebarCollapsed
      } else {
        state.panel = id
        state.sidebarCollapsed = false
      }
      saveState()
      void refreshAll()
    },
  })

  let panel: HTMLElement
  try {
    panel = await panels.renderSidePanel()
  } catch (e) {
    panel = el('div', 'hint', '面板渲染失败：' + String(e))
  }
  sidebar = el('div', 'side-panel')
  if (state.sidebarCollapsed) sidebar.classList.add('collapsed')
  sidebar.append(panel)

  body.replaceChildren(activityBar, sidebar, mainCol)
  try {
    await renderMain()
  } catch (e) {
    main.replaceChildren(el('div', 'hint', '内容渲染失败：' + String(e)))
  }
  requestAnimationFrame(() => body.classList.remove('no-anim'))
}

// ---------- 事件 ----------

function syncViewButtons(): void {
  btnBubbles.classList.toggle('active', state.viewMode === 'bubbles')
  btnTrajectory.classList.toggle('active', state.viewMode === 'trajectory')
}

btnBubbles.addEventListener('click', () => {
  state.viewMode = 'bubbles'
  saveState()
  syncViewButtons()
  void renderMain()
})
btnTrajectory.addEventListener('click', () => {
  state.viewMode = 'trajectory'
  saveState()
  syncViewButtons()
  void renderMain()
})

reloadBtn.addEventListener('click', () => { void refreshAll() })

function openSettings(): void {
  if (document.querySelector('dialog.settings')) return
  const dlg = renderSettings({
    values: {
      engine: state.engine,
      roots: { ...state.roots },
      workdir: state.workdir,
      model: state.model,
      python: state.python,
      apiKeys: { ...state.apiKeys },
      groups: state.groups.map((g) => ({ ...g })),
      assignments: { ...state.assignments },
      viewMode: state.viewMode,
      sidebarCollapsed: state.sidebarCollapsed,
    },
    version: __APP_VERSION__,
    onSave: (next) => {
      state.engine = next.engine
      state.roots = { ...next.roots }
      state.workdir = next.workdir
      state.model = next.model
      state.python = next.python
      state.apiKeys = { ...next.apiKeys }
      state.groups = next.groups.map((g) => ({ ...g }))
      state.assignments = { ...next.assignments }
      state.viewMode = next.viewMode
      state.sidebarCollapsed = next.sidebarCollapsed
      state.selected = null
      saveState()
      syncViewButtons()
      // 配置变了，重建 composer（ciciRoot / workdir / model 都变了）
      if (composer) {
        composer.footer.remove()
        composer = null
      }
      void refreshAll()
    },
  })
  document.body.append(dlg)
  dlg.showModal()
  dlg.focus()          // 焦点给面板本身，避免关闭按钮上出现焦点环
}

settingsBtn.addEventListener('click', openSettings)

// 直达：#/settings（方便截图和分享）
if (location.hash === '#/settings') {
  openSettings()
}

// ---------- 启动 ----------

export async function bootstrap(): Promise<void> {
  syncViewButtons()
  await hydrateDefaults()
  // dev 预览（无 Tauri）：默认选中第一条 mock 会话，直接能看到轨迹视图
  if (!hasRuntime() && !state.selected && MOCK_RUNS[0]) {
    state.selected = MOCK_RUNS[0]
  }
  await refreshAll()
}
