# Cici（CTF 版）

本地运行的 CTF 解题 agent。给它一个题目目录，它自己看文件、跑命令、写脚本、拿 flag。

**当前版本 v0.64.0**（ctf 版 Cici；详见 [`docs/ctf/CHANGELOG.md`](../docs/ctf/CHANGELOG.md)）。
配套：TUI 前端 `../cici_agentui/`（AgentUI）、Python 内核 `../core/`（v1.7.1 / v2.0.0，见文末相关项目）。

---

`chat` 和 TUI 的普通单智能体新会话使用通用工作区提示词，适合编程、逻辑推理、数据分析与写作。`--check` 匹配本轮回答中的文本标记，不执行命令。旧会话保留原系统提示。

## 快速开始

以下命令在 `ctf/` 目录执行（仓库根为 `..`）：

```bash
pip install -r requirements.txt
cp .env.example .env            # 填 DEEPSEEK_API_KEY（或 QWEN_API_KEY），见下节「API key 设置」

# 一次性任务：跑到判据满足或预算耗尽
python3 -m cici run challenges/misc5 --hint A

# 交互式对话：模型答完等你下一句（/exit 结束）
python3 -m cici chat --workdir /tmp/work

# 不花钱先看计划
python3 -m cici run challenges/misc1 --hint A --dry
```

TUI（AgentUI）从仓库根启动：

```bash
# Windows：起 TUI（默认用 Windows Terminal，失败降级；工作区默认 %USERPROFILE%\cici-workspace）
powershell -ExecutionPolicy Bypass -File scripts\start-tui.ps1

# 或手动接入 cici bridge（--cwd 指向 ctf/）
cd ../cici_agentui
pip install -r requirements.txt
python3 -m agentui --adapter cici --cwd ../ctf \
  --backend "python -m cici bridge --workdir ./work --model deepseek-flash"
```

TUI 速览：`/help` · `/clear` · `/restart` · `/reload` · `/resume [tag]` · `/step <N|off>` ·
`/multi <N|off>` · `/team [on|off|status|cancel]` · `/model [名字]` · `/mcp` · `/settings` · `/update` · `/login [平台]` · `/quit`。
支持忙线插话、`/resume` 选择菜单、`/model` 运行中换模型、`/settings` 的 `self_tools`（agent 自改工具/技能）、
`team`（Agent Team）与 `computer_use`（Computer Use），详见 [`../cici_agentui/README.md`](../cici_agentui/README.md)。
TUI 走 bridge 接 MCP：启动 bridge 加 `--mcp-config <yaml|json>`，并在 `--tools` 里含 `mcp`（或运行中切工具集）才挂出 MCP 工具。
`/team` 默认关：在 TUI `/settings` 打开 Agent Team 即进入团队模式（= `/team on`；bridge 把团队规则经
`Kernel.set_system_suffix` 追加进 system prompt，主 agent 自己用 `team_spawn` 分派队友，不必你指定角色；
结论作为工具结果回主 agent），`/team off` 退出模式、`/team status` 看状态、`/team cancel` 停队友，
其他参数只给用法提示（不再手动直派）；队友在群聊里以 `◆ recon#0` 发言并共享黑板 `.cici-team/board.md`，
上限默认 8（`CICI_TEAM_MAX` 可覆盖）、默认 12 步。
Computer Use 默认关：TUI `/settings` 打开 `computer_use` 后 agent 多出 `window` 工具（列窗口 / 读 UIA 控件树 /
触发控件 / 点击 / 输入 / 按键 / 剪贴板 / 截图），仅 Windows，会真实移动鼠标键盘；后端是常驻 PowerShell（无冷启动）。

---

## API key 设置

复制样例再填：`cp .env.example .env`（`.env` 在 `.gitignore` 里，不会被提交）。
TUI 里也可以直接 `/login` 选平台粘贴 key（写进 `ctf/.env`，`Ctrl+S` 设默认模型）。

| 平台 | 想用的模型 | 填哪个变量 | 去哪申请 |
|---|---|---|---|
| DeepSeek 官方 | `deepseek-flash`（默认、最便宜）/ `deepseek-v4-pro` | `DEEPSEEK_API_KEY` | platform.deepseek.com → API keys |
| 阿里云百炼（聚合） | `qwen4-max` / `kimi-k3.1-pro` / `glm-5.4` | `QWEN_API_KEY` | bailian.console.aliyun.com → API-KEY |
| 智谱 GLM 官方 | `glm-5.4` | `GLM_API_KEY` | open.bigmodel.cn |
| Moonshot Kimi 官方 | `kimi-k3.1-pro` | `KIMI_API_KEY` | platform.moonshot.cn |
| MiniMax 官方 | `MiniMax-M4` | `MINIMAX_API_KEY` | platform.minimaxi.com |
| 自定义（OpenAI 兼容） | 任意 | `CICI_BASE_URL` + `CICI_API_KEY` + `CICI_MODEL` | 你的服务 |

