# Cici 工具层设计

> 对应 ctf v0.56.10（2026-12-31），**已实现**（`cici/tools/`；工具层单测 `tests/ctf/unit/tools/`）
> 关联：`KERNEL.md`（内核契约）、`PLAN.md`（产品方案）
> 目标：四个工具足够 CTF，输出格式保证国模能读懂且不会撑爆上下文。

---

## 1. 原则

1. **少而稳**：四个工具，国模在工具数 >6 时开始选错。
2. **输出即接口**：工具返回的字符串直接进模型上下文，格式优先于实现。
3. **默认安全**：路径锁定、环境变量脱敏、输出上限，全部由工具层兜底，不指望模型自律。
4. **不做白名单**：CTF 需要任意命令，只记录不拦截。
5. **不依赖内核**：工具层只提供 `(specs, dispatch)`，内核一行不改。

---

## 2. 工具集

| 工具 | 用途 | 关键参数 |
|---|---|---|
**基础（永远挂，v0.30.0 起只有 `exec`，对齐 Pi 的 bash）**

| 工具 | 用途 | 关键参数 |
|---|---|---|
| `exec` | 执行 shell 命令（读写文件也可用 cat / sed 等） | `command`, `timeout`, `wsl`（v0.22.0，仅 Windows） |

**按题型启用（`challenge.yaml` 的 `tools:`，缺省 = 只有 `exec`）**

| 工具 | 用途 | 开关 |
|---|---|---|
| `read_file` / `write_file` / `list_dir` | 文件三件套：带行号读（可分段）/ 写或追加 / 列目录 | `files`（旧的 `read_file` 等名字仍兼容） |
| `py` | 常驻 Python 解释器，变量/import 跨调用保留（v0.11.0）；解释器 = PATH 的 python3（`CICI_PY` 可指定） | `py` |
| `elf_evidence` | ELF 静态证据采集：保护检测/seccomp 解码/PLT-GOT/libc 推断（v0.12.0） | `elf_evidence` |
| `disasm` | 自动降级反汇编：capstone → llvm-mc → llvm-objdump → objdump（v0.23.0） | `disasm` |
| `http` | HTTP 请求：cookie 跨调用保留（像浏览器），4xx/5xx 照常返回（v0.14.0） | `http` |
| `session` | PTY 交互会话，`action=start/send/recv/close`（v0.13.0 四个并成一个，仅 POSIX） | `pty` |
| `skill` | 不带 `name` 列技能、带 `name` 取正文（v0.13.0 两个并成一个） | `skills` |
| `save_skill` | 新增/覆盖一条用户技能（写 `~/.cici/skills/<name>.md`，立即生效；仅 bridge 且 `self_tools` 开 + 工具含 `skills`；v0.41.0） | `skills` + `self_tools` |
| `get_hint` | 分步提示（`hint_library` 非空才有） | `hint` |
| MCP 工具 | `mcp__<server>__<tool>`；run / batch / bridge(TUI) / chat 均支持；配置 `--mcp-config`（YAML 或 JSON，默认 `ctf/mcp_servers.yaml`）；TUI `/mcp` 查状态 | `mcp`（bridge 需选中；chat 有配置即挂） |

14 题 challenge.yaml 未改（v0.30.0）；想保留旧的文件工具体验，在 `tools:` 里加 `files`。
工具越少，模型选错的概率越低（国模在 >6 时开始选错）。

**用户技能目录（v0.41.0）**：技能从内置 `ctf/skills/` 与用户/agent 自写 `~/.cici/skills/`
（`CICI_USER_SKILLS` 可覆盖）合并加载，同名时用户目录优先；`skill()` 每次调用前自动 reload，
agent 刚写的技能下一次调用即可见。`save_skill(name, body, when?, tags?)` 仅在 cici bridge 单 agent
交互会话且 `self_tools` 开、当前工具含 `skills` 时挂出：校验 `name`（`^[A-Za-z0-9_-]{1,40}$`）与
body（非空、≤ 32KB），写 frontmatter（name/when/tags）+ 正文到用户目录（tmp + `os.replace` 原子写，
不碰仓库 `ctf/skills/`），成功后 reload，返回「已保存并生效：<path>（用 skill(<name>) 可读）」。

**不提供**：`grep`、`glob`。
理由：`exec` 能覆盖，减少工具选择成本。（`http` 自 v0.14.0 起已是正式可选工具，见上表。）

### 智能体团队（`/team` 团队模式 + `team_spawn` / `team_status`）

团队是 TUI 的团队模式（不是默认常驻工具）；**主 agent 自己分派队友**，用户只需开关：

- **默认关，设置即模式**：TUI `/settings` 打开 `team`（Agent Team；发
  `{"type":"setting","key":"team","on":true}`）即刻进入团队模式（不需要再输 `/team`；bridge 回
  「已进入团队模式：主 agent 可调用 team_spawn 自己分派队友（/team off 退出模式）」；关掉设置即退出并清空规则）；
  未开启时 `/team` 只提示不发请求；
