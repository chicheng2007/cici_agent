# 变更记录

格式：`## [版本] - 日期`，最新在最上面。版本号约定见 `VERSIONING.md`。

## [0.5.3] - 2026-12-11

**助手输出按 Markdown 渲染**，用户气泡贴右；技能空态改成两行。

### 改了什么

- **助手回复渲染 Markdown**：代码块（```）、列表（- / 1.）、`#` 标题、**粗体**、*斜体*、`行内代码`
  都用真正的 DOM 渲染，不再显示成「第一行 + 展开 → 原文」。新增 `src/ui/markdown.ts`（不引依赖，
  全部走 `textContent`，不拼 innerHTML）。
- **用户消息贴右**：`.msg.role-user` 加 `margin-left: auto` + `width: fit-content`，短消息不再撑满 78%
  的宽度、和右边界之间留一大块空白。
- **技能空态改两行**：标题「还没有技能」+ 副标题「点右上角 + 新建一个」，居中显示，不再被挤成一行两段。
- 代码块样式：等宽字体、极淡底色、圆角、超宽横向滚动。

### 验证

`tsc` / `vite build` / vitest **92 项**全过（新增 `tests/markdown.test.ts` 5 项：代码块 / 行内格式 /
列表 / 标题与段落 / HTML 不当标签执行）。

## [0.5.2] - 2026-12-11

**修 7 个实际用起来会卡住的问题**。一条是刷新链路的硬伤（读不到 runs 就把整个侧栏干掉），
一条是选择器把路径当转义符。

### 修了什么

1. **新建分组后侧栏不出现（或很久才出现）**：`renderSidebar` 在 `listRuns` 失败时直接 `return`，
   分组跟着一起没了。现在失败也照常画分组，只在列表里加一行错误提示。
2. **分组无法折叠**：`group.key` 就是工作区路径，`querySelector('[data-group="D:\..."]')`
   把反斜杠当转义 → 抛异常，折叠逻辑整段没执行。改成遍历子节点比对 `dataset.group`。
3. **点「返回」后分组消失**：同 1（runs 读失败整栏空白）；另外 `refreshAll` 现在兜住面板/内容渲染异常，
   出错时显示错误行而不是留一片空白。
4. **技能创建只能写名字**：新增技能编辑框（名字 / 适用 / 标签 / 正文），新建走它，列表里多了「编辑」按钮。
5. **工作目录不能自选**：后端加 `pick_dir`（`rfd` 原生目录对话框），设置里「根目录 / 工作目录」
   都有「浏览…」按钮。
6. **交付时没有总结**：气泡末尾加运行总结卡片（完成 / 未完成、步数、耗时、成本、缓存命中、答案）。
7. **工具详情只显示在右半边**：`.tool-detail` 展开时占满整行（`flex-wrap` + `flex: 1 0 100%`）。

### 验证

`tsc` / `vite build` / vitest 86 项全过；`cargo` 重新编译（新增 `rfd`），安装包 3.0 MB。

## [0.5.1] - 2026-12-11

**界面重做（Claude 的暖白 + 陶土橙，苹果的排版与控件）+ 逻辑修复 + 精简**。功能面不变，但去掉了重复与不该给用户看的入口。

### 视觉

- 色板换成暖白纸感（`#faf9f7` / 深色 `#17181a`），强调色改陶土橙（`#c96442`）
- 标题用衬线（Claude 的杂志感），正文 system-ui；字号层级 11 / 12.5 / 13.5 / 16 / 24
- 顶栏毛玻璃（`backdrop-filter` + 半透明）、品牌小方块、分段控件改成胶囊
- 输入条改成浮动卡片（大圆角 + 软阴影 + 陶土橙胶囊按钮）
- 气泡视图：助手正文不加框；工具调用改成一行等宽灰条；用户消息右侧浅橙气泡；头部 sticky（滚动时标题/返回一直可见）
- 空态改成居中大字 + 快捷键提示

### 逻辑修复

