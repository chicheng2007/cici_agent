# cici_agentui/ — AgentUI：通用终端聊天前端

![cici](assets/cici-icon-transparent-128.png)

淡蓝 × 淡紫、Claude Code 风格的 TUI。**通用**：不绑定任何特定后端；
**模块化**：协议 / 接口 / 适配器 / 组件 / 应用分层；**不抢活**：核心零后端业务，
后端输出到事件的翻译全部在适配器层完成。

```
cici_agentui/
├── pyproject.toml / requirements.txt
├── agentui/
│   ├── protocol.py        # 唯一契约：规范化事件 + JSONL 编解码（纯函数）
│   ├── menus.py           # 通用选择菜单（/resume /model /settings 共用：窗口渲染/移动/输入协议）
│   ├── update.py          # 更新检查 / git pull / 远端版本读取（无 UI）
│   ├── envfile.py         # ctf/.env 文本读写（/login 用，保注释保顺序）
│   ├── models_fetch.py    # GET {base_url}/models 拉模型清单（/login 自动选模型用）
│   ├── runs_list.py       # 列出 ctf/runs 可续跑记录（/resume 菜单，纯函数）
│   ├── settings.py        # ~/.cici_tui_settings.json 读写（self_tools / team / computer_use / dev / tips / tools，原子写）
│   ├── clipboard.py       # 系统剪贴板读写（Windows/WSL/macOS/Linux 兜底）
│   ├── backend.py         # Backend 抽象接口（start/send/cancel/set_budget/shutdown）
│   ├── adapters/          # 后端翻译层（核心不知道它们的存在）
│   │   ├── subprocess_jsonl.py  # 通用子进程适配器：任何会说本协议的命令都能接
│   │   ├── cici_bridge.py       # cici bridge 适配器（--adapter cici）
│   │   └── demo.py              # 回显演示适配器（仅测试/UI 演示）
│   ├── widgets.py         # 可复用组件：ChatInput（多行输入：Enter 发送 / Shift+Enter 换行 / 行尾 \ 续行 / 粘贴多行，最高 8 行）+ HistoryInput（历史/遮蔽单行，login 用）
│   ├── theme.tcss         # 淡蓝 #7dd3fc × 淡紫 #c4b5fd 深色主题
│   ├── app.py             # AgentUI 壳：只做布局、渲染事件、调度命令（菜单/更新已拆到 menus.py / update.py）
│   └── __main__.py        # CLI 入口
└── tests/                 # protocol / adapters / pilot 冒烟
```

## 快速开始

```bash
cd cici_agentui
pip install -r requirements.txt
python -m agentui --demo                 # 演示适配器，开箱即跑
python -m agentui --backend "my-agent"   # 接入任意 JSONL 后端
agentui --print-protocol                 # 打印协议文档

# 接入 cici bridge（默认 cwd 自动指向仓库的 ctf/；--workdir 相对该目录）
python -m agentui --adapter cici \
  --backend "python -m cici bridge --workdir ./work --model deepseek-flash"

```

## 定位说明（#8 结论）

本目录保持**单一 TUI**，不物理拆成 `ctf/tui/` 多份副本（复制 3000 行换来的隔离不抵维护成本）：
当前正式接线是 `ctf` 的 `cici bridge`，所以这里包含 CTF 语义（`/ctf` `/team` `/multi` `/resume` `/mcp` `/settings`、`ctf/.env`、`ctf/runs`）；
`protocol.py` / `backend.py` / `adapters/` 仍是通用的，接别的后端写一个 `Backend` 适配器即可（`--adapter jsonl` 或 `--backend "命令"`）。

## 命令

上翻阅读时，新消息不会强制把视图拉回底部；按 `Ctrl+End` 回到最新消息。输入历史保留最近 200 条，连续重复项合并；向下翻回当前输入会恢复草稿和光标。首个回复分片直接显示，后续分片按 50 ms 窗口合并刷新，回合结束时立即显示剩余内容。跟随最新消息时，聊天区超过 600 个顶层组件会分批移除最早的显示项；上翻时暂停清理，不影响磁盘上的会话记录。