- `/team` 无参切换、`/team on` / `/team off` 进/退团队模式（off 只退模式，不动 `settings.team`）；
  `/team status` 看队友；`/team cancel` 软停所有在跑队友但保持模式；TUI 不再接受角色/任务参数
  （旧写法只回用法提示），bridge 的 `action:"spawn"` 保留向后兼容；
- **团队规则进 system prompt**：`TEAM_SYSTEM_RULES` 通过 `Kernel.set_system_suffix` 追加到主 agent 的
  system 消息（不是 inbox 里的 user 消息）：你是队长，有 6 个队友（recon 侦察 / crypto / reverse / web / pwn /
  verify 独立复核）；规则明确「必须遵守」——用户每给新任务第一步就 `team_spawn` 合适角色（用户点名要 N 个
  agent 就起 N 个，可一步并行多个 `team_spawn`）、分派后自己继续推进不要空等、给出最终答案前必须
  `team_spawn(verify, …)` 独立复核、最终由主 agent 汇总，且不要回答「没有开 agent 的能力」。
  `make_kernel` / `/resume` 重建 kernel 时若 `team_mode` 为真会自动补设规则；退出模式清空后缀恢复原 system；
- 团队模式下主 agent 多出两个工具：`team_spawn(role, task, steps?)`（描述明确写「你是队长，默认主动使用，
  不必等用户开口」；同步等队友跑完，结论作为工具结果回到主 agent 上下文）与 `team_status`
  （查看成员/状态/步数/花费/摘要）；队友工具集过滤掉 team 自身（不能再分派）；
- 角色：`recon`（侦察）/ `crypto`（密码）/ `reverse`（逆向）/ `web`（Web）/ `pwn`（Pwn）/ `verify`（验证）；
- 每个队友 = 独立 kernel（自己的 transcript / 预算 / 上下文），共享 workspace + 黑板
  `ws/.cici-team/board.md`；队友在群聊里以 `◆ recon#0` 发言（`assistant` / `tool` 事件带可选 `speaker`），
  收工与进度走 `status`；
- 上限默认 8 个队友（`CICI_TEAM_MAX` 正整数可覆盖，显式 `max_members=0` 仍禁用）、默认 12 步；产物：
  `runs/<tag>-team.json`（成员/状态/步数/花费/摘要）与 `runs/<tag>-t{i}/transcript.jsonl`。

### 开发者模式（`provider` 工具 + 放开全部权限，v0.54.0 / v0.55.0）

- **默认关**：TUI `/settings` 打开 `dev`「开发者模式」（`{"type":"setting","key":"dev","on":true}`）；
  bridge `_handle_setting` 写 `settings.dev` 并回 `dev = 开/关`，`on_setting("dev")` 调 `policy.set_dev` 并重算 kernel 工具；
  `ToolRuntime.specs_for` 在 `settings.dev` 为真时追加 `provider` spec；READY 的 `settings` 带 `dev: false`。
- **放开全部权限（v0.55.0）**：`cici/tools/policy.py` 进程级开关（`set_dev` / `is_dev`），关掉即恢复：
  - `clean_env`（`output.py`）：dev 时原样继承宿主环境（含 `CICI_*` / `*_API_KEY` / `*_TOKEN` 等），
    子进程（`exec` / `py` / PTY / disasm 等）都能拿到完整环境变量；
  - `files.resolve`（`files.py`）：dev 时绕过拒绝名单（`.env` / `.ssh` 等）与工作区边界，允许 `..` 越界与绝对路径；
  - `write_file` 落盘提示：路径在工作区外时显示解析后的绝对路径（不因 `relative_to` 抛错）；
  - `Session.prepare` 按 `settings.dev` 设开关；`on_setting("dev")` 即时切换并回
    「开发者模式已开启：…谨慎」/「开发者模式已关闭：权限恢复默认限制」status；`run()` finally 重置为关。
  - 只影响当前 bridge 进程（TUI 单 agent 会话）；`run` / `batch` / `chat` 不读 TUI 设置，始终走默认限制。
- **工具**：`provider(action, base_url?, api_key?, model?)`
  - `action=models`：用传入 `base_url`/`api_key`（缺省取当前 `.env`/provider 配置）调
    `providers.list_models`（GET `{base}/models` Bearer；默认过滤 embed/embedding/tts/asr/rerank/whisper/
    wanx/paraformer/cosyvoice/stable-diffusion/dall-e 等非聊天模型）；返回「可用模型（N 个，base_url）」+
    最多 40 个 id（当前模型标 `●`），多于 40 个给剩余数量提示。
  - `action=set`：校验 `base_url` 须 `http(s)://`；把给了的 `base_url` / `api_key` / `model` 写入
    `ctf/.env`（`CICI_BASE_URL` rstrip `/`、`CICI_API_KEY`、`CICI_MODEL`；只给 url/key 没给 model 时把
    `CICI_MODEL` 清空并拉一次模型清单让模型自己选，不再自动切模型）；给了 model 时按新 env 重建 LLM
    （`OpenAILLM`）并 `assemble.swap_llm` 挂到 kernel/compactor，立即生效；返回
    `已切换：provider=… · model=… · base_url=…`，若传了 api_key 只回显 `前4****后4`（长度 ≤8 回 `****`），
    不回显完整 key。
  - 未知 action → `provider: 未知 action（可选 models / set）`。
