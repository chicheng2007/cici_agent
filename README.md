# Cici

![cici](cici_agentui/assets/cici-icon-transparent-128.png)

> 本目录即仓库根（2026-12-17 起 `.git` 也在此），下文所有路径以本目录为基准。

本地运行、**模型无关的 agent harness**（承托任意模型的壳：provider 抽象 + 工具运行时 + 驱动装配 + 会话壳，仓库不带权重）：主力是 **CTF 解题 agent**（`ctf/`），配套取证工具层（`forensics-kit/`）、通用终端 TUI（`cici_agentui/`）、独立 Docker 沙箱（`cici_sandbox/`）与极简单工具对话（`cici_lite/`）。

解题版的核心特点：**外部判据在环**（工具输出命中期望即停，不等模型自报完成）、**L1/L2/L3 三道常开 guard**（连续失败拦截 / 阶段复核 / 停滞检测 + 压缩状态注入）、**按题注入领域工具与规则**、**prompt-cache 安全压缩**（稳前缀、thinking 回传、分段 prompt）；预算线默认关闭属可选保险；可选 `/team` 多 Agent 协作与 `--multi N` 蜂群并行下注。

**三条卖点**（30 秒版）：

1. **外部判据在环** —— 工具输出命中 `expect` 立即判成功，不等模型自报完成；答完没有新证据不算结束；
2. **L1/L2/L3 常开 guard** —— 连续失败硬拦截（同参同错 3 次）/ 每 8 步阶段复核 / 停滞检测 + 压缩状态注入；`/team` `/ctf` 规则走尾部增量声明，不把已缓存前缀打碎；
3. **按题注入** —— `challenge.yaml` 决定工具集与提示词：`exec` 永远是基础，`files`/`py`/`elf_evidence`/`disasm`/`http`/`pty`/`skills`/`mcp`/`window`(Computer Use) 按题挂出；技能分内置 + `~/.cici/skills/` 热载。