- **默认根不再硬编码 `D:/piwork/...`**：留空，首次启动由 `app_home` 填 `%APPDATA%\dev.cici.desktop`
- **默认模型 `deepseek-flash` → `deepseek-chat`**（前者不是 DeepSeek 现有模型名）
- **没配 key 不再前端拦截**：引擎自己读 `.cici/config.json` / 环境变量，真缺 key 照样能在界面看到 fatal
- **设置保存不再污染**：只持久化 Settings 字段，`panel` / `thinking` 等 UI 态不写 localStorage
- **会话时间**兼容 `desktop-<unix 秒>` 的 run id（原来只认 `YYYYMMDD-HHMMSS`，Rust 引擎的会话全部没时间）
- **尾部跟随是死的**：原来监听不滚动的 `.bubbles-list`，改成监听真正滚动的 `.content`
- **气泡重复卡片**：删掉 `layout.css` 里旧的 `.msg-text` 卡片规则（每条助手消息都套白框的元凶）
- Python 路径不再默写成 `"python"`（0.4.4 之前「跳过引擎」的根源）

### 精简（删重复 / 隐藏不该给用户的）

- 活动栏只留 **会话 / 技能**：删掉「插件」「MCP」两个占位面板与 `views/placeholder.ts`
- 设置删掉「引擎」选择卡片（Rust 引擎只有一套，cc/ncc 是 Python 时代的历史）
- 设置删掉「Python 路径」高级项（Rust 引擎不用 Python）
- 顶栏删掉引擎标签与 dev 提示（dev 提示只在无运行时出现，生产无意义）
- 图标库 448 → 24 条（按实际引用），`ICON_USAGE` / `renderIcon` 删除
- 删 `views/list.ts` + `styles/list.css`（旧列表视图）、`migrateLegacyState`、`hasIcon`
- 死样式：`.chat-drawer` / `.drawer-*` / `.chat-list` / `.sidebar-foot` / `.add-group` / `.session.dragging`
- JS 103.8 kB → **66.8 kB**，CSS 27.4 → 24.9 kB

### 验证

`tsc` / `vite build` / vitest 86 项全过；界面在 1240×820 下用 Edge headless 逐屏截图核对。

## [0.5.0] - 2026-12-11

**引擎换成 Rust 版**：桌面端不再带 PyInstaller 打包的 Python 引擎，换成单个 `cici-engine.exe`（3.8 MB），自带 bridge 协议。

### 为什么

- Python 引擎是 onefile 打包，每次启动先解压到临时目录（首次 1~2 秒）；Rust 版直接起。
- 引擎与内核现在是同一份 Rust 代码（cici-core-rust 1.0.0），热路径比 C++ 版快 1.5~3.3×。
- 前端在 0.4.5 分层后，引擎侧也按 `cli / config / provider / tools / compact / session / runner / bridge` 分层。

### 引擎接口（与 `src-tauri/src/session.rs` 对齐）

```
cici-engine.exe bridge --workdir W --model M --tag T --task ""
stdin   {"type":"user","text":"..."} / {"type":"exit"}
stdout  {"kind":"...","step":N,"data":{...}}
        user_input / step_start / assistant / tool_start / tool_end /
        awaiting_input / done / fatal
落盘    runs/<tag>/transcript.jsonl  {seq,kind,step,data}
        runs/<tag>/summary.json      task/model/ok/reason/steps/elapsed_s/
                                     cost/cache_hit_rate/answer/error/workdir
```

### 路径

全部相对：runs 根回落顺序 `--root > CICI_ROOT > exe 同级 > cwd`；配置回落
`--config > 当前目录 .cici > exe 同级 .cici > $HOME/.cici`。安装包把引擎放到
`%APPDATA%\dev.cici.desktop\cici-engine.exe`，runs/workspace/skills 就在它旁边。

### 验证

- 引擎单独跑：mock 全流程、无 key → `fatal` 事件、`runs/<tag>/summary.json` 字段与
  `engines.rs::normalize` 一致
- 解压到任意路径后启动，产物落在 exe 同级（无绝对路径依赖）
- `npm run build` + `vitest run`（86 项）通过