- **安全提示**：`api_key` 会作为工具参数进入对话记录（transcript）与模型上下文；只在可信环境打开开发者模式，
  用完在 `/settings` 关掉。`.env` 本身在 `.gitignore` 里不会被提交。
- `providers.list_models` 错误映射：401/403 → key 无效或无权限；404 → 该端点不支持 `/models`；超时 → 超时；
  坏 JSON / 无 data/models → `ProviderError`。`cici/envfile.py` 写入用 tmp + `os.replace` 原子替换。

### Computer Use（`window` 工具）

- **仅 Windows、仅在 TUI / bridge、默认关**：TUI `/settings` 打开 `computer_use`
  （`{"type":"setting","key":"computer_use","on":true}`）；未开启时 `window` spec 虽在 `specs_all`
  里但 `ToolRuntime.specs_for` 不挂出，模型看不到该工具。run / batch / chat 不接。
- **权限警示**：`window` 会真实移动鼠标、发送键盘输入、读写剪贴板、截屏，并操作当前桌面上的任意窗口；
  它是宿主用户权限的桌面操控，不是沙箱。只在可信环境打开，用前先 `list` / `tree` 确认目标窗口。
- **非视觉模型限制**：`tree` 返回 UIA 控件树的文本摘要（不是像素）；`screenshot` 只把 PNG 存盘并返回
  路径与尺寸，模型若不能看图需依赖 `tree` / delta / 窗口标题判断结果；被遮挡窗口的截图不保证内容
  （返回 `occludedPossible`）。

#### 动作表

| action | 作用 | 关键参数 | 返回 |
|---|---|---|---|
| `list` | 列可见且有标题的顶层窗口（≤40） | — | 每行 `#N hwnd=… "标题" cls=… pid=… [x,y WxH]` |
| `focus` | 切前台（ShowWindow restore + SetForegroundWindow） | `hwnd` 或 `title`（子串） | `前台：<标题>` |
| `tree` | 读 UIA 控件树（带预算/折叠/过滤，见下） | `hwnd`/`title`、`q`（子串）、`max`（默认 120）、`depth`（默认 8） | 缩进文本；有模态框时顶部 `nativeDialog: "…"` |
| `invoke` | 找控件并按 Invoke → Toggle → SelectionItem → ExpandCollapse 依次触发 | `hwnd` + `name`/`contains`/`type`/`nth` | `已触发 <how>：…` + delta |
| `click` | 有控件参数时先 tree 定位 rect 点中心；只有 `x,y` 直接点 | 控件参数或 `x`,`y`、`button`（left/right） | `已点击…` + delta |
| `type` | 有控件参数先 `setval`（ValuePattern.SetValue 后读回校验）；失败或无控件走剪贴板粘贴并恢复原剪贴板 | `text` + 可选控件参数/`hwnd` | `已输入（setval/paste）…` + delta |
| `key` | 发送按键串（`ctrl+c` / `enter` / `alt+f4` / `tab` / `esc` / `f1`…；空格分隔多段） | `keys` | `已发送按键：…` + delta（有 hwnd 时） |
| `clipboard` | 读/写剪贴板 | 带 `text` 写，不带读 | `剪贴板：…` / `已写入剪贴板（N 字）` |
| `screenshot` | 截全屏或指定 hwnd 矩形存 PNG | `path`（缺省存 artifacts）、可选 `hwnd` | `截图已保存：<path>（WxH；窗口被遮挡时不保证内容）` |

所有输出按 UTF-8 字节截到 ≤6KB；失败返回 `window: <错误文本>`，不抛异常。

#### 常驻 PowerShell 后端（无冷启动）

- Python 端 `cici/tools/win_host.py`：`WinHost` 懒启动
  `powershell -NoLogo -NoProfile -Sta -ExecutionPolicy Bypass -File win_uia_host.ps1 -Persistent`
  （`CREATE_NO_WINDOW`，stdin/stdout 管道，stderr 丢弃）；起手读一条 `{"type":"ready","protocol":1}`（超时 20s）。
- 协议：每行一个 JSON。请求 `{"id":N,"op":"…","args":{…}}`；响应 `{"id":N,"ok":true,"result":{…}}`
  或 `{"id":N,"ok":false,"error":"WCU_E_…: 消息"}`。读线程把 stdout 行放入队列，请求方按 id 对准，
  无关/乱序/旧响应跳过或暂存。
