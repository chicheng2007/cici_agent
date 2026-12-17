# Cici Desktop v0.1.0

Cici 的桌面窗口：本地运行，看两个引擎（Cici / Normal Cici）跑过什么。

**Tauri v2 + TypeScript**，包 ~8MB（复用系统 WebView2），不是 Electron。

---

## 两个引擎

程序里可以切换，数据源不同：

| 引擎 | 对应 | 数据 | 标题来源 |
|---|---|---|---|
| **cc** | `D:\piwork\Cici`（CTF 版） | `runs/<tag>/summary.json` | `challenge` + 档位 |
| **ncc** | Normal Cici（通用版，不在本仓库） | 同上 | `task` + 检查命令 |

两个引擎共用同一套内核，所以 `transcript.jsonl` 格式完全一致 —— 只有 `summary.json`
的字段不同，差异在 `src/engines/` + `src-tauri/src/engines.rs` 里吸收。

根目录可以改（顶部输入框），选择存 localStorage。

---

## 架构

```
src/                      前端：TS + Vite + 原生 DOM
├── main.ts               入口（样式 + bootstrap）
├── app.ts                装配：骨架、右侧渲染、composer 事件
├── app/panels.ts         左栏面板（会话/技能/插件/MCP）+ 分组增删改
├── core/types.ts         数据模型 + IPC 契约
├── core/ipc.ts           invoke 封装（dev 模式自动退回假数据）
├── core/state.ts         设置 + 会话态（持久化与非持久化分开）
├── engines/index.ts      引擎注册表与归一化
├── views/sidebar/        会话列表：index / row / menu / groups / types
├── views/*.ts            其余视图：list / trajectory / bubbles / composer …
├── ui/                   dom / icon / prompt 小工具
└── styles/               app.css = @import 入口，17 个区块文件按行序引入
```

**IPC 契约**（`src/core/types.ts` 与 `src-tauri/src/lib.rs` 一一对应）：

| 命令 | 入参 | 返回 |
|---|---|---|
| `list_runs` | `engine, root` | `RunSummary[]`（按 mtime 倒序） |
| `read_transcript` | `engine, root, runId, fromBytes` | `{lines, nextBytes, eof}` |
| `default_root` | `engine` | `string` |

渲染进程不直接碰 fs —— 所有读写都走这三个命令。

---

## 开发

**必须在 Windows 侧跑**（WSL 里没有 Rust；Tauri 的产物是原生窗口）。

```powershell
cd D:\piwork\Front-end
npm install
npm run tauri dev        # 开发：热重载 + 原生窗口
```

只调 UI 时可以在 WSL 里跑 Vite（没有 Tauri 运行时，列表用假数据）：

```bash
npm install
npm run dev              # 浏览器打开 http://localhost:5183
```

### 检查

```bash
npm run typecheck        # tsc --noEmit
npm test                 # vitest
npm run check:version    # 版本号六处一致
```

### 出包

```powershell
npm run tauri icon path\to\icon.png   # 生成图标（首次）
npm run tauri build                   # 产物：src-tauri\target\release\bundle\msi\*.msi
```

---

## 当前进度（v0.1.0 骨架）

| 能力 | 状态 |
|---|---|
| 窗口 + 顶部栏 + 引擎切换 | ✓ |
| 运行列表（含越界标记） | ✓ |
| 轨迹页（事件投影，全量渲染） | ✓ 骨架 |
| 增量读 transcript（Rust 侧） | ✓ |
| 虚拟滚动 + tail-follow | ✗ v0.1.1 |
| 详情面板（点开看输入输出） | ✗ v0.1.1 |
| 启动任务 | ✗ v0.2.0 |
| 图标 / 安装包 | ✗ |

---

## 设计来源

轨迹页的交互参照 DeepSeek Harness 的 `ui-trajectory`，调研笔记见
[`docs/research-deepseek-harness.md`](docs/research-deepseek-harness.md)。
关键几条：摘要与详情分离、`timeSeconds: null` 表示未知、稳定身份不漂移、固定行高。

样式照它的纪律：所有颜色/圆角/间距走 `--cici-*` 语义变量，组件里不写字面值，
明暗用 `light-dark()`，不引组件库和 Tailwind。