## [0.4.5] - 2026-12-11

**前端按分层重构 + 清掉 13G 构建产物**。只移动与拆分，不改行为。

### 为什么

- `src-tauri/target` 里 debug 10G、release 2.5G，而实际代码只有 250K；git 里还压着一批没提交的删除（`scripts/*.ps1`、`shot-*.png`），看起来“很乱”。
- `main.ts` 572 行混了骨架、状态、渲染、事件；`views/sidebar.ts` 463 行混了分组、菜单、行渲染；`app.css` 1449 行。加功能只能往大文件里塞。

### 结构

```
src/
├── main.ts              入口（样式 + bootstrap）
├── app.ts               装配：骨架、右侧渲染、composer 事件
├── app/panels.ts        左栏面板 + 分组增删改
├── core/                types / ipc / state（设置与会话态）
├── views/sidebar/       index / row / menu / groups / types
├── views/*              其余视图不变
└── styles/              app.css 变入口，17 个区块文件按原行序 @import
```

### 验证

- `tsc --noEmit` 通过；`vite build` 通过（CSS 27.41 kB）
- `vitest run`：7 个文件 86 项全过
- 测试里的 import 跟到 `core/types`、`core/ipc`
- `src-tauri/target` 已清理（13G → 186M），NSIS 安装包移到 `releases/`（已 gitignore）

## [0.4.4] - 2026-12-09

**「填了 key 也不回复」的真正原因**：引擎根本没被启动，跑的是 `python -m cici`。

### 根因

`session.rs` 里选择可执行文件的顺序反了（伪代码）：

```
python  = 用户配置的 python 优先
         引擎只是「没有 python 时」的备选
```

而 `cfg.python` 里**存着旧版的默认值 `"python"`**（0.4.0 时代的 `defaultSettings().python`）。
于是实际执行的是：

```
python.exe -m cici bridge
→ No module named cici.__main__; 'cici' is a package and cannot be directly executed
```

引擎文件明明就在 `<root>/cici-engine.exe`，却从来没被用过。

### 修法

**引擎优先**，python 只作备选：

```
1) 有引擎 → 用引擎
2) 其次 → 用户指定的 python
3) 最后 → 自动探测 python
```

前端也清掉旧默认值：`normalizeSettings` 把裸 `"python"` / `"python3"` 当作「没填」。

### 为什么之前没发现

- 我用 CDP 直接调 `session_start` 并手传 `python: ""` 时是好的
- 走 UI 时 `state.python` 从 localStorage 读出来是 `"python"`，行为就不一样
- 而且主进程的 `eprintln!` 不进 `session:stderr` 事件，日志看不到
## [0.4.3] - 2026-12-09

**填了 key 却仍报缺 key**：key 填在「通义千问」栏，模型却是 `deepseek-flash`。
测试 82 → 86。

### 原因

`pickKey()` 严格按模型名选 provider：

```ts
const provider = model.startsWith('qwen') ? 'qwen'
  : model.startsWith('deepseek') ? 'deepseek' : ''
const key = s.apiKeys[provider]      // 另一栏填的 key 完全被忽略
```

默认模型是 `deepseek-flash`，所以只填「通义千问」那栏时 `apiKey` 是 `undefined`，
引擎收到空 key → `fatal: 缺 key`。

### 修法

加一层兜底：**只填了一个 key 时就用它**，不管填在哪栏。

```
1) 首选：模型对应的那栏
2) 兜底：只填了一个 key 就用它——用户很可能填到了另一栏
3) 都没有 → undefined（引擎会退回 .env）
```

### 测试

- 模型 deepseek + 只填 qwen 栏 → 返回 qwen 的 key
- 两栏都填 → 严格按模型选
- 一栏都没有 → undefined
## [0.4.2] - 2026-12-09

**「发出去没回复」时什么都看不到**。测试 81 → 82。

### 现象

换设备后填消息发送，按钮变「停止」但右侧没有任何输出，也不报错——用户完全不知道发生了什么。

### 原因