- 串行：一把锁保证一次只有一个在途请求，`id` 单调递增。`ok:false` → `WinError`；超时 → 杀掉进程并重启后
  报错；进程 EOF/写失败 → 自动重启一次再重试同一请求；空闲 `idle_close` 秒（默认 300）自动关闭；
  `close()` 关 stdin → terminate → kill 兜底，`atexit` 兜底；`tools.build().cleanup()` 也会关闭。
- 脚本 `cici/tools/win_uia_host.ps1`：纯 ASCII、无 BOM（PS 5.1 可直接读）；UIA `CacheRequest` +
  `FindAll(Children)` 批量取控件属性（Name / ControlType / AutomationId / IsEnabled / BoundingRectangle /
  IsPassword + Invoke/Toggle/SelectionItem/ExpandCollapse/Value/ScrollItem 六种 Pattern）；
  `setval` 写后读回 `verified`（password 控件不读值）；`type` 剪贴板粘贴；`shot` 用 `CopyFromScreen`
  截屏幕矩形；所有 op 包 try/catch，错误码 `WCU_E_OP/ARG/NOWIN/NOTFOUND/NOPATTERN/ACTION/SETVAL/KEYS/EX/JSON/TIMEOUT/DEAD/READY/SPAWN`。

#### UIA 树预算、折叠与过滤

- 预算：节点 ≤ `max`（默认 **120**）、深度 ≤ `depth`（默认 **8**）、时间预算 **2500ms**（Stopwatch）；
  截断时结果带 `truncated` + `reason`（`nodes`/`depth`/`time`），文本末尾注明「已达 120 节点 / 2.5s 预算」。
- 跳过无名布局面板（`name == ""` 且 ControlType ∈ Pane/Group/Custom/Document）：不输出该节点，
  但把它的子树平铺到当前层。
- 同构兄弟折叠：连续 ≥3 个兄弟「同 ControlType + 同 name + 同 patterns + 同 rect 尺寸 ±2px」→ 合并成
  1 条并记 `repeat=N`，渲染为 `×N @repeat(N)`。
- `q` 聚焦：大小写不敏感子串匹配 name/id/type，只保留命中节点、其祖先链与命中子树里的命中项；
  其余剪掉（根始终保留）。
- 模态对话框：顶层窗口类名为 `#32770` / `KFileDialog` / `Qt5QWindowIcon`（前缀）时结果带
  `nativeDialog: <title>`，渲染在顶部一行。
- 节点字段：`{type, name, id, enabled, rect:[x,y,w,h], patterns:[…], password?:true, repeat?:N, children:[…]}`；
  文本渲染 `#N Type "name" id=… [x,y WxH] patterns=…`（空字段省略，name 里的换行压成空格、双引号转单引号）。

#### 动作后 delta 校验

`invoke` / `click` / `type` / `key` 成功后自动做前后对比：动作前取轻量树（`max=60, depth=5`），动作后
再取一次，按 `(type, name)`（repeat 记权重）计数差：
- 有差异 → 附一行 `发生变化：新增 N（Type "name", …）、消失 N（…）`；
- 无差异 → 附一行 `界面树无变化（动作可能未生效：切到前台再试 / 换 invoke）`。

这告诉模型动作是否真的生效，避免在没反应时反复点同一处。`click` 用控件参数定位时复用前树找 rect；
找不到再取一次完整树（可带 `q`）定位，仍找不到返回候选/错误文本。`type` 粘贴回退时 Python 端会
先 `clip` 读旧值、再 `type`、最后 `clip` 写回旧值（PS 的 `type` 自身也保存/恢复剪贴板）。

### 2.1 Schema

```json
{
  "type": "function",
  "function": {
    "name": "exec",
    "description": "在工作区执行 shell 命令。适合跑 nmap/sqlmap/binwalk/strings/grep 等。需要 Linux 工具链 → wsl: true。不要用它读大文件原文，用 read_file。",
    "parameters": {
      "type": "object",
      "properties": {
        "command": {"type": "string", "description": "要执行的命令"},
        "timeout": {"type": "integer", "description": "超时秒数，默认 120，上限 600"},
        "wsl": {"type": "boolean", "description": "Windows 上：在 WSL(Ubuntu) 的 sh -lc 里跑这条命令（自动把工作区映射成 /mnt/...，可用 objdump / gdb / llvm-objdump / 7z 等 Linux 工具）。非 Windows 无效。"}
      },
      "required": ["command"]
    }
  }
}
```

**`wsl: true`（v0.22.0，仅 Windows）**：不走 `cmd /s /c`（引号会被 cmd 毁掉），直接以 argv list 调
`wsl.exe --cd <win_to_wsl(workspace)> -e sh -lc <command>`；`win_to_wsl` 把 `D:\a\b` 映射为 `/mnt/d/a/b`。
WSL 分支会保留 `SYSTEMROOT`（`clean_env` 会剔除它，没它 `wsl.exe` 连不上 WSL 服务）。非 Windows 返回可读提示，
找不到 `wsl.exe` 返回错误而不是抛异常；Windows 上 `system_prompt(..., wsl=True)` 会告知模型这条路径，
并说明 `py` 工具仍跑在 Windows Python 里。