**30 秒试跑**（Windows / Linux 各一组，准备脚本建 `.venv` + 依赖 + `ctf/.env`）：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
powershell -ExecutionPolicy Bypass -File scripts\start-tui.ps1
```

```bash
bash scripts/setup.sh
```

**实测对比**（同一题 `rev_vvvmmm`、同模型同温度、8 次）：Cici 4 次 **26~53 步 / ¥0.451 中位**，Pi 4 次 34~64 步 / ¥0.730 中位；单次最优 38 步 / ¥0.334 / 缓存 96.4%。表格与复现命令：[`docs/ctf/REPRO.md`](docs/ctf/REPRO.md)（issue [#1](https://github.com/chicheng2007/cici-harness/issues/1)）。

**English short summary**：Cici is a local Python agent suite for **CTF solving** (`ctf/`), forensics tooling (`forensics-kit/`), a Textual TUI (`cici_agentui/`), a Docker sandbox (`cici_sandbox/`) and a single-tool chat REPL (`cici_lite/`).
The CTF agent keeps an **external verdict loop** (stops as soon as tool output matches the expected flag), runs three always-on **L1/L2/L3 guards** (repeat-failure blocking, stage review, stagnation detection with compacted state), injects **per-challenge tools and prompt sections**, and keeps compaction **prompt-cache safe** (stable prefix, thinking replay, segmented prompt). Budget limits are off by default; `/team` (multi-agent board) and `--multi N` (parallel solvers) are opt-in.
Install: `bash scripts/install.sh` (or `scripts\install.ps1` on Windows), then `scripts/start-tui.ps1`. Benchmarks & reproduction: [`docs/ctf/REPRO.md`](docs/ctf/REPRO.md).

🤖 让 AI agent 装：把它交给 coding agent，说「按 README 的『让 AI Agent 来安装』一节装 Cici」（先装好 git 与 Python ≥ 3.10）。

本地运行的 Agent。按项目分目录，全 Python：

| 目录 | 是什么 | 版本 |
|---|---|---|
| **`core/`** | **Cici-core：Python 内核**（engine / providers / storage / tools / runtime，277 用例；`history/` 20 个历史版本、`patches/` 20 个补丁、`docs/` 设计说明与 19 份审核；开发者向 · 精简安装不含：`--with core` / `--with-core`，或 `git sparse-checkout add core`） | **v1.7.1** |
| `core/Cici-core-v2.0.0/` | **Cici-core v2.0.0（自主维护，对齐 Pi 风格）**（thinking 回传 / `bash`·`read`·`write`·`edit` / 输出 50KB·2000 行 / 分段 prompt；原版 v1.7.1 不动；开发者向 · 精简安装不含：`--with core`（`--with-core` 只装 v2），或 `git sparse-checkout add core/Cici-core-v2.0.0`） | **v2.0.0** |
| `ctf/` | **CTF 版 Cici**：完整解题 agent —— `cici/`（内核 + 工具 + 驱动/装配 + 供应商 + CLI）+ 14 道题（11 misc + web1 + 2 crypto）+ 技能（内置 `ctf/skills/` + 用户/agent 自写 `~/.cici/skills/`，同名优先）+ MCP 接线；`--multi N` 多 solver 并行（默认关）、`update_tools` / `save_skill`（`/settings` 的 `self_tools` 打开后才挂）、bridge `/model` 运行中换模型、单智能体 bridge/chat 通用工作区对话与自动摘要、TUI `/ctf` 切回 CTF 提示词与工具集（`Kernel.set_system`）、`/settings` 开发者模式 `provider` 工具（拉模型列表 / 写 `.env` 并立即换模型）+ 放开全部权限（`tools/policy.py`：文件可越界/读写 `.env`、子进程继承完整环境变量（密钥类仍剔除，`CICI_ENV_EXTRA` 放行），仅 TUI 单 agent bridge，默认关）、内核拆 `context.py` / `guards.py`、bridge 拆包 `cli/bridge/`、文档全量勘误、bridge/chat 接 MCP（`--mcp-config` YAML/JSON）、TUI `/mcp` 查询 MCP 状态、TUI `/team` 团队模式（`/settings` 开 Agent Team 即进入；团队规则经 `Kernel.set_system_suffix` 进 system prompt，主 agent 自主用 team_spawn 分派队友，上限 8 + `CICI_TEAM_MAX`）、Computer Use（`window` 工具：常驻 PowerShell UIA 后端 + 树预算/折叠 + 动作后 delta 校验，`/settings` 开关默认关、仅 Windows） | **v0.61.2** |
| `forensics-kit/` | **取证版 Cici 用的工程包**（美亚杯 / 数证杯电子取证赛道）：MCP 工具层（6 profile / 31 工具）+ 四角色提示词 + 答案格式校验器（精简安装不含：`--with forensics-kit`） | — |
| `cici_agentui/` | **通用终端聊天前端**（Textual，淡蓝×淡紫）：协议 v1 / Backend 接口 / 适配器（demo、通用 JSONL、cici bridge）/ app / menus / update / widgets；命令 `/settings` `/resume` `/multi` `/team` `/ctf` `/model` `/mcp` `/login` `/update` `/reload`；忙线中可插话（下一步生效）；设置存 `~/.cici_tui_settings.json`（self_tools / team / computer_use / dev / tips）；`/login` 填 URL+key 后自动拉模型清单弹菜单（失败才手输）；输入支持多行（Enter 发送 / Shift+Enter 换行 / 行尾 `\` 续行）；顶栏右上角实时显示思考/输出计时 + 顶栏 `#mode` 当前模式：通用/⚑ CTF（+ 团队/蜂群×N，dev 开时追加 ⚠ 开发者模式）；群聊 `◆ 队友` 发言；图标在 `assets/`（每条版本线一套双色：TUI 淡蓝×淡紫 · Lite 薄荷绿×青 · Sandbox 橙×黄 · core 银灰×靛蓝） | v0.30.0 |
| [`cici_sandbox/`](cici_sandbox/README.md) | **独立通用沙箱**：一次性 Linux 容器运行 Shell / Python，显式传入文件、按任务导出结果；提供 CLI 与 Python API（可选，不接管 Agent；精简安装不含：`--with cici_sandbox`） | v0.3.0 |
| [`cici_lite/`](cici_lite/README.md) | **极简单工具 Agent**：只有 bash，长交互式多轮对话、自动压缩、软中断、JSONL 续聊；标准库 REPL + 可选 Textual TUI；`--jsonl` 协议供外部驱动器当子进程（独立 Lite 版本线；精简安装不含：`--with cici_lite`） | v0.2.0 |
| `scripts/` | **一键准备 / 启动 / 单行安装器**：`setup.ps1` / `setup.sh` / `start-tui.ps1` / `start-lite.ps1` / `install.ps1` / `install.sh`；桌面快捷方式：`Cici TUI.lnk`（装了 `cici_lite` 还建 `Cici Lite.lnk`），各用本线双色 cici 图标（蓝×紫 / 绿×青）；`start-tui.ps1` 自动切进 Windows Terminal（失败降级，`-NoWt` 关）；右键「使用 PowerShell 运行」会自动停住窗口（`-NoPause` 关） | — |
| `tests/` | **ctf 的测试工具**：686 unittest + 373 pytest + fuzz + 出题/验收脚本 + bench 基线（精简安装不含；`--with tests` / `-With tests` 或 `git sparse-checkout add tests`） | — |
| `docs/` | **工程文档**：CTF 版 Cici 的 KERNEL / TOOLS / CLI / CHANGELOG / 观察 / 报告 / 审核（精简安装不含：`--with docs`） | — |

