# DeepSeek Harness 实现方案调研

> 调研对象：`github.com/deepseek-ai/deepseek-harness`（29.2 万 star，TypeScript monorepo）
> 目的：为 Cici 的交付型前端（`Front-end/`）找可借鉴的设计
> 日期：2026-12-09

---

## 一、总体事实

| 项 | 值 |
|---|---|
| 语言 | TypeScript（monorepo，pnpm workspace） |
| 定位 | "Everything is a Plugin" |
| 三端 | `apps/cli` / `apps/web` / `apps/desktop` |
| 构建 | tsdown（库）+ Vite（web）+ electron-builder（桌面） |
| 测试 | vitest（多套配置：unit / web / e2e / snapshot / perf） |
| 桌面 | Electron 44 + electron-updater + 原生模块（koffi FFI、shared-texture） |
| UI 框架 | **React，但由插件提供，shell 不打包** |

---

## 二、架构：一切皆插件（Cordis）

底层框架叫 **Cordis**：插件向共享 context 贡献「服务 / 类型化事件 / 可撤销的副作用」。

> "There is no privileged core to patch" —— 连模型适配器、工具注册表、会话日志、**agent 循环本身**都是插件。

**三层组合单位**：

| 概念 | 含义 |
|---|---|
| **profile** | 一个命名的组合（存于 Harness home），列出它堆叠的 bundle，自带 `cordis.patch.yml` |
| **bundle** | 分发格式：一组 Cordis 配置行 + 它们挂载的代码，可被上层 patch |
| **plugin** | 最小单元，注册即副作用，卸载即回滚 |

内置 profile：`web` / `headless` / `sdk` / `sdk-minimal` / `acp`。

`dsh-base` 是共享第一层（模型适配、工具、持久化、沙箱、审批策略、设置、凭证、遥测），
`dsh-web-app` / `dsh-headless` / `dsh-sdk-app` / `dsh-acp-app` 各自叠加。

**对我们的意义**：这套东西是为「可替换的 agent 平台」设计的。Cici 是单体内核，
没必要引入 Cordis，但「profile / bundle」的分层思路可以借来组织我们的前端数据源。

---

## 三、desktop 的三个 app

```
apps/desktop             Electron shell（@deepseek-ai/dsh-desktop）
apps/desktop-host        私有 Node 宿主进程（koffi FFI、workspace、account、jobs、schedule）
apps/desktop-publisher   发布工具
```

`apps/desktop/src` 有 **80+ 个文件**，全是主进程职责：

| 类别 | 文件（举例） |
|---|---|
| 窗口与壳 | `main.ts` `welcome-window.ts` `update-window.ts` `mandatory-update-window.ts` |
| preload（13 个） | `preload-app` `preload-browser` `preload-menu` `preload-platform` `preload-theme` `preload-update-dialog` … |
| 更新 | `update-coordinator` `update-schedule` `update-journal` `update-channel` `mandatory-update-policy` |
| 系统集成 | `tray.ts` `single-instance.ts` `keybindings.ts` `microphone-permissions.ts` `login-shell-environment.ts` |
| 运行时 | `host-process.ts` `host-protocol.ts` `runtime-tree.ts` `backend-controller.ts` |
| 故障 | `crash-report.ts` `fatal-recovery.ts` `startup-error.ts` |

**关键观察**：`apps/desktop/renderer/` 只有 4 个原生 HTML + 几个 CSS/JS
（`welcome` / `update-dialog` / `mandatory-update` / `shell-theme.js`）——
Electron 只负责「壳」，真正的产品 UI 在 `packages/client`。

**升级链路**做得极重（更新协调器 + 日志 + 通道 + 强制更新策略 + 签名校验 + 安装器测试），
说明桌面交付的主要成本不在 UI，在**分发与更新**。

---

## 四、UI 层：100+ 个 `ui-*` 插件包

`packages/client/` 下按功能拆成独立包：

```
ui-theme          设计 token（唯一权威）
ui-primitives     基础组件目录（唯一跨包通道）
ui-layout / ui-slots / ui-renderer
ui-chat / ui-conversation / ui-trajectory      ← 核心视图
ui-tool / ui-plan / ui-session / ui-sidebar-*
ui-settings-*（8 个）/ ui-plugin-*（3 个）/ …
```

### 一个反直觉的规则：shell 禁止打包 React

`apps/web/reject-react.ts` 是 Vite 插件，模块图里出现 `react` / `react-dom` 就**构建报错**：

> The `@deepseek-ai/dsh-client-ui-react` Client row supplies React to every plugin through the **module table**,
> so the shell bundles no copy of it.

即：**shell 是空壳，React 由插件在运行时注入**。这样多个插件共享同一个 React 实例，避免双份运行时。

**对我们的意义**：我们只有 3 个页面，不需要插件化。但这个「shell 不承担 UI 库」的思想可以简化理解——
**把 UI 库当外部依赖，别把 shell 和组件库绑死**。

---

## 五、核心参考：`ui-trajectory`（轨迹视图）

这是最值得抄的部分——正好对应我们要做的「transcript 时间线」。