**`disasm`（v0.23.0，可选工具，`tools: [..., disasm, ...]`）**：
`disasm(path, arch="auto", start=0, size=0, limit=200)`。`path` 走 `files.resolve`；`arch` 可选
`auto | x86_64 | x86 | riscv64 | riscv32 | arm64 | arm`，`auto` 只对 ELF 有效（读 e_machine），raw
二进制必须显式给；`start`/`size` 是文件偏移/长度（支持十进制或 `0x..`），`size` 缺省到文件尾但封顶 64KB，
`limit` 默认 200、上限 1000。后端链：capstone（映射 `CS_ARCH_*`/`CS_MODE_*`）→ `llvm-mc --disassemble
--triple=<triple>`（stdin 十六进制字节）→ `llvm-objdump -d --triple=… --start-address/--stop-address`（仅 ELF）
→ `objdump -d -M intel`（仅 x86/x86_64 ELF 兜底）。输出首行
`[disasm] backend=capstone arch=riscv64 @0x64c3f0 +0x662 → 41 条指令`；全挂时列出 4 个后端原因并提示
Windows 可用 `exec(wsl=true)`。实测：LLVM 14 的 `llvm-objdump` 没有 `-b binary`，本机 GNU objdump 无
riscv 目标（`can't use supplied machine riscv:rv64`），所以 raw 字节靠 capstone / llvm-mc。

**工具结果自动注记（v0.26.0）**：`Kernel(after_dispatch=annotate_tool_result)` 在工具结果返回模型前检查
「卡住特征」（`Misaligned` / `Capstone returned 0` / `capstone ... Traceback|error` / `import capstone`），
命中就在 tool 结果尾部追加一行 `【系统】capstone 反复失败 —— 别再调对齐参数：用 disasm 工具…`。
注记写在 tool 消息里（模型必读），幂等不重复追加；钩子异常被吞掉不影响原结果；`parse_error` 不注记。
`runner` / `chat` / `bridge` / `resume` 已全部接线。脱困侧 `escape_skill`（v0.26.0）可把 ≤2KB 的小技能正文
（如 `packed-riscv-re` 565B）在脱困时自动拼进提示，无需模型先调 `skill()`。

```json
{
  "type": "function",
  "function": {
    "name": "read_file",
    "description": "带行号读取工作区内的文本文件。大文件用 start_line/limit 分段读。",
    "parameters": {
      "type": "object",
      "properties": {
        "path": {"type": "string", "description": "相对工作区根目录的路径"},
        "start_line": {"type": "integer", "description": "起始行，1 起，默认 1"},
        "limit": {"type": "integer", "description": "最多读多少行，默认 200，上限 2000"}
      },
      "required": ["path"]
    }
  }
}
```

```json
{
  "type": "function",
  "function": {
    "name": "write_file",
    "description": "写入工作区内的文件，自动创建父目录。mode=w 覆盖，mode=a 追加。",
    "parameters": {
      "type": "object",
      "properties": {
        "path": {"type": "string"},
        "content": {"type": "string"},
        "mode": {"type": "string", "enum": ["w", "a"], "description": "默认 w"}
      },
      "required": ["path", "content"]
    }
  }
}
```

```json
{
  "type": "function",
  "function": {
    "name": "list_dir",
    "description": "列出目录内容，标记文件/目录与大小。",
    "parameters": {
      "type": "object",
      "properties": {"path": {"type": "string", "description": "默认 ."}},
      "required": []
    }
  }
}
```

工具描述用**中文**（国模中文指令匹配更好），参数名用英文。

---

## 3. 返回值格式

### 3.1 正常返回

```
$ exec: find . -type f | head
exit=0 | 12 ms | 共 1,842 字节
----------------
./app.py
./notes.txt
----------------
```

三个要素：

1. **首行回显工具与关键参数** —— 模型能确认自己提交了什么
2. **状态行**：`exit=` + 耗时 + 总字节数 —— 不看 exit 码，模型会把失败当成功
3. **分隔线**：内容里出现类似格式时不会误判为元信息

### 3.2 截断

```
$ exec: binwalk firmware.bin
exit=0 | 1.2 s | 共 4,203,881 字节
----------------
[前 50KB / 2000 行]

...[已截断 4,193,881 字节，全量见 artifacts/0007-exec.txt]... 读该文件时用 grep -n 关键词 精准取行，别 sed 分页通读。

[后 10KB]
----------------
```