```
.
├── core/            内核开发（源码 / 历史版本 / 补丁 / 文档）
├── ctf/             CTF 版 Cici（完整 agent，可直接跑）
├── forensics-kit/   取证版 Cici 的工具层 + 提示词层
├── cici_agentui/    通用终端聊天前端（Textual）
├── cici_sandbox/    独立通用任务沙箱（Python 标准库 + Docker）
├── cici_lite/       极简单工具 bash + 长对话 REPL / 可选 Textual TUI
├── scripts/         一键准备 / 启动 / 单行安装器（setup / start-tui / start-lite / install）
├── tests/           ctf 的测试工具
├── docs/            工程文档
└── CHANGELOG.md     五条版本线的全版本索引
```

## 一键准备（可选）

Windows（PowerShell）：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1            # .venv + 依赖 + ctf\.env（默认不跑测试）
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -Test      # 有 tests/ 时再跑全部测试（sparse 安装会提示跳过）
powershell -ExecutionPolicy Bypass -File scripts\start-tui.ps1        # 起 TUI（默认优先 WT 重开，失败降级；-NoWt 可关；工作区默认 %USERPROFILE%\cici-workspace）
```

Linux / WSL：

```bash
bash scripts/setup.sh                 # 默认不跑测试；有 tests/ 时加 --test
```

`setup.ps1` / `setup.sh` 不会帮你装 git —— 缺 git 时 TUI 的 `/update` 不可用，自动检查更新退化为远端版本号对比（`install.*` 脚本则会直接报「需要 git」）。

更完整的、给 AI agent 照着做的版本见下节。

## TUI 速览

```
/help  /clear  /restart  /reload  /resume [tag]  /step <N|off>  /multi <N|off>
/team [on|off|status|cancel]  /model [名字]  /mcp  /settings  /update  /login [平台]  /quit
```

- 输入：`Enter` 发送 · `Shift+Enter` 换行 · 行尾 `\` + `Enter` 续行 · 粘贴多行原样发出（最高 8 行自适应高度；`/login` 贴 key 切单行遮蔽输入框 `#secret`）；输入 `/` 弹候选时 `Enter` 直接执行当前高亮项；输入框上方 `#tip` 每 6 秒轮播一条功能提示（/ctf、/team、/multi…）；
- 鼠标：划选文本松开即自动复制（OSC 52 + 系统剪贴板兜底，`#tip` 显示 `✓ 已复制 N 字`）；右键粘贴剪贴板到当前输入框（`Ctrl+C` 复制照旧）；
- 右上角计时：忙线中实时显示当前回合计时（`✳ 思考 12s → ✳ 输出 35s`），结束或等用户输入时清空；
- `/reload`：原地重启 TUI（`os.execv`，窗口不关、同 pid/控制台，原参数经环境变量 `AGENTUI_RELOAD_ARGS` 传入（Windows 可用）；新代码/设置立即生效）；`/restart` 只重启后端子进程；
- 插话：agent 干活期间（忙线）输入框仍可用，发的消息立即进后端 inbox、下一步生效（显示 `↪`）；`esc` 仍是中断，`/` 命令（`/step` `/multi`）随时可用；
- `/model [名字]`：运行中换模型（带参直切；无参弹模型菜单：有 key ✓ / 无 key — / 当前 ●，↑↓/数字/Enter）；
- `/mcp`：查看 MCP 服务器与工具（配置路径 / server / 工具 / 当前工具集是否已挂出 / 错误与配置提示；走 bridge 查询）；
- `/team [on|off|status|cancel]`：团队模式（默认关；`/settings` 开 `team` 即进入团队模式，`/team` 无参切换或 `on/off`、`status`、`cancel`；主 agent 自己用 `team_spawn` 分派队友，团队规则经 kernel system suffix 进 system prompt，不必你指定角色，结论作为工具结果回到主上下文；其他参数只显示用法提示）；队友独立 kernel、共享 workspace 与黑板 `.cici-team/board.md`，上限默认 8（`CICI_TEAM_MAX` 可覆盖）、默认 12 步，产物 `runs/<tag>-team.json`，群聊发言显示 `◆ recon#0`；
- `/resume [tag]`：无参弹会话选择菜单（`ctf/runs/` 下所有 run，`↑↓`/数字/Enter，`q` 取消）；
- `/multi <N|off>`：多 solver 并行下注（默认关；每 solver 一个方向卡 + 独立工作区/别名，先出 flag 即软停其余）；
- `/settings`：开关项（`self_tools`：打开后 agent 可调 `update_tools` / `save_skill` 自己改工具与技能；`team`（Agent Team）：**打开即进入团队模式（= /team on）**，主 agent 自己分派队友，顶栏 `#mode` 显示 `· 团队`；`computer_use`（Computer Use）：打开后 agent 可用 `window` 工具操控 Windows 窗口——列窗口 / 读控件树 / 触发控件 / 点击 / 输入 / 按键 / 剪贴板 / 截图，仅 Windows，会真实移动鼠标键盘；`tips`（提示轮播）：输入框上方轮播功能提示，默认开，关掉后不显示；`dev`（开发者模式）：**放开全部权限**——打开后 agent 可用 `provider` 工具配 URL/key 拉模型并切换、可读写 `.env`/密钥等敏感文件与工作区外路径、子进程继承完整环境变量（含 API key），key 会进对话记录，默认关，仅 TUI 单 agent 会话生效；打开时给红色警告并常驻顶栏 `⚠ 开发者模式`（启动即开着则开场提示一次）；前三项默认关；设置存 `~/.cici_tui_settings.json`，不随 git 更新丢失）；
- `/update`：手动自升级（`git pull --ff-only`；更新后输入 `/reload` 原地生效，不用 `/quit` 再开，需要 git）；
- 启动时后台检查新版本：落后 → `⬆` 提示 + 顶栏 `⬆` 标记；检查失败（无 git / 不是 git 仓库 / 网络超时）→ 一行 `⚠` 提示；非 git 用远端版本号兜底；`AGENTUI_NO_UPDATE_CHECK=1` 关闭。