### 5.1 记录类型是闭集

```ts
type TrajectoryCellKind =
  | 'system' | 'user' | 'context' | 'compacted'
  | 'message' | 'tool' | 'subtool'
```

`subtool` 是嵌套在 tool 下的子调用（例如一个工具内部又调了别的工具）。

### 5.2 每条记录的字段（节选）

```ts
interface TrajectoryCellProps {
  index: number               // 1-based，显示为 #N
  recordId?: string           // 投影稳定的身份
  kind: TrajectoryCellKind
  text: string                // 单行摘要（CSS ellipsis）
  previewMarkdown?: string    // 原始 Markdown，由消费方转成单行摘要
  opensTurn?: boolean         // 这条 user 记录是否开启新 turn
  sourceSeq?: number          // 会话事件 seq，用于跨记录跳转
  requestOnly?: boolean       // 纯分隔锚点，无可见记录
  inputDetail?: string        // 详情面板：完整输入
  outputDetail?: string       // 详情面板：完整输出
  thinkingDetail?: string     // reasoning 内容
  schemaDetail?: string       // 调用时模型看到的工具 schema
  result?: string             // tool 结果摘要
  callId?: string             // 关联 tool 调用
  isError?: boolean
  timeSeconds: number | null  // 自身耗时；未知为 null
  startedAt?: number | null   // 真正开始的时刻（epoch ms）
  input? / cacheRead? / cacheWrite? / output? / think?   // token 分项
  assistantMetrics?: AssistantMetricDetail  // TTFT / 解码吞吐
}
```

**要点**：
- 摘要（`text`）与详情（`inputDetail` / `outputDetail`）**分开存**，列表只渲染摘要
- `timeSeconds: number | null` —— **null 表示"不知道"，不是 0**
- `startedAt` 与 `timeSeconds` 分开：一个用于时间线定位，一个用于显示耗时

### 5.3 稳定身份：前插更早的记录时不能漂移

```ts
function trajectoryRecordId(cell) {
  if (cell.recordId !== undefined) return cell.recordId
  if (cell.callId !== undefined) return `${cell.kind}\0call\0${cell.callId}`
  if (cell.sourceSeq !== undefined) return `${cell.kind}\0seq\0${cell.sourceSeq}`
  return `${cell.kind}\0index\0${cell.index}`
}
```

优先级：显式 id → 工具调用 id → 事件 seq → 位置索引（最后兜底）。

**为什么重要**：长历史是「按需向前加载」的，新记录插在头部时，
如果身份只用 index，所有行的 key 都会变，React 会重渲染整个列表。

### 5.4 虚拟行：零高度记录不能独立成行

```ts
const CONTENT_ROW_HEIGHT = 30
const COLLAPSED_SUMMARY_HEIGHT = 20
const TERMINAL_BOUNDARY_HEIGHT = 9

function groupTrajectoryVirtualRows(records) {
  // requestOnly 记录挂到下一个内容行；尾部残留单独成行
}
```

**规则**：
- 行高**固定常量**（30 / 20 / 9），不测量 DOM
- `requestOnly`（纯分隔锚点）并入下一条内容行，虚拟器永远不持有零高度项
- 尾部残留的分隔符保留自己的行高（CSS 负责下方留白）

### 5.5 时间线：4 种投影 + 3 条泳道

```ts
type TrajectoryTimelineMode = 'sequence' | 'duration' | 'time' | 'actual'
```

| 模式 | 横轴 |
|---|---|
| `sequence` | 操作序号（等宽） |
| `duration` | 记录到的耗时（空闲压缩） |
| `time` | 墙钟时间 |
| `actual` | 真实耗时（含空闲） |

**3 条泳道**：

```ts
lane 0 → system / user / context      （对话层）
lane 1 → message / compacted          （模型层）
lane 2 → tool / subtool               （操作层）
```

每个 span：`{start, end, index, isError, kind, label, lane}`；turn 边界单独记 `{turn, time}`。

### 5.6 交互细节（README 里明确写的）

| 行为 | 规则 |
|---|---|
| **长历史打开位置** | 从**尾部**开始，向上按页加载更早的记录，只渲染可见行 |
| **流式跟随** | 跟随尾部滚动；**用户一往上滚就停止跟随** |
| **不编造时间** | 进行中的记录只显示开始标记，**不显示已用时间** |
| **折叠独立** | turns / calls / subcalls 各自折叠；subcall 折叠成父工具下的一行摘要 |
| **搜索** | 覆盖已折叠的子调用；跨视图检查时展开对应的调用 |
| **窄屏** | 工具栏与搜索自动换行 |
| **Code tab** | 换行开关、`{}` 切换原始 JSON（保留记录的空白）、精确复制（含尾随换行） |
| **输出** | 保留记录原文；完整 JSON 对象/数组用树渲染 |
| **语言识别** | 只认 TypeScript / Python；提示缺失或冲突时按纯文本显示 |

---

## 六、样式体系

`packages/client/ui-theme/src/styles/` 是唯一权威（`design-platform.css` 30KB + base/corner-shape/scrollbar/...）。
`docs/web-styling.md` 立了这些规矩：