规则：
- 模型名以 `deepseek-` 开头 → DeepSeek 官方；`glm-*` / `kimi-*`（或 `moonshot*`）/ `minimax*`
  **配了对应官方 key 就直连官方，没配回退百炼**；其余一律走百炼（`dashscope.aliyuncs.com/compatible-mode/v1`）。
- `CICI_BASE_URL` 优先于内置端点（自定义端点用）；它和 `CICI_API_KEY` / `CICI_MODEL` 是一组。
- `CICI_MODEL`：`chat` / `bridge` 不给 `--model` 时的默认模型（TUI `/login` 的 Ctrl+S 写它）。
- `CICI_API_KEY` 是「全局覆盖」（优先级最高）—— 只配一家或自定义端点时用；**两家都配时别填它**，会顶掉另一家的 key。
- `CICI_REASONING_EFFORT`：覆盖发给 DeepSeek/GLM 的 `reasoning_effort`（默认 `high`）。
- `CICI_ENDPOINTS`（JSON）：多端点表 `{id: {label, base_url, api_key, models: [...], last_model}}`；可选能力声明 `context_window` / `price_in` / `price_out`（端点级），`models` 项可为 `{"name": …, "context_window": …, …}` 逐模型覆盖；`base_url` 是 `localhost` / `127.0.0.1` 时 `api_key` 可留空；`CICI_MODEL` 可写 `endpoint/model`（如 `relay-a/deepseek-v4-pro`），`CICI_DEFAULT_ENDPOINT=<id>` 让裸模型名走默认端点。
- `CICI_ALLOW_CROSS=1`：放行「官方 key 发到非官方 host」（默认会拒绝跨站发送密钥）。
- `CICI_ENV_EXTRA=NAME1,NAME2`：子进程环境白名单之外显式放行的变量名（dev / `CICI_ENV_PASSTHROUGH=1` 下也生效，用于放密钥类变量）。
- `CICI_ALLOW_INSECURE_HTTP=1`：放开明文 `http://` 端点（默认只允许 https，`http://` 仅限 localhost / 127.0.0.1）。
- `CICI_CONTEXT_WINDOW=<tokens>`：手工指定上下文窗口（最高优先级；不设时按已知模型表 → 端点探测（`/models`·`/props`·`/health`，×0.8）→ 128K 兜底）。
- `CICI_REPLAY_REASONING=0`：关掉推理回放（默认开：对齐 Pi 让模型接着想；本次实测 reasoning 37.9k→19.4k、缓存 96.4%；v0.28.2 的默认关是在输出太小/前缀不稳前提下测的）。
- `CICI_STREAM=0`：关回非流式（默认 SSE 流式）；`CICI_STREAM_IDLE_TIMEOUT`：流空闲判死秒数（默认 120）。
- 真实环境变量优先于 `.env`：`DEEPSEEK_API_KEY=sk-... python3 -m cici run challenges/misc1 --hint A` 也认。
- 占位符 key（如 `sk-xxxxxxxx`、`your-…`、`<…>`）视为未填。
- 验证：`python3 -m cici probe deepseek`（真发一个小请求）；不花钱先看计划用 `--dry`。
- 常见报错：
  - `模型 X 走 Y，但缺 key（.env 里加 …_API_KEY）` → 对应变量没填 / 不在 `ctf/.env`
  - `HTTP 401` → key 不对；**手动填了 `CICI_API_KEY` 时它会顶掉 `DEEPSEEK_API_KEY`**（`.env.example` 里已默认注释掉）

---

## 命令（9 个）

| 命令 | 作用 |
|---|---|
| `run` | 跑一个 challenge（A/B/C 三档 hint、`--model`、`--multi N`、`--steps/--cost/--seconds`、`--temperature`、`--repeats`、`--no-escape`、`--stagnation`、`--dry`、`--force`） |
| `chat` | 交互式对话（模型答完停下，等你说下一句；`/exit` 结束；带 `--workdir` / `--task` / `--check` / `--model` / `--steps` / `--mcp-config` 等） |
| `bridge` | JSONL over stdio —— 给 TUI / 桌面端用的桥（支持 `user` / `cancel` / `budget` / `multi` / `model` / `resume` / `setting` / `tools` / `exit`；`--mcp-config` 接 MCP） |
| `batch` | 扫目录跑所有 challenge |
| `compare` | 对比若干 run 的指标 |
| `report` | 从 transcript 重建 writeup |
| `resume` | 从 checkpoint 断点续跑 |
| `bench` | 回归基准：对比基线（`--baseline` 指定；默认 `tests/ctf/profile/bench_baseline.json`；支持 `--only/--model/--hint/--repeats/--save`） |
| `probe` | 探测供应商 API（usage 字段 / tool_calls / 跨模型） |

说明：
- `run --multi N`（N≥2 启用，默认关）：N 个 solver 并行下注，各自独立 `runs/<tag>-s{i>/` 与工作区，
  `--cost C` 按 C/N 分摊，先出 flag 即软停其余，汇总写 `runs/multi-<tag>.json`。