两条信息都没被显示：

1. 引擎一启动就 `fatal`（最常见：没配 API key），事件到了前端，但 `composer` 的 `onEvent` 只做了「停止按钮」，**没把 error 文字显示出来**
2. 引擎往 stderr 打的日志（比如缺 key 那条）也没人显示

### 修法

- `composer.onSessionLine`：`fatal` 时 `showError('引擎报错：' + error)`；`stderr` 事件也冒出来
- **启动前先查 key**：`ensureStarted` 里如果 `getConfig().apiKey` 为空，直接提示「右上角 ⚙ 设置 → API 密钥，填 DeepSeek 的 key」，不白起一次引擎

### 测试

新增一条：没配 key 时点发送 → 输入框底部出现「API 密钥」提示，且 `activeRun()` 仍是 null。
## [0.4.1] - 2026-12-09

**修换机即坏**：默认路径写死成开发机的 `D:/piwork/...`，用户机器没有 D 盘就报「找不到 runs 目录」。

反馈来源：`C:\Users\cc\Desktop\调试记录.md`（用户在另一台机器装的包）。

### 修了什么

**1. 默认根目录改成应用数据目录**

新增 `src-tauri/src/home.rs`：

- 首次启动建好 `%APPDATA%\dev.cici.desktop\{runs,cici,skills,workspace}`
- 把安装包里的 `cici-engine.exe` 复制进去（这样 ciciRoot 下能找到引擎）
- `default_root` 命令优先返回它，源码模式才退回引擎硬编码路径

前端启动时调 `app_home` 回填 `roots` / `workdir`（只对空值或旧开发机路径生效）。

**2. `ciciRoot` 校验放宽**

原来要求 `<root>/cici` 目录必须存在——但安装包模式没有源码包。改成：

```
有 cici/ 包 或 有 cici-engine.exe   → 都算可用的根
```

**3. 引擎查找顺序**

`ciciRoot/cici-engine.exe` → 安装目录（exe 同级 / resources/）→ 系统 python

**4. 默认工作目录**

不再写死 `D:/ccWorkspace`，用 `<home>/workspace`；老值（`D:/piwork/workspace`、`D:/ccWorkspace`）自动迁移。

### 调试记录里提到的其他点

- `CICI_ROOT` 与 `roots[engine]` 必须同一目录：现在两者都指向 home，天然一致
- 缺 key 时 `fatal` 且不生成 `summary.json`（列表只认已完成的 run）——这是设计，README 里写清
- 卸载不清理 `%APPDATA%` 数据：Windows 应用的惯例，用户数据要留
## [0.4.0] - 2026-12-09

**打包成可交付的安装包**（引擎 + 前端）。测试 81 vitest + 20 cargo。

### 交付物

`Cici_0.4.0_x64-setup.exe`（11.42 MB，NSIS）装完：

```
C:\Users\<用户>\AppData\Local\Cici\
├── cici-desktop.exe   6.5 MB    主程序
├── cici-engine.exe   10.0 MB    Python 引擎（PyInstaller onefile）
└── uninstall.exe
```

**桌面快捷方式 + 开始菜单快捷方式自动创建**，当前用户安装，不需要管理员。

### 引擎打包

- `cici/engine_entry.py`：PyInstaller 入口
- `build_engine.ps1`：`--onefile --add-data skills` → 9.8 MB
- **用户机器不用装 Python**（解释器在 exe 里）
- `runner.py` 的 `ROOT` 改成读 `CICI_ROOT` 环境变量（打包后 `__file__` 在临时目录）
- `skills_dir()`：用户目录优先 → 打包内置（`_MEIPASS/skills`）→ 项目根

### Rust 侧

- `find_engine()`：找随包的 `cici-engine.exe`（exe 同级或 `resources/`），找到就用它，否则退回系统 `python`
- `session_start` 把 `cici_root` 作为 `CICI_ROOT` 传给引擎
- 引擎存在时命令是 `cici-engine.exe bridge`，否则 `python -m cici bridge`

### 去掉的东西