| 规则 | 内容 |
|---|---|
| **token 归属** | 全局样式只能在 `ui-theme`；组件样式写在自己旁边的 CSS Modules |
| **语义别名** | feature 组件只用 `--dsw-alias-*`，**不许出现 hex / rgb / white / black 字面值** |
| **禁止组件库** | "do not add a component library or Tailwind"，只允许 CSS Modules + `clsx` |
| **明暗** | 用 `light-dark()` 走主题变量；图片/canvas/第三方主题在 JS 里分支，**只认 `active.colorScheme`** |
| **字体** | 字号必须配行高，优先用主题的排版变量 |
| **不改写主题属性** | feature 插件不许读写 `body[data-ds-dark-theme]`（有 lint 检查） |

**圆角规范**（`docs/ui-radius.md`）按「角色 + 尺寸」定，不是随意挑：

| 角色 | 高度 | 圆角 | token |
|---|---|---|---|
| 小细节（keycap、行内代码） | < H20 | R4 | `--dsw-radius-xs` |
| 紧凑控件（小按钮、紧凑菜单项） | H20–28 | R8 | `--dsw-radius-sm` |
| 标准控件 / 单行单元格 | H32–40 | R12 | `--dsw-radius-md` |
| 大控件 / 成组内容 | 更大 | 更多档 | … |

嵌套区域、hover 填充、背景、描边要**对齐**，不能各写各的。

---

## 七、能抄什么、不能抄什么

### 值得抄（设计层面）

| 项 | 怎么用 |
|---|---|
| **CellKind 闭集** | 我们的 transcript 事件也是闭集，直接定义 7 种 |
| **摘要/详情分离** | 列表只渲染 `text`，点开才读 `inputDetail` / `outputDetail` |
| **稳定身份** | seq 优先、index 兜底，前插不漂移 |
| **固定行高虚拟滚动** | 30/20/9 三个常量，不测 DOM |
| **null ≠ 0** | 未知耗时显示 `—`，不显示 `0ms` |
| **不编造时间** | 进行中的记录只显示开始标记 |
| **tail-follow + 用户上滚即停** | 流式体验的关键细节 |
| **4 种时间线投影 + 3 泳道** | 序列/时长/时间/真实，我们能做前两个就够 |
| **语义 token + 禁字面颜色** | 纯 CSS 也适用，用 CSS 变量强制 |

### 不要抄

| 项 | 理由 |
|---|---|
| **Electron** | 交付要"双击能开"：Electron 包 100MB 起，静态 HTML 几 MB |
| **Cordis 插件树** | 为「平台可替换」设计；我们只有 3 个页面 |
| **100+ 个 ui-\* 包** | 为第三方插件各带 UI；拆包只增加复杂度 |
| **React + module table** | 我们零框架；原生 DOM 足够，也不用处理双 React 实例 |
| **升级/签名/安装器体系** | 那是桌面分发的成本，静态包不需要 |

---

## 八、对我们的方案（v0.1.0）

```
TypeScript + Vite + 原生 DOM + CSS 变量
交付：静态包 + 数据内联（file:// 双击可开）
```

| 页 | 内容 | 借自 |
|---|---|---|
| **概览** | run 列表：题 / 模型 / 档位 / 成功率 / 步数 / 成本 / suspicious | — |
| **轨迹** | transcript 时间线：turn 分组、折叠、tail-follow、点开看输入输出与耗时 | ui-trajectory |

**数据模型**（照 5.2 简化）：

```ts
type CellKind = 'system' | 'user' | 'assistant' | 'tool' | 'escape' | 'stagnation' | 'done'

interface Cell {
  index: number
  id: string                 // seq 或 call_id 派生，前插不漂移
  kind: CellKind
  text: string               // 单行摘要
  inputDetail?: string
  outputDetail?: string
  isError?: boolean
  timeSeconds: number | null // null = 未知，显示 —
  startedAt?: number
  input?: number; output?: number; cacheRead?: number
}
```

**样式纪律**（照第六节，但适配纯 CSS）：

- 所有颜色/圆角/间距走 CSS 变量（`--cici-*`），组件样式里**不写字面值**
- 明暗用 `prefers-color-scheme` + `light-dark()`
- 不引入 Tailwind / 组件库
- 圆角按角色定档（4 / 8 / 12）

---

## 九、附：值得再看的文件

| 路径 | 为什么 |
|---|---|
| `docs/web-styling.md` | 样式纪律的完整版 |
| `docs/ui-radius.md` | 圆角与嵌套几何 |
| `docs/architecture.md` | Cordis 与 profile/bundle |
| `packages/client/ui-trajectory/src/client/trajectory-record.ts` | 数据模型权威定义 |
| `packages/client/ui-trajectory/src/client/trajectory-virtual-rows.ts` | 虚拟行投影（80 行，很小） |
| `packages/client/ui-trajectory/src/client/timeline.ts` | 时间线四模式 |
| `packages/client/ui-trajectory/src/client/trajectory-search-index.ts` | 搜索索引 |
| `apps/web/reject-react.ts` | shell 不打包 React 的构建规则 |