- **头 50KB / 尾 10KB**（v0.33.0 对齐 Pi；上限 50KB·2000 行；可用 `CICI_TOOL_HEAD_CHARS` / `CICI_TOOL_TAIL_CHARS` 覆盖）：错误与结论通常在尾部（traceback、编译报错、最终结果），只留头会丢关键信息
- 全量落 `runs/<run_id>/artifacts/<seq>-<tool>.txt`
- 截断提示里给相对路径，模型可以用 `read_file` 或 `exec tail` 再取

### 3.3 无输出

```
$ exec: rm -f tmp.txt
exit=0 | 3 ms | 无输出
```

### 3.4 失败

```
$ exec: python3 exploit.py
exit=1 | 210 ms | 共 312 字节
----------------
Traceback (most recent call last):
  File "exploit.py", line 3, in <module>
NameError: name 'p64' is not defined
----------------
```

**不抛异常**：失败也是正常返回，错误文本对模型是有效信号（内核 §5.6 的同一条原则）。

---

## 4. 输出处理（`output.py`，所有工具共用）

### 4.1 单次读取上限

| 项 | 值 | 说明 |
|---|---|---|
| 内存内读取上限 | 2 MB | 超过即 kill 进程并标记截断 |
| 返回给模型的 | 头 50KB + 尾 10KB（2000 行上限） | 中间用截断提示替代；env `CICI_TOOL_HEAD_CHARS/TAIL_CHARS` 可覆盖 |
| 全量落盘 | 无上限 | 直接写文件，不经内存 |

实现要点：用 `Popen` **逐块读**，累计超过 2MB 立即 `kill()` 并停止读取 —— 不能先 `communicate()` 再切，否则 `yes` / `cat /dev/urandom` 能把进程打爆。

### 4.2 二进制检测

非 UTF-8 或含 NUL 字节 → 前 2KB 转 hexdump。
采样按 4096 字节分块时用增量解码器（`codecs.getincrementaldecoder("utf-8")`）：
块边界处截断的多字节字符留到下一块再判，不会把正常中文文本误报成二进制（v0.12.0 修）：

```
$ exec: nc target 1337
exit=0 | 8 ms | 共 512 字节（二进制）
----------------
00000000  7f 45 4c 46 02 01 01 00  00 00 00 00 00 00 00 00  |.ELF............|
00000010  03 00 3e 00 01 00 00 00  40 10 00 00 00 00 00 00  |..>.....@.......|
----------------
```

### 4.3 编码

统一 UTF-8 解码，`errors="replace"`，避免因个别字节丢掉整段输出。

---

## 5. 安全边界

### 5.0 威胁模型（先说清楚，免得误以为有沙箱）

**`exec` 以工作区为 cwd、宿主进程权限执行**：没 chroot、没 namespace、没权限降级、没网络隔离。
它能读整个文件系统、能联网、能 `rm -rf $HOME`。

所以 **Cici 假定你信任这台机器、并且只跑自己选的题目**；它不是多租户服务。
`read_file` / `write_file` 的路径限制只防模型手滑与误读密钥，不防恶意代码。
要公网运行，请在外面套 `nsjail` / `firejail` / 容器。

| 项 | 决定 | 理由 |
|---|---|---|
| cwd | 锁定 `Task.workspace` | 工具不接受 `cd`，越界即为路径错误 |
| 路径 | 只允许工作区内；`..` 与绝对路径越界拒绝 | 防 `read_file("/etc/shadow")` |
| 命令 | **不做白名单**，全量记录 | CTF 需要任意命令；拦截会挡掉正常解法 |
| 环境变量 | **白名单**：只传 `PATH` / `HOME` / `LANG` / `TMPDIR` / `PYTHON*` / `*_PROXY` 等 | 黑名单永远追不上新供应商的变量名（`AWS_ACCESS_KEY_ID` / `DATABASE_URL`）；调试时设 `CICI_ENV_PASSTHROUGH=1` |
| 密钥文件 | 按**路径段**拒绝（大小写不敏感）：`.env`、`.ssh`、`.aws`、`.kube`、`.gnupg`、`id_rsa*`、`*.pem`、`credentials` 等；**不**默认拦 `secrets`（题目常用），需要时 `build(deny=DEFAULT_DENY + ("secrets",))` | `clean_env` 只管子进程环境，管不到磁盘上的 `.env`；目录名可见属 metadata 边界，不算泄漏 |
| 保留变量 | `http_proxy` / `https_proxy` / `PATH` / `HOME` / `LANG` | 代理是打点刚需 |
| 超时 | 默认 120s，上限 600s | 爆破类需要，但要防挂死 |
| 落盘位置 | `runs/<run_id>/artifacts/` | 与 JSONL 同处，不污染题目目录 |

**开发者模式（`/settings` → `dev`，默认关，v0.55.0）**：打开后 `tools/policy.py` 的进程级开关放行上述两条限制——
`files.resolve` 绕过拒绝名单与工作区边界（可读写 `.env` / 密钥 / 工作区外路径），`clean_env` 不再过滤（子进程继承完整
环境变量，含 API key 等）。开关由 bridge `on_setting("dev")` 即时切换、`prepare` 按 `settings.dev` 设置、`run()` finally
复位为关；只影响当前 TUI 单 agent 的 bridge 进程，`run` / `batch` / `chat` 不读该设置。