- **MCP 接线暂时移除**：`cici/mcp.py` 和 `mcp_tool.py` 保留（14 个测试仍在跑），但 CLI 不再初始化——先专注交付。MCP 面板改成"下一版接入"。

### 这一版攒的其他改动

| 改动 | 说明 |
|---|---|
| 应用图标 | 用户提供的插画，用 `icon_1024_padded_rounded.png` 生成全套（留边 + 圆角） |
| 默认引擎 | 改成 **ncc**（Normal Cici）；`normalizeSettings` 里未知值也落到 ncc |
| 技能面板 | 真实数据：列出 / 展开正文 / 启停（改后缀）/ 新建 / 删除 |
| 分组工作区 | 新建分组自动在 `D:/ccWorkspace/<名>/` 建目录，组内对话用它 |
| 拖拽换组 | 会话拖到分组头即改归属；自动组不可拖入 |
| 分组操作 | 自定义组可改名/归档/删除；自动组可"转为分组" |
| 交付文件 | 会话结束时对比工作区快照，新增/改过的文件显示成可点按钮 |
| 附件 | 输入框旁 📎，选文件写进工作区（Rust `save_attachment`） |
| 尾部跟随 | 在底部时新内容自动跟到底；上滑后停止跟随 |
| 减少闪烁 | 选中态增量更新、右侧渲染 rAF 节流、重建期间禁过渡 |

### 图标踩的坑

改了 `icons/*.ico` 后 exe 图标不变——`tauri-build` 把 ico 嵌进 exe 是在 build script 里做的，Rust 代码没变就不会重跑。要 `touch src-tauri/build.rs` 强制重建。
## [0.3.0] - 2026-12-09

设置模块化、API key 前移、会话分组配色。测试 67 → **89**（73 vitest + 16 cargo）。

### 设置：拆成模块

```
src/settings/
├── store.ts            默认值 / 坏数据收敛 / 读写 localStorage / pickKey
├── index.ts            只做三件事：拼骨架、串分区、调 onSave
└── sections/
    ├── types.ts        Section 接口（title / el / commit）
    ├── engine.ts       引擎（整块可点的卡片式单选 + 描述）
    ├── paths.ts        根目录 / 工作目录 / Python（收进「高级」）
    ├── model.ts        模型（datalist，可填别的名字）
    ├── api.ts          API 密钥（按 provider，密码框 + 显示切换）
    ├── ui.ts           默认视图 / 启动时收起会话栏
    └── about.ts        版本信息
```

加一个设置项 = 写一个 section + 在 `buildSections` 注册一行。

**草稿机制**：`renderSettings` 深拷贝一份 draft，点保存才 commit；取消就丢掉。

**校验集中在 store**：`normalizeSettings(raw: unknown)` 不管输入是什么都收敛成合法 `Settings`（含旧默认值迁移）。

### API key 前移到前端

以前要改引擎目录的 `.env`，现在设置里直接填：

```
设置 → API 密钥 → DeepSeek / 通义千问
```

链路：

```
localStorage → pickKey(按模型名选 provider) → session_start { apiKey }
  → Rust: cmd.env("CICI_API_KEY", key)      ← 不落盘、不进命令行
  → Python: key_for() 里这个值优先级最高
```

优先级：**前端填的 > .env 里的具体 key**。留空就退回 `.env`（兼容旧用法）。

`key_for` 拆成两段：

```python
def key_for(provider, env):
    override = (env.get("CICI_API_KEY") or "").strip()
    return override or _provider_key(provider, env)
```

### Python 不再暴露给用户

设置里的「Python」是应用内部细节（spawn `python -m cici bridge`），普通用户不该看到：

- Rust 自动探测：Windows 试 `python` / `python3` / `py`，其它平台试 `python3` / `python`
- 设置里收进「▸ 高级」折叠区，默认留空 = 自动

### 工作目录默认 `D:/ccWorkspace`

- 默认值改掉
- Rust 侧不存在时 `create_dir_all`（首次启动不用手动建）
- 旧默认值 `D:/piwork/workspace` 自动迁移