## 让 AI Agent 来安装（给 coding agent 的执行步骤）

一句话版本——直接把这句贴给你的 coding agent：执行 curl -fsSL https://raw.githubusercontent.com/chicheng2007/cici-harness/main/scripts/install.sh | bash（Windows 用 powershell -c "irm https://raw.githubusercontent.com/chicheng2007/cici-harness/main/scripts/install.ps1 | iex"）把 Cici 装好，然后我把 DeepSeek key 给你填进 ctf/.env 的 DEEPSEEK_API_KEY，跑 --dry 冒烟并把结果报给我；不要打印或提交 key。

若 `irm … | iex` 仍报错（老系统 / 执行策略），先存盘再跑（`-File` 读文件更稳，也才能带 `-Test` / `-WithCore`）：

```powershell
irm https://raw.githubusercontent.com/chicheng2007/cici-harness/main/scripts/install.ps1 -OutFile install.ps1
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

> 给 AI coding agent 用：照做，每步看退出码，不要跳过验证。
> **硬规则：不要打印 key、不要 `git add ctf/.env`、不要把它写进别的文件。**

**前提**：Python ≥ 3.10、能联网、**git（推荐）**。以下命令都在**仓库根**执行。

- 有 git：`install.sh` / `install.ps1` 走 clone 安装 → TUI 启动自动检查新版本、`/update` 一键拉取更新（`git pull --ff-only`；更新后重启 TUI 生效）；
- 没 git：能跑（手动下 zip 也行），但 `/update` 不可用；启动检查退回「对比远端版本号」提示（`⬆ 有新版本（远端 vX）`），更新只能重新下载；
- 装 git：Windows <https://git-scm.com/downloads>；Ubuntu/Debian `sudo apt install git`；macOS `xcode-select --install`（或 `brew install git`）。
- 安装范围：**默认精简**只拉 `ctf` + `cici_agentui`（TUI）+ `scripts`（启动脚本）三件套（约 6MB，整仓库约 17MB）；其余都是可选组件，自己挑：
  - 可选组件：`cici_lite` / `cici_sandbox` / `core`（= `core/Cici-core-v2.0.0`）/ `docs` / `tests` / `forensics-kit`
  - `--with a,b`（Windows：`-With a,b`）：在精简三件套上追加，如 `bash -s -- --with cici_lite,docs,tests`
  - `--only a,b`（`-Only a,b`）：只装列出的组件（自动补 `ctf` / `cici_agentui` / `scripts`）
  - `--full`（`-Full`）或 `all`：全量（整仓库，关掉 sparse-checkout）
  - `--with-core`（`-WithCore`）：等同 `--with core`（只装 v2 内核 `core/Cici-core-v2.0.0`）
  - 交互：在终端里直接跑 `install.sh` / `install.ps1` 且不给组件参数时，会打印编号菜单（`[1]` cici_lite … `[6]` forensics-kit）：输入编号（空格 / 逗号分隔，如 `1 3 5`）在精简三件套上追加；`a` = 全量；直接回车 = 默认精简；输错会重问
  - 装完也能手动补：`git sparse-checkout add cici_lite docs tests`
- `core/` 与 `core/Cici-core-v2.0.0/` 属开发者向，默认不含；需要时 `--with core` / `--with-core`（`-With core`），或 `git sparse-checkout add core`（只装 v2 内核用 `git sparse-checkout add core/Cici-core-v2.0.0`）。

1. **跑准备脚本**（建 `.venv`、装依赖、生成 `ctf/.env`；默认不跑测试）
   - Linux / WSL：`bash scripts/setup.sh`
   - Windows PowerShell：`powershell -ExecutionPolicy Bypass -File scripts\setup.ps1`
   - 要跑测试加 `--test` / `-Test`：装了哪些就测哪些 —— 子项目自带测试（agentui / cici_lite / cici_sandbox，目录存在才跑）+ `tests/` 存在时跑 ctf unit/legacy（精简安装没有 `tests/`，提示跳过；要跑先 `--with tests -Test` / `git sparse-checkout add tests`）；任一套失败退出 1
   - 通过判据（退出码 0；没装的组件自然不跑；Docker 未开时 sandbox 的 Docker 集成用例 skip）：
     - Linux / WSL：unittest `686 OK`、legacy `373 passed`、agentui `177 passed`、cici_lite `30 passed`、cici_sandbox `42 passed / 6 skipped`
     - Windows：unittest 允许若干 skipped（PTY 类只在 POSIX 跑）、legacy `373 passed`、agentui `177 passed`、cici_lite `30 passed`（无 Textual 时 TUI 用例 skip）、cici_sandbox `48 passed / 2 skipped`（开 Docker Desktop 时）
   - 之后一律用 `.venv` 里的 python：`.venv/bin/python`（WSL）/ `.venv\Scripts\python.exe`（Windows）

2. **填 API key**（必须向用户要，不要自己编）
   - 问用户要 DeepSeek API key → 写入 `ctf/.env` 的 `DEEPSEEK_API_KEY=sk-...`（该文件已被 `.gitignore` 忽略）
   - 若 `.env` 里还留着 `CICI_API_KEY=...`：它优先级最高（全局覆盖），会顶掉 `DEEPSEEK_API_KEY`——要么删掉它，要么确认用户就要用它
   - 支持哪些模型 / 哪家要哪个变量：见 `ctf/README.md` 的「API key 设置」

3. **冒烟（不花钱）**

   ```bash
   cd ctf && ../.venv/bin/python -m cici run challenges/misc1 --hint A --dry
   ```
   期望：打印 2 行计划（`deepseek-flash` / `qwen4-max`），退出码 0。
   （Windows：`cd ctf; ..\.venv\Scripts\python.exe -m cici run challenges\misc1 --hint A --dry`）

4. **可选：真跑一道最小题验证 key（约 ¥0.005，有 key 才做）**

   ```bash
   cd ctf && ../.venv/bin/python -m cici run challenges/misc1 --hint A
   ```
   期望：`ctf/runs/<tag>/summary.json` 里 `reason == "success"`、`flag == "flag{c1ci_m1sc_0k}"`、`suspicious == false`。

5. **上报**：跑了什么、测试结果、`git status` 是否只剩你改的文件。**不要 commit `ctf/.env`。**

**失败对照**：`需要 Python >= 3.10` → 装 Python；`No module named textual` → 没跑 setup 或用了系统 python（改用 `.venv` 的）；`模型 … 走 … 但缺 key` → `ctf/.env` 没填/位置不对；`HTTP 401` → key 不对（或 `CICI_API_KEY` 顶掉了真的 key）；没装 git / 不是 git 仓库（zip 下载）→ 装 git 或重新 `git clone`，`/update` 只在 git 仓库里工作。

---

## core/ —— 内核（最重要）

```bash
cd core/Cici-core-v1.7.1
python3 -m unittest discover -s tests     # 277 用例
python3 -m cici.demo                      # 事件流演示
```

详细：[`core/README.md`](core/README.md)、[`core/Cici-core-v1.7.1/KERNEL.md`](core/Cici-core-v1.7.1/KERNEL.md)。

## ctf/ —— CTF 版 Cici

```bash
cd ctf
pip install -r requirements.txt
cp .env.example .env                      # 填 DEEPSEEK_API_KEY（或 QWEN_API_KEY），见 ctf/README.md「API key 设置」
python3 -m cici run challenges/misc5 --hint A
python3 -m cici chat --workdir /tmp/work  # 交互式
```

命令：`run / chat / bridge / batch / compare / report / resume / bench / probe`。
常用参数：`--multi N`（多 solver 并行，默认关）、`--steps 0`（不限步数）、`--reasoning-effort low|high|max`、`--temperature <值>`。
详细：[`ctf/README.md`](ctf/README.md)。

## cici_lite/ —— Lite：单工具长对话

只有 `bash`，支持多轮历史、自动上下文压缩、Ctrl+C / Esc 软停和 JSONL 续聊。默认 REPL 只用标准库；`--tui` 需另装可选依赖 `python3 -m pip install textual`。Lite 不是沙箱，bash 以宿主权限在指定工作区执行。精简安装若没有此目录，先运行 `git sparse-checkout add cici_lite`。

```bash
python3 -m cici_lite --workdir .
python3 -m cici_lite --continue runs/lite-20261228-101500.jsonl
python3 -m cici_lite --tui
```

详见 [`cici_lite/README.md`](cici_lite/README.md)。

## cici_sandbox/ —— 独立通用沙箱

在仓库根执行，需 Python ≥ 3.10 和使用 Linux 容器的 Docker。精简安装若没有此目录，可用 `git sparse-checkout add cici_sandbox` 补齐。

```bash
python -m cici_sandbox build
python -m cici_sandbox run --command "echo hello > result.txt" --export result.txt
```

升级至 v0.3.0 后需重新构建镜像。`input/` 是宿主暂存目录，默认保留；可用 `clean --input --older-than 7` 按天清理。每次启动一个断网容器，成功后只将指定文件写到 `cici_sandbox/output/<run_id>/`。沙箱独立运行，不会自动隔离现有 Agent 或 TUI。详见[快速开始与 Python API](cici_sandbox/README.md)和[隔离与资源限制](cici_sandbox/docs/SECURITY.md)。

## forensics-kit/ —— 取证版 Cici 的工程包

```bash
cd forensics-kit
python3 scripts/selftest.py               # 自检（不需要装取证工具）
python3 scripts/validate_submit.py data/submit.jsonl
```

工具层（`tools/forensics_mcp.py`，MCP server，6 profile / 31 工具）+ 提示词层（`prompts/` 四个角色）
+ 校验层（`scripts/validate_submit.py`）。接入方式见 [`forensics-kit/README.md`](forensics-kit/README.md)。

## cici_agentui/ —— 通用终端聊天前端

```bash
cd cici_agentui
pip install -r requirements.txt
python3 -m agentui --demo                       # 内置演示适配器
# 接 cici bridge（--cwd 指向 ctf/ 以便 import cici）
python3 -m agentui --adapter cici --cwd ../ctf \
  --backend "python -m cici bridge --workdir ./work --model deepseek-flash"