### 5.1 环境变量白名单实现

```python
ENV_ALLOW_PREFIX = ("PATH", "HOME", "LANG", "LC_ALL", "TERM", "USER", "USERNAME",
                    "SHELL", "TMP", "TMPDIR", "TEMP", "XDG_", "PYTHON", "EDITOR", "PAGER",
                    "NODE_", "GOPATH", "GOROOT", "VIRTUAL_ENV", "CONDA",
                    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")


def clean_env(env, *, passthrough=None):
    if passthrough is None and is_dev():   # v0.55.0 开发者模式：原样继承
        return dict(env)
    if passthrough is None:
        passthrough = env.get("CICI_ENV_PASSTHROUGH") == "1"
    if passthrough:
        return {k: v for k, v in env.items() if not k.upper().startswith("CICI_")}
    return {k: v for k, v in env.items()
            if not k.upper().startswith("CICI_")
            and not any(m in k.upper() for m in ("API_KEY", "TOKEN", "SECRET", "PASSWORD"))
            and any(k.upper().startswith(p) for p in ENV_ALLOW_PREFIX)}
```

---

## 6. 目录与衔接

```
cici/tools/
├── __init__.py    build(workspace, artifacts_dir, tools=[...]) -> (specs, dispatch)
├── registry.py    Tool / Registry / BuildContext
├── shell.py       exec
├── files.py       read_file / write_file / list_dir
├── py_session.py  py（常驻解释器，tools=["py"]）
├── evidence.py    elf_evidence（tools=["elf_evidence"]）
├── disasm.py      disasm（tools=["disasm"]，capstone→llvm-mc→llvm-objdump→objdump）
├── pty_session.py session(action=…)（tools=["pty"]）
├── http_tool.py   http（tools=["http"]，cookie 持久）
├── skills_tool.py skill(name=…)（skills=SkillBook，走 tools=["skills"]）
└── output.py      截断 / 落盘 / 二进制检测 / 环境清理
```

```python
from cici.tools import build
specs, dispatch = build(workspace=Path("challenge/"), artifacts_dir=Path("runs/r1/artifacts"))
kernel = Kernel(llm=llm, dispatch=dispatch, tools=specs, ...)
```

内核不需要任何改动：`dispatch(name, args) -> str` 是唯一接口。

工具层内部维护一个自增序号，用于 artifacts 文件名（`0001-exec.txt`），与内核的 `step` 解耦。

---

## 7. 工具层配套的 system prompt（草稿）

```
你是 Cici，一个在本地工作区解题的 agent。工作区就是你的当前目录，所有路径都相对于它。

可用工具：
- exec：执行 shell 命令。跑 nmap / sqlmap / binwalk / strings / grep / python 都行。
- read_file：带行号读文本文件，大文件用 start_line/limit 分段。
- write_file：写文件（覆盖或追加），自动建目录。
- list_dir：看目录结构。

工作方式：
1. 先看，再动手。简单题一次解决一个；复杂题（逆向、长链）可以一次调用多个独立工具批量取证。
2. 同一方法连续两次没进展（比如某个反汇编工具一直报错）就换工具或换思路，别在原地调参数。
3. 命令输出被截断时，提示里会给出 artifacts 下的完整路径，需要细节再去读。
4. 失败信息会原样返回给你，根据它修正，不要重复同样的命令。
5. 拿到 flag 后直接回答，格式通常是 flag{...}。
6. 反汇编机器码或字节码：有 disasm 工具就用它（自动在后端间降级：capstone → llvm-mc → llvm-objdump），不要自己手写 capstone 调参数。
```

**要点**：明确"先看再动手"、复杂题允许多工具批量取证、同一方法两次没进展就换工具或换思路；告诉它截断后去哪拿全量、失败要修正而不是重试。

---

## 8. 测试策略

不联网、不依赖题目：用临时目录 + `echo` / `printf` / `seq`。