### 会话分组：颜色 + 缩进

```
▍▾ ccWorkspace              2     ← 组色竖条 + 组名用组色
   ┃ chat-20261209-150000  ⋯      ← 缩进 + 淡组色左线
   ┃ ●
▍▾ 未分组                    3
   ┃ misc9                 ⋯
```

- 组色按 workdir 哈希取色相，**同一工作区永远同色**
- 未分组用中性灰，排最后
- 组标题可折叠（就地切换，不重排）
- 选中项左线变实色 + 背景 12% 组色

`summary.json` 新增 `workdir` 字段（两个引擎的 runner 都写），Rust 的 `normalize` 读它。

### 会话栏抽屉

点 `«` 收成 34px 窄条，只留 `»` 把手；状态存 localStorage。

### 其他

- 顶栏精简：引擎 / 气泡·轨迹 / 刷新 / ⚙
- `#/settings` 直达路由（截图和分享用）
- 设置面板视觉重做：卡片分区、自绘单选/复选、focus 光晕、`dialog` 焦点环去掉
- 输入框 5 行 / 120~320px
- `pickKey` 从 `main.ts` 抽到 `store.ts`（可测）

### 测试

`tests/settings.test.ts`（22 个）：
- `normalizeSettings` 七种坏输入
- `load` / `save` / 坏 JSON
- `pickKey` 六种模型名
- 面板：六分区齐全、保存带 API key、取消不触发、密码框切换
## [0.2.1] - 2026-12-09

补静态测试：45 → **67**（51 vitest + 16 cargo）。

### 新增

**（6 个）**——空数据与坏数据：
- 空 transcript：气泡视图给提示、不崩
- 坏行（写入中的半行）被跳过，其它行照常
- 空 transcript 的轨迹视图不崩
-  的事件行不崩
- 超长单行（50k）投影后截断到 120 字
- 工具结果超长时详情保留全文（5000 字）

**Rust （6 个）**——读 runs 的边界：
- 没有 runs 目录 → Err
- 缺  的目录 → 跳过
- 坏 JSON → 跳过（不让整页失败）
-  字段归一化（challenge / 档位 / suspicious / answer）
-  字段归一化（长 task 截断 60 字 + 检查命令进副标题 + 只有 reason=success 也算 ok）
- 按 mtime 倒序（最新的在前）

### 修

 第一次跑失败——测试里的 task 只有 33 字，没触发 60 字截断。加长到 60+ 再断言 。
## [0.2.1] - 2026-12-09

补静态测试：45 → **67**（51 vitest + 16 cargo）。

### 新增

**`tests/edge.test.ts`（6 个）** —— 空数据与坏数据：

- 空 transcript：气泡视图给提示、不崩
- 坏行（写入中的半行）被跳过，其它行照常渲染
- 空 transcript 的轨迹视图不崩
- `data: null` 的事件行不崩
- 超长单行（50k 字符）投影后截断到 120 字
- 工具结果超长时详情保留全文（5000 字）

**Rust `workspace::list_tests`（6 个）** —— 读 runs 的边界：

- 没有 runs 目录 → Err
- 缺 `summary.json` 的目录 → 跳过
- 坏 JSON → 跳过（不让整页失败）
- `cc` 字段归一化（challenge / 档位 / suspicious / answer）
- `ncc` 字段归一化（长 task 截断 60 字 + 检查命令进副标题 + 只有 reason=success 也算 ok）
- 按 mtime 倒序（最新的在前）

### 修

`normalizes_ncc_fields` 第一次跑失败——测试里的 task 只有 33 字，没触发 60 字截断。
加长到 60 字以上再断言 `ends_with` 省略号。
## [0.2.0] - 2026-12-09

桌面端从「只读浏览」变成「可对话的工作台」。测试 11 → **55**（45 vitest + 10 cargo）。

### 布局（三栏）