- `chat` / `bridge` 的单 agent 交互会话默认使用 `files,py` 和基础 `exec`，自动挂上下文压缩；bridge 还支持 `--tools` / `settings` /
  运行中 `/model` / `/resume`，`self_tools` 打开后挂 `update_tools` / `save_skill`。
- MCP：`run` / `batch` / `bridge` / `chat` 均支持 `--mcp-config`（`.yaml` / `.yml` / `.json`，默认读 `ctf/mcp_servers.yaml`）；
  bridge 当前工具集含 `mcp`（如 `--tools py,mcp`）才挂出 `mcp__<server>__<tool>`，chat 有配置即挂；配置示例见 `ctf/mcp_servers.yaml`。
- `--steps <= 0` 表示不限；预算默认不限，只有 `challenge.yaml` 写了或 CLI 显式给才生效。
- 完整参数与协议示例见 [`docs/ctf/CLI.md`](../docs/ctf/CLI.md)。

---

## 目录

```
ctf/
├── cici/                    agent 本体（52 个 .py + 常驻 UIA 脚本 win_uia_host.ps1）
│   ├── core/                内核：kernel / context（历史不变量 + 压缩应用）/ guards（L1/L2/L3）/
│   │                        llm / events / record
│   ├── tools/               工具：exec（基础）；files / py / elf_evidence（含 pwnkit_ev）/ disasm /
│   │                        http / session(PTY) / skill / get_hint / MCP 工具 / window（Computer Use）；
│   │                        bridge 侧 update_tools / save_skill
│   ├── drivers/             general（通用对话 / 回答标记）、ctf（判据 / prompt / writeup / 脱困）、compact（压缩）、assemble（Kernel 唯一装配点）、team（/team）
│   ├── cli/                 run/chat/bridge/batch/compare/report/resume/bench/probe；
│   │                        bridge/ 包（protocol / tools / workspace / session）
│   ├── providers.py         供应商 / 密钥 / 上下文窗口 / 价格知识
│   ├── skills.py / mcp.py   技能加载/热载、MCP 接线
│   └── __main__.py          python3 -m cici
├── challenges/              14 道示例题（misc1–misc11 + web1 + crypto1 + crypto2）
├── skills/                  9 条内置技能（markdown，agent 自己判断用不用）
├── .env.example             供应商 / 模型 / key 配置样本
└── requirements.txt
```

---

## 题目（14 道）

`challenges/` 下每道题一个目录：`challenge.yaml`（题干 / 提示 / flag 判据 / 工具开关）+
`README.md` + 附件。

| 题 | 类型 | 要点 |
|---|---|---|
| misc1–4 | misc 入门 | base64 / zip / PNG / 编码链 |
| misc5 | 非标准 PNG | chunk 顺序打乱 |
| misc6 | LSB | 位平面 |
| misc7 | 私有协议 | 自定义帧格式 |
| misc8 | 组合链 | 多层嵌套 |
| misc9 | 容器 + 陷阱 | 假 flag 明文可见，真 flag 分两半（XOR + AES） |
| misc10 | stripped ELF | `objdump -d -M intel` + `.rodata` 反算 |
| misc11 | ret2win | 栈溢出，需要 PTY 会话工具 |
| web1 | Web 入门 | 本地 HTTP 服务：未签名 cookie + `X-Forwarded-For` 伪造成内网（`session` + `http`） |
| crypto1 | RSA 低指数 | `e=3` 且 `m^3 < n`，整数立方根还原明文 |
| crypto2 | OTP 重用 | 同一 keystream 用两次，已知一条明文还原另一条（two-time pad） |

---

## 相关项目

- `../core/` —— Python 内核（v1.7.1）完整版：源码 + 历史版本 + 补丁 + 文档
- `../core/Cici-core-v2.0.0/` —— Cici-core v2.0.0（自主维护，对齐 Pi 风格；thinking 回传 / `bash`·`read`·`write`·`edit`）
- `../cici_agentui/` —— 通用终端聊天前端（TUI，agentui v0.30.0；经 `cici bridge` 接入）
- `../forensics-kit/` —— 取证版 Cici 的工程包（MCP 工具层 + 提示词层）
- `../tests/` —— ctf 的测试工具（718 + 373 用例、fuzz、脚本、bench 基线；unit 含 4 条文档防回归 + 2 条脚本检查）
- `../docs/` —— 工程文档（KERNEL / TOOLS / CLI / CHANGELOG / 观察 / 报告 / 审核 / GAPS）

> 测试：`cd ctf && python3 -m unittest discover -s ../tests/ctf/unit`（718 用例）+
> `python3 -m pytest ../tests/ctf/legacy -q`（373 用例）；agentui 177、cici_lite 30、cici_sandbox 42+6 与 core v2 277+11 另见 [`../tests/README.md`](../tests/README.md)。

License: MIT，见仓库根 [LICENSE](../LICENSE)。