`/help` · `/clear` · `/restart` · `/reload` · `/quit`；
`/reload` 在当前进程里原地重启 TUI（`os.execv` 换一份新进程映象：窗口不关、同 pid / 控制台，
原命令行参数经环境变量 `AGENTUI_RELOAD_ARGS`（JSON）传入，Windows 带引号的 `--backend` 也不会被拆坏；
新代码与新设置立即生效）。与 `/restart` 的区别：`/restart` 只重启后端子进程
（TUI 进程和已加载代码不变）；`/reload` 重启整个 TUI 进程，`/update` 拉完代码后用它生效，不用 `/quit` 再开。
`/step <N|off>` 临时设当前会话步数上限（`/step off` 或 `/step 0` 回不限；`/step` 看当前），
经 `{"type":"budget","steps":N}` 发给后端（cici bridge 下一步生效；`/restart` 后回到 CLI 参数）。
`/multi <N|off>` 设多 solver 并行（`off`/`0` = 关，默认关；N>=2 经 `{"type":"multi","n":N}` 发给后端；
cici bridge 在 multi 模式下每条用户消息独立 fan-out、无跨轮记忆，`/multi off` 回单 agent 交互保留连续对话）。
`/team [on|off|status|cancel]` 团队模式（`{"type":"team",...}` 给后端；**默认关**，在 `/settings` 打开 Agent Team
即进入团队模式（= `/team on`）；未开启时只提示不发请求）：
无参切换或 `/team on` 进入团队模式（主 agent 自己用 `team_spawn` 把子任务分派给队友，不必你指定角色；
bridge 把团队规则追加进 system prompt）、`/team off` 退出模式（不动设置）；
`/team status` 看队友状态；`/team cancel` 软停所有在跑队友（模式保持）；其他参数（含旧的 `/team recon …` 写法）
只显示用法提示，不向后端发请求。队友在群聊里以 `◆ recon#0` 发言（assistant/tool 带 speaker），
共享黑板 `.cici-team/board.md`，默认最多 8 个（`CICI_TEAM_MAX` 可覆盖）、12 步。
`/model [名字]` 运行中切换本会话模型（经 `{"type":"model","name":...}` 发给后端）：带名字直接切；
无参弹出模型选择菜单（列出各平台模型，配了 key 标 `✓`、没配标 `—`、当前模型标 `●`，`↑↓`/数字/Enter 选择，`q`/Esc 取消）。
`/mcp` 查看 MCP 状态（发 `{"type":"mcp"}` 给后端，cici bridge 回一条 status：配置路径 / server 与工具 /
当前工具集是否已挂出 / 错误与配置提示；`/resume` 换会话后自动跟随；后端不支持时只显示查询提示）。
`/resume [tag]` 续跑已有 run（`tag` 是 `ctf/runs/` 下的目录名，经 `{"type":"resume","tag":"<tag>"}`
发给后端；cici bridge 会切到那条历史并立刻续跑一次模型，旧会话不显示“会话已结束”；tag 不存在只报 fatal 不退出）。
不带 tag 时会弹出可续跑记录菜单（按 mtime 倒序的滚动窗口：`↑↓` 选、数字或 Enter 确认、`q`/Esc 取消，
也可直接输入 tag）；有 tag 时仍直接续跑。
`/settings` 打开设置菜单（`↑↓` 选、数字或 Enter 切换、`q`/Esc 退出）：第一项 `self_tools`
「Agent 自己改工具」（默认关；打开后 cici bridge 给单 agent 会话挂 `update_tools` 和 `save_skill`，
agent 可自改工具集，并在工具含 `skills` 时把新技能写到 `~/.cici/skills/` 立即生效、以后会话沿用）；
第二项 `team`「Agent Team（/team）」（默认关；**打开即进入团队模式（= /team on）**，bridge 立即挂 `team_spawn` 并写入团队系统规则，主 agent 自己分派队友；关掉即退出模式并清空规则）；
第三项 `computer_use`「Computer Use（窗口操控）」（默认关；打开后 cici bridge 给 agent 挂 `window` 工具：
列窗口 / 读控件树 / 触发控件 / 输入 / 按键 / 剪贴板；仅 Windows，会真实移动鼠标键盘）；
第四项 `tips`「提示轮播」（默认开；输入框上方轮播功能提示（/ctf、/team、/multi…）；关掉后不显示且暂停定时器）；
第五项 `dev`「开发者模式」（默认关；**放开全部限制**：打开后 cici bridge 给主 agent 挂 `provider` 工具（端点 URL 仍只收 https / localhost http，`provider set` 拒明文 http），agent 可自己填 Base URL + API key、拉模型列表并切换当前会话模型；同时工具层放行 .env / 密钥等敏感文件、工作区外路径，子进程继承完整环境变量（含 API key）；**key 会进对话记录**，只在可信环境打开；仅 TUI 单 agent 会话生效；打开时给出红色警告并常驻顶栏 `⚠ 开发者模式`；启动即开着则开场提示一次）。
设置与 agent 改过的工具集持久化在 `~/.cici_tui_settings.json`（用户主目录，不在仓库里，`/update`
拉代码不会清）；下次 `/restart`、重开 TUI 自动沿用（multi 不接 self_tools/update_tools）。
`/update` 在后台执行 `git pull --ff-only` 更新仓库，结果显示为一行系统消息；
更新完输入 `/reload` 原地重启生效（不用 `/quit` 再开）。
输入 `/` 时输入框上方弹出命令候选（继续打字实时过滤，`↑/↓` 选择，`Tab` 采纳，`Enter` 直接执行当前高亮项，`Esc` 关闭；
没有候选时 `↑/↓` 仍然翻输入历史）。候选超过 6 条时只显示滚动窗口（带 `↑/↓ 还有 N 条` 提示），
高亮项始终留在窗口内。输入框上方有 `#tip` 功能提示行，每 6 秒轮播一条（`FEATURE_TIPS`：/ctf、/team、/multi …）。
agent 干活期间（忙线）也可以直接发消息 = **插话**：消息立刻经后端发给内核 inbox，在下一步开头
`_drain_inbox` 收（TUI 显示 `↪ 消息（已发，下一步生效）`，收到 `user_input` 事件会显示「已插入对话」）；
不开启新回合，不动计时与思考状态。`esc` 仍是中断（软停当前回合），与插话互不干扰；
`/` 开头命令（`/step` `/multi` 等）忙线时照常可用。
`/login` 打开平台菜单（DeepSeek / 阿里云百炼 / 智谱 GLM / Moonshot Kimi / MiniMax / 自定义）：
填完自定义端点的 Base URL + API key 后自动后台 GET `{url}/models` 弹模型菜单选默认（`CICI_MODEL`），
拉不到/为空才退回手输模型名；预设平台保存 key 后也先试拉模型清单（成功弹同一菜单，失败维持已保存完成）。
`↑↓` 移动，数字选平台后粘贴 API key（贴 key 时切到单行遮蔽输入框 `#secret`，输入不回显）→ 写入 `ctf/.env`（持久，下次还在）；
`Ctrl+S`（或输入 `*编号`）把高亮平台设为默认（写 `CICI_MODEL`）；`Esc` / `q` 取消。
菜单里 `✓` 表示该平台已配**真 key**（占位符如 `sk-xxxxxxxx` / `your-…` / `<…>` 视为未填，显示 `—`），`●` 表示当前默认；改完 `/restart` 或新开 TUI 生效。