```
┌──────────┬───────────────────────────────────┐
│ 会话  +  │  当前对话（气泡 / 轨迹）           │
│ misc9 ⋯  │                                   │
│ misc8 ⋯  ├───────────────────────────────────┤
│ misc11⋯  │ [说点什么…]        [发送] [✕]      │
└──────────┴───────────────────────────────────┘
```

- **左侧**：会话列表（`runs/*/summary.json`，历史 run 和刚聊的会话同一份数据）
- **右侧**：当前会话，两种视图可切（气泡 / 轨迹）
- **底部**：输入条，只属于右侧那一栏

### 交互式对话

- Rust 侧 spawn `python -m cici bridge`，双向 JSONL（`session_start` / `session_send` / `session_stop` / `session_status`）
- 事件（`tool_start` / `assistant` / `reasoning` / `awaiting_input` / `finished`）实时推到前端
- 前端重载后自动接续已有会话（`session_status`）
- 「已有会话在跑」时自动 stop 再重试一次

### 会话管理

每行右侧三个点（默认半透明，hover 变实）：

| 项 | 行为 |
|---|---|
| 在文件夹中显示 | `explorer /select,<dir>` |
| 复制运行 ID | 剪贴板 |
| 归档 | 移到 `runs/.archive/<id>`，列表隐藏、数据保留 |
| 删除 | 删整个 `runs/<id>`，二次确认 |

Rust 侧两道安全检查：`sanitize_run_id` 清洗 + canonicalize 后必须真在 `runs/` 下。

### 思考过程

- 内核把 `reasoning_content` 记成独立事件（只进记录，不进历史）
- 气泡视图渲染成默认折叠的 `▸ 思考` 块
- 轨迹视图有对应行（图标 `brain`）

### 静态验证（新增，45 + 10 个）

| 文件 | 覆盖 |
|---|---|
| `tests/engines.test.ts` | 引擎归一化、事件投影（11） |
| `tests/views.test.ts` | 左栏三点/`data-run`/选中态、气泡渲染分支、思考块默认折叠、`errMsg`（12） |
| `tests/composer.test.ts` | 输入条状态机：未启动 / 发送 / awaiting_input / finished / 事件转发（5） |
| `tests/menu.test.ts` | 菜单 4 项、点三点不选中会话、归档调用、删除需确认、菜单不叠加（9） |
| `tests/project.test.ts` | `project()` 全分支：user/assistant/tool/reasoning/escape/stagnation/budget/fatal/done/未知事件/缺字段（8） |
| `src-tauri/src/workspace.rs` | id 清洗、删除只限 runs 内、路径穿越拒绝、归档与重名冲突、run_dir 不越界（7） |

一键跑：`powershell -File scripts/check_all.ps1`（tsc + vitest + cargo test）

### 修的真 bug

- `errMsg(undefined)` 返回 `undefined` 不是字符串（`JSON.stringify(undefined)` 的坑）——这可能就是「启动失败：undefined」的原因
- `session_start` 报了「已有会话在跑」但看不到会话：子进程已死，Rust 侧句柄还在。现在 `try_wait()` 自动清理
- 发送后右侧不切到新会话：`onStarted` 只设了 `activeRun`，没设 `selected`

### 依赖

- `happy-dom`（DOM 测试环境，dev only）
## [0.1.1] - 2026-12-09

打通 Windows 构建链路，装上应用图标，界面用上图标库。

### 构建链路（这条最重要）

之前 Rust 侧一行都没编译过——WSL 里没有 Rust，Windows 上的 `rustc` 找不到链接器：

```
where link → C:\Users\cc\...\Git\usr\bin\link.exe    ← Git 的 GNU link 抢位
C:\Program Files*\Microsoft Visual Studio            ← 空的，没装 MSVC
```

装了 `Microsoft.VisualStudio.2022.BuildTools`（VCTools 工作负载）后：

| 命令 | 结果 |
|---|---|
| `cargo check` | ✓ 通过（1 个 dead_code 警告，已清） |
| `cargo test` | ✓ 3 个测试（transcript 的完整行 / 增量续读 / 缺文件） |
| `tauri build` | ✓ 24 分 48 秒出包 |