```

Textual TUI（淡蓝 × 淡紫）。核心只认 protocol 规范化事件，后端经适配器接入
（`demo` / 通用 `jsonl` / `cici bridge`）。详细：[`cici_agentui/README.md`](cici_agentui/README.md)。

## tests/ —— ctf 的测试工具

```bash
pip install pytest
cd ctf
python3 -m unittest discover -s ../tests/ctf/unit    # 686 用例
python3 -m pytest ../tests/ctf/legacy -q            # 373 用例
```

含 fuzz（`tests/ctf/fuzz/`）、出题/验收/版本脚本（`tests/ctf/scripts/`）、bench 基线（`tests/ctf/profile/`）。
详细：[`tests/README.md`](tests/README.md)。

## docs/ —— 工程文档

CTF 版 Cici 的 `KERNEL.md` / `TOOLS.md` / `CLI.md` / `VERSIONING.md` / `CHANGELOG.md` / `PLAN.md` / `REPORT.md`
以及 `observations/`、`reports/`、`reviews/`、`observation-guides/`。见 [`docs/README.md`](docs/README.md)。

---

## 构建产物不入库

`__pycache__/`、`dist/`、`build/`、`runs/`、安装包、`.env` 等在 `.gitignore` 里，
需要时本地重新生成（PyInstaller 等）。

---

## License

[MIT](LICENSE) © 2026 chicheng2007

- 第三方内容（`ctf/skills/` 三条技能 ← ljagiello/ctf-skills，MIT；`ctf/cici/tools/pwnkit_ev/` ← Cyy0722/ctf `pwnkit` 分支，经作者授权）见 [`docs/ctf/THIRD_PARTY_NOTICES.md`](docs/ctf/THIRD_PARTY_NOTICES.md)。
- 思路来源致谢：pi-coding-agent（MIT）、prtseek 的 CTF 多角色工作流（只借鉴思路，未拷代码）。