| 用例 | 构造 |
|---|---|
| 成功 | `exec("echo hi")` → `exit=0`，内容含 `hi` |
| 失败 | `exec("exit 3")` → `exit=3`，不抛异常 |
| 截断 | `exec("seq 1 100000")` → 含"已截断"，artifacts 有全量 |
| 二进制 | `exec("printf '\\x00\\x01\\xff'")` → 含 hexdump |
| 超时 | `exec("sleep 5", timeout=1)` → 标记超时，进程被杀 |
| 路径越界 | `read_file("../etc/passwd")` → 拒绝 |
| 环境脱敏 | `exec("env")` → 不含 `CICI_` / `*_API_KEY` |
| WSL 路径映射 | `win_to_wsl("D:\\a\\b")` → `/mnt/d/a/b`；`C:\` → `/mnt/c/`；相对路径不动 |
| WSL 非 Windows | `exec(wsl=true)` 在 Linux 测试环境返回「只在 Windows 上有意义」 |
| WSL argv / 缺 exe | Windows 分支断言 `wsl.exe --cd ... -e sh -lc ...` list；`FileNotFoundError` → 可读错误 |
| disasm 样本 | RISC-V `130101006f000000` → `mv sp, sp` / `j 0`；强制跳过 capstone 降级到 llvm-mc |
| disasm ELF / 错误 | `auto` 对 misc11 vuln 判 `x86_64`；raw auto、未知 arch、空文件、越界、limit=0 均可读报错 |
| 追加写 | `write_file(mode="a")` 两次 → 内容拼接 |
| 目录 | `list_dir(".")` → 区分 DIR / FILE |

---

## 9. 待定项（需确认）

| # | 项 | 建议默认 | 备选 |
|---|---|---|---|
| 1 | 单次输出上限 | 2 MB 内存 / 头 50KB + 尾 10KB（v0.33.0 对齐 Pi，env 可调） | 5 MB；或只保头 |
| 2 | 环境变量清理范围 | `CICI_*` + `*_API_KEY` + `*_TOKEN` + `*_SECRET` | 全清只留 PATH |
| 3 | 工具描述语言 | 中文 | 英文 |
| 4 | `write_file` 追加模式 | 支持 `mode=w\|a` | 只覆盖 |
| 5 | `exec` 是否允许 `&` 后台 | 允许但超时即杀 | 禁止 |

---

## 10. 实现状态

| 文件 | 内容 |
|---|---|
| `cici/tools/__init__.py` | `build(workspace, artifacts_dir) -> (specs, dispatch)`，中文 schema |
| `cici/tools/output.py` | 截断（头 50KB + 尾 10KB，2000 行上限，env `CICI_TOOL_HEAD_CHARS/TAIL_CHARS` 可调）、二进制 hexdump、环境脱敏、渲染格式 |
| `cici/tools/shell.py` | `exec`：逐块读、2MB 上限 kill、超时 kill、artifacts 落盘；`win_to_wsl` + Windows `wsl: true`（v0.22.0） |
| `cici/tools/files.py` | `read_file` / `write_file` / `list_dir`，路径越界拒绝（v0.55.0 开发者模式放开拒绝名单/边界，`write_file` 越界路径安全显示） |
| `cici/tools/policy.py` | 进程级开发者模式开关 `set_dev` / `is_dev`（v0.55.0，由 bridge `/settings` 的 `dev` 驱动，默认关） |
| `cici/tools/registry.py` | 注册表 + `BuildContext`（workspace/deny/dump），`exec` 在此注册 |
| `cici/tools/py_session.py` | `py`：子进程常驻解释器，跨调用保状态，超时 kill 自动重启（v0.11.0） |
| `cici/tools/evidence.py` | `elf_evidence`：薄封装，入参走 `files.resolve`，超 48KB 落盘 artifact 只回摘要（v0.12.0） |
| `cici/tools/disasm.py` | `disasm`：后端降级反汇编，ELF e_machine 识别，64KB 切片 + limit（v0.23.0） |
| `cici/tools/pwnkit_ev/` | vendored pwnkit evidence 层：`elfread.py` ELF 解析 + `probe.py` 探测编排，纯标准库、只读不执行（v0.12.0） |
| `cici/tools/win_host.py` | 常驻 PowerShell UIA 后端 Python 端：懒启动 / 串行 id 请求 / 超时重启 / 崩溃重试一次 / 空转回收 / `find_window`（v0.50.0） |
| `cici/tools/win_uia_host.ps1` | 纯 ASCII PowerShell 5.1 UIA 宿主：JSON 行协议 + list/focus/tree/invoke/setval/type/keys/clip/click/shot；树预算/折叠/q 过滤/模态标记（v0.50.0） |
| `cici/tools/window_tool.py` | `window` 工具：9 动作、树/列表渲染、invoke/click/type/key 后 delta 校验、剪贴板恢复、6KB 截断（v0.50.0，仅 Windows，`/settings` computer_use 门控） |

测试：全量在 `tests/ctf/`（unittest 629 + pytest 373 = 1002 passed；agentui 177 另算；PTY 仅 POSIX）；
工具层单测在 `tests/ctf/unit/tools/`（含 `test_win_host.py` 假进程注入、`test_window_tool.py` 假 host），
不经内核、直接调 dispatch。
演示：`python3 tests/ctf/scripts/demo_tools.py`。

---

## 11. 验收标准（M1）

用这四个工具解一道 zip 套娃题，要求：

- 全程不用人工干预
- 步数 ≤ 30
- 成本 ≤ 2 元
- 产出 `runs/<id>/{transcript.jsonl, artifacts/, writeup.md}`
- JSONL 可 `resume` 续跑