### 产物

| 文件 | 大小 |
|---|---|
| `target/release/cici-desktop.exe` | **6.12 MB** |
| `bundle/msi/Cici_0.1.0_x64_en-US.msi` | **2.29 MB** |

对比 Electron 的 ~120MB ——这就是选 Tauri 的理由。

### 新增

- **图标**：`scripts/make_icon.py` 用纯 Python 生成 1024×1024 PNG（圆角方块 + 白色 C 形环），
  再 `tauri icon` 生成全套（32/64/128/256/512/ico/icns）
- **`src/ui/icon.ts`**：把图标库的 SVG body 包成 DOM 元素（`icon(name, {size, strokeWidth})`）
- **界面用上图标**：状态勾叉、越界盾牌、事件类型（用户/模型/工具/脱困/停滞/预算/错误/结束）、返回箭头、刷新
- **hash 路由**：`#/run/<id>` 可直达轨迹页（headless 截图和分享链接都要）
- **dev 模式的 mock transcript**：从真实 misc9 run 取 26 行，没有 Tauri 运行时也能看轨迹页

### 修复

- `src-tauri/src/workspace.rs:63`：`let base: Path` → `PathBuf`（`Path` 是 unsized 类型）
- 删 `Engine::id()`（未使用）
- 删 `tauri icon` 生成的 `icons/android`、`icons/ios`（这个项目不做移动端）

### 前端验证（Windows 侧）

```
npx.cmd tsc --noEmit     ✓
npx.cmd vitest run       ✓ 11 passed
```

**注意**：`node_modules` 现在装的是 Windows 版二进制，WSL 里的 node 跑不了 vite/vitest
（`@rollup/rollup-linux-x64-gnu` 缺失）。所有 Node 命令都从 Windows 执行。

### 新增脚本

- `scripts/make_icon.py`：生成图标源图
- `scripts/smoke_run.ps1`：启动 exe 6 秒，检查有没有崩，然后关掉

## [0.1.0] - 2026-12-09

骨架：Tauri v2 窗口 + 双引擎抽象 + 列表页 + 轨迹页（只读）。

### 选型

Tauri 而不是 Electron：包 ~8MB vs ~120MB。Windows 侧已装 Rust，直接可用。

### 新增

- **双引擎抽象**（`src/engines/` + `src-tauri/src/engines.rs`）
  - `cc` = Cici（CTF 版）：标题用 `challenge`，副标题「档位 A/B/C」
  - `ncc` = Normal Cici（通用版）：标题用 `task`（截断 60 字），副标题「检查：<cmd>」
  - 界面上可切换，根目录可覆盖，选择存 localStorage
- **Rust 命令三个**：`list_runs` / `read_transcript` / `default_root`
- **增量读 transcript**（`src-tauri/src/transcript.rs`）
  - 按字节偏移读，只返回**完整的行**（写入中的半行留到下次）
  - 单次最多 512KB，避免巨长 transcript 卡住 IPC
- **运行列表页**：标题/副标题/状态/步数/耗时/成本/缓存命中，越界打标记
- **轨迹页骨架**：事件投影成单元格（摘要 + 详情分离、耗时未知显示 `—`）
- **设计 token**（`src/styles/tokens.css`）：`--cici-*` 语义变量，明暗用 `light-dark()`

### 照搬的设计（来自 DeepSeek Harness 的 `ui-trajectory`）

见 `docs/research-deepseek-harness.md`：

- 记录类型闭集 `CellKind`
- 摘要与详情分离：列表只渲染 `text`
- `timeSeconds: number | null`，**null 是「不知道」不是 0**
- 稳定身份 `id`：seq / callId 派生，前插记录时不漂移

### 测试

`vitest`：引擎归一化 6 个 + 事件投影 5 个。
Rust 侧 `transcript.rs` 有 3 个单元测试。

### 未做（下一版）

- 轨迹页的虚拟滚动与 tail-follow（现在是一次性全量渲染）
- 启动任务 / 交互式对话（spawn `python -m cici run` 或 `chat`）