输入框支持多行：`Enter` 发送 · `Shift+Enter` 换行 · 行尾 `\` + `Enter` 续行 · 粘贴多行原样保留
（`/` 开头且无换行才走命令；多行最高 8 行自适应高度，再多内部滚动）。
顶栏右上角实时显示当前回合计时（`✳ 思考 12s → ✳ 输出 35s`，结束或等用户输入时清空）；
顶栏 `#mode` 当前模式：`通用` / `⚑ CTF`，有协作时追加 ` · 团队` 或 ` · 蜂群×N`，`dev` 开时追加红色 `⚠ 开发者模式`（`/settings` 开 team、`/team on`、`/multi N`、`/ctf on` 即时更新；合并原 team/ctf 两个徽标）。
快捷键：`enter` 发送 · `↑↓` 历史/候选（多行时光标先走，到首/末行才翻历史）· `Tab` 补全 ·
`esc` 中断（空闲连按两次退出）· `Ctrl+Q` 退出 · `Ctrl+C` 复制选中文字（`Ctrl+A` 全选或鼠标拖选后用）。
鼠标：划选文本松开即自动复制（OSC 52 + 系统剪贴板兜底，`#tip` 显示 `✓ 已复制 N 字`）；
右键粘贴剪贴板内容到当前输入框（`Ctrl+C` 复制照旧）。

启动时会后台检查更新（不阻塞界面，设 `AGENTUI_NO_UPDATE_CHECK=1` 可关闭）——三态：
- **落后**：transcript 提示「⬆ 有新版本（落后 N 个提交）—— 输入 /update 更新」，并在顶栏显示 `⬆`；
  `/update` 成功后清除 `⬆`。
- **已最新**：静默。
- **失败**：显示一行 `⚠ 检查更新失败（原因）—— 输入 /update 可手动更新`。

检测优先非交互 `git fetch`（`GIT_TERMINAL_PROMPT=0`、清空 credential helper）+ `git rev-list --count HEAD..@{u}`；
没有 upstream 的分支改用 `git ls-remote origin HEAD` 与本地 `HEAD` 比较；不是 git 仓库（或没装 git）时
兜底抓取 [`ctf/cici/__init__.py`](https://raw.githubusercontent.com/chicheng2007/cici-harness/main/ctf/cici/__init__.py)
的 `__version__` 与本机对比，不同则提示「有新版本（远端 vX）」。

后端子进程自行退出时（适配器读到 stdout EOF），先 `proc.wait(timeout=1.0)` 取退出码，日志行显示
`[adapter] 子进程已退出 (code=N)`，随后发 `DONE(reason="process-exit", code=N)`；TUI 会显示
「会话已结束（reason=…）；输入 /restart 重新连接」，输入框保持可用（禁用就按不了 `/restart` 了）；
「子进程未在运行，无法发送」保留作兜底。

## 架构原则

1. **核心只认规范化事件**（`protocol.py`）：ready / assistant / tool / status /
   ask / done / error / log。渲染与调度到此为止。
2. **后端翻译在适配器**：`SubprocessJsonlBackend` 只管进程生命周期与逐行翻译，
   不含任何业务语义。接入协议特殊的后端 = 自己写一个 `Backend` 实现，
   **不要**往核心里加 if/else。
3. **UI 组件可复用**：`widgets.py` 与 `theme.tcss` 不含后端逻辑。

## 协议（v1）

输出方向（后端 → TUI，stdout，每行一个 JSON）：

| kind | 含义 | data |
|---|---|---|
| ready | 就绪 | label?/workspace?/model?/engine?/engine_version?/settings?/tools? |
| assistant | 助手文本分片（流式追加）；带 speaker 时是群聊队友发言 | text, speaker? |
| tools | 当前工具集（bridge 发出，TUI 落盘给下个会话） | tools |
| user_input | 插话已插入对话（内核 `_drain_inbox` 收进 inbox 后发出） | text |
| tool | 工具调用行 | name, brief, speaker? |
| status | 状态行 | text |
| ask | 询问用户输入 | text |
| done | 回合结束（结束行显示 `· reason · 耗时s · ¥cost`） | reason, cost?, code? |
| error | 错误 | text |
| log | 原始日志 | text |

输入方向（TUI → 后端，stdin）：`{"type":"user","text":...}`、
`{"type":"cancel"}`、`{"type":"budget","steps":N,"cost":...,"seconds":...}`（字段可省；0/null = 不限）、
`{"type":"multi","n":N}`（设多 solver 并行；0/1 = 关）、
`{"type":"model","name":"qwen4-max"}`（切换本会话模型）、
`{"type":"mcp"}`（查询 MCP 状态；bridge 回一条 status）、
`{"type":"team","action":"spawn","role":"recon","task":"…"}`（协议兼容保留；TUI 不再发送）、
`{"type":"team","action":"on"}` / `"off"`（进/退团队模式；on 时 bridge 给主 agent 下发队长职责）、
`{"type":"team","action":"status"}` / `"cancel"`（查状态 / 软停所有队友，模式保持）、
`{"type":"resume","tag":"<tag>"}`（续跑 `ctf/runs/<tag>`；tag 不带路径）、
`{"type":"setting","key":"self_tools","on":true}`（开关 TUI 设置）、
`{"type":"tools","list":["py","disasm"]}`（替换当前工具集）、`{"type":"shutdown"}`。

兼容：类型键可用 kind/type/event；负载放 data 或平级键；未知 kind 降级为 log。

默认标题为 `Cici AgentUI`（`--title` 可覆盖）。后端 `ready` 若带 `engine`/`engine_version`
（如 cici bridge 发 `"cici"` + 版本号），顶栏会显示引擎名和版本、ready 系统行追加
`· 引擎 cici <版本>`；旧后端不发这两个字段时默认不显示。

内置子进程翻译器（`--adapter`）：

- `jsonl`（默认）：直接按上表通用协议解析。
- `cici`：接 `python -m cici bridge`。负载字段按 cici 协议翻译：
  `assistant.content → text`、`tool_start.arguments → brief`、`fatal.error → text`；
  `awaiting_input` 只把界面切到等待输入（不重复展示上一段回复）；
  `finished` 汇总行与 `user_input` 回显丢弃；关闭时发 `{"type":"exit"}`。
  esc 取消发 `{"type":"cancel"}`（bridge v0.17.0 起认）：软停当前回合，当前步结束后
  内核发 done(reason="interrupted")、桥发 finished 并退出——**会话结束**，要继续聊用
  `/restart` 重连新会话。done 事件带 `cost` 时，结束行显示耗时与成本。
  `/step` 发 `{"type":"budget"}`（bridge v0.18.0 起认）调整当前会话步数上限。
  `/multi` 发 `{"type":"multi","n":N}`（bridge v0.36.0 起认）：每条用户消息独立 fan-out 多 solver。
  `/resume` 发 `{"type":"resume","tag":"<tag>"}`（bridge v0.38.0 起认）：切到已有 run 续跑，
  被切走的会话不 emit finished（改发 loaded status；续跑会立刻调一次模型）。
  `/mcp` 发 `{"type":"mcp"}`（bridge v0.46.0 起认）：bridge 回一条 status（配置 / server / 工具 / 挂载状态 / 错误）；
  `/team` 发 `{"type":"team","action":...}`（bridge v0.47.0 / v0.49.0 起认）：on / off / cancel / status（spawn 保留向后兼容，
  TUI 不再发）；cici 适配器保留 assistant/tool 的 `speaker` 字段（不丢），群聊队友发言显示为 `◆ recon#0`；`reasoning` /
  `step_start` / `tool_end`（无错）/ `finished` / `user_input` 丢弃；
  `/settings` 发 `{"type":"setting","key":"self_tools"|"team"|"computer_use","on":...}`（bridge v0.40.0 / v0.48.0 / v0.50.0 起认）；READY 时
  把本地保存的 settings/tools 同步给 bridge，收到 `tools` 事件落盘（bridge `--tools` 定初始工具集）。
  `--adapter cici` 未指定 `--cwd` 时默认指向仓库的 `ctf/`。

## 接一个新后端（示例）

协议特殊的后端，写一个 20 行左右的适配器放到你自己的项目里：

```python
from agentui.backend import Backend

class MyBackend(Backend):
    label = "my-agent"
    def start(self, on_event): ...   # 起进程/连服务，把输出翻译成 protocol 事件
    def send(self, text): ...
    def cancel(self): ...
    def shutdown(self): ...

AgentUI(backend=MyBackend()).run()
```

## 测试

```bash
python -m pytest tests/ -q
```

当前 184 条（protocol 20 + adapters 14 + pilot 冒烟 78 + update 8 + commands 13 + envfile 6 + menus 8 + multiline 6 + timer 3 + perf 7 + clipboard 4 + models_fetch 6 + 模型标签/无 key 守卫 4 + 目录/歧义/重载 2）。

> `/login` 自定义端点（v0.31.0）：只收 `https://`（`http://` 仅 localhost / 127.0.0.1）；填完 key 后首次向某 host 发送前会要求确认（`y` 才拉模型列表）。`envfile.write_var` 改原子 0600 + fsync，新增 `delete_var` / `write_vars` / `remove_var`。
> **v0.35.1**：`test_model_command_direct` 走 `_tmp_env`（不依赖本机 .env，CI 稳定）。
>
> **v0.35.0（#31 追评）**：`/model` 行窗口/价格按兜底值时加 `*`（提示行解释：可在端点声明 `context_window` / `price_in` / `price_out`）；目录窗口与压缩同口径（后端探测）；本地回环端点空 key 放行；`/login` 帮助文案修正。
>
> **v0.34.1**：没配 key 的平台模型**不再出现在 `/model` 列表**（原来显示 `— 无 key` 占位）——后端目录里 `has_key=false` 的条目直接过滤；没有后端目录时也按平台/端点 key 过滤。列表为空时提示先 `/login` 配凭据。
>
> **v0.34.0（#31 复核）**：`/login` 只做端点/凭据 CRUD —— 删掉 `Ctrl+S` / `*编号` / `action_set_default`，配完凭据**不再写 `CICI_MODEL` / `CICI_DEFAULT_ENDPOINT`**；自定义端点加 **label** 档（可空 = host）、`/models` 清单改**多选**（`[x]` + 「✔ 完成」）、`del <id>` 需**二次确认**且删默认不自动挑、删后调 `backend.reload_model()`；`/model` 行显示 `（站点）模型  [family · 128K · ¥in/out]  ✓/— 无 key`（数据来自后端 `ready.models` 目录），裸名歧义列候选不猜；`_apply_model` **不写 .env**，等后端 `model_changed` 定稿、失败回滚；顶栏 `#model` 槽/就绪行/切换提示统一 `（站点）模型`，**不再按模型名前缀反推平台**。
>
> v0.33.0 修：（1）**顶栏显示当前模型 + 厂家**（`◆ （DeepSeek 官方）deepseek-flash`，切模型立刻刷新）；（2）**`/model` 每个条目都带厂家/站点标注**（`（DeepSeek 官方）deepseek-flash`、`（阿里云百炼）glm-5.4`、`（relay-A）m9`），标签按「实际会走哪个平台」给（有官方 key 走官方，否则聚合）；（3）没 key 的模型标 `— 无 key`，**选了会被拒绝、不发给后端也不写 `CICI_MODEL`**；（4）**去掉 `Ctrl+S` 设默认**（`/login` 里误按就改默认），改用输入 `*编号`。
>
> 多端点（v0.32.0）：`/login` 自定义端点存进 `CICI_ENDPOINTS`（`label=host`、`models` 整张清单、`last_model`）+ `CICI_DEFAULT_ENDPOINT` + `CICI_MODEL=<id>/model`，可共存多条；`/login` 菜单列出端点、`del <端点id>` 删除；`/model` 菜单合并各端点模型（显示 `（站点）model`，选中发 `endpoint/model` 并写回 `CICI_MODEL` 当默认）。

License: MIT，见仓库根 [LICENSE](../LICENSE)。
