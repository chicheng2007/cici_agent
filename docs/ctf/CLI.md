# Cici CLI

> 版本：ctf v0.63.0
> 入口：`python3 -m cici <子命令>`（`tests/ctf/scripts/run_task.py` / `tests/ctf/scripts/probe.py` 保留为兼容包装）

---

## 1. 九个子命令

```bash
python3 -m cici run <challenge-dir>        # 跑一次
python3 -m cici chat [--workdir DIR]       # 交互式对话（REPL）
python3 -m cici bridge [--workdir DIR]     # JSONL over stdio 桥（TUI/桌面端）
python3 -m cici batch <challenges-root>    # 扫目录批量跑
python3 -m cici compare <run> <run> ...    # 对比多次运行
python3 -m cici report <run-dir>           # 重建 writeup
python3 -m cici resume <run-dir>           # 断点续跑
python3 -m cici bench [root]               # 回归基准：对比基线
python3 -m cici probe [provider ...]       # 供应商体检
```

### run

```bash
# 按 challenge.yaml 的 models × hints 全部跑
python3 -m cici run challenges/misc5

# 只跑一组
python3 -m cici run challenges/misc5 --model qwen4-max --hint B

# 只看计划不真跑（调试 prompt / 参数）
python3 -m cici run challenges/misc5 --dry

# 同组跑 3 次看方差（覆盖 challenge.yaml 的 repeats）
python3 -m cici run challenges/misc5 --repeats 3

# 显式开启预算上限（默认不限；challenge.yaml 写了 budget: 才按写的来）
python3 -m cici run challenges/misc5 --steps 20 --cost 1.5 --seconds 600

# 多 solver 并行下注（N>=2 启用，默认关）：方向卡 static/dynamic/structure，
# 每 solver 独立 runs/<tag>-s{i>/ 与 cwd 别名；--cost C 每 solver 分 C/N，
# --steps/--seconds 每 solver 各自一份；先出 flag 即软停其余，汇总落 runs/multi-<tag>.json
python3 -m cici run challenges/misc5 --multi 3 --cost 1.5

# bridge（TUI/桌面端 JSONL 桥）启动时开启 / 运行中经 stdin 切换
python3 -m cici bridge --workdir ./work --model deepseek-flash --multi 3
# stdin: {"type":"multi","n":3} 开启；{"type":"multi","n":0} 关闭；multi 每次用户消息独立 fan-out
```

跑完会打印聚合表（`+-` 后是标准差）：

```
model            hint   n   成功           步数             cost
------------------------------------------------------------
deepseek-flash   A      3    3      2.33+-0.58    0.0041+-0.0005
```

**单次结果在方差面前没意义**——同 prompt 两次跑差 ±2 步是常态，
组间差（B 比 A 少 1 步）可能被噪声盖过。要判断 A/B 对照是否显著，至少 `--repeats 3`。

`--dry` 的实际输出：

```
challenge=misc5 expect='flag{aes_chunk_h1dd3n_0k}' kp_resistant=True
  model=deepseek-flash     hint=A  0 字符  budget=steps 不限 / 不限 / 不限
  model=deepseek-flash     hint=B  208 字符  budget=steps 不限 / 不限 / 不限
  model=qwen4-max          hint=A  0 字符  budget=steps 不限 / 不限 / 不限
共 6 组、6 次请求，成本上限 不限
```

### chat

交互式对话（REPL）：模型答完停下，等用户下一句；`/exit` / `/quit` / Ctrl-D 结束。
`chat` 和普通单 agent `bridge` 新会话使用通用工作区规则。自动压缩时优先保留用户约束、数据口径、已完成的修改及验证状态。`/resume` 沿用历史系统提示，不会把旧会话改成新模式。

`--check` 仅检查当前不带工具调用的助手回答，按字面子串匹配；用户输入、工具返回及先前回合不会触发本轮匹配。不指定或只传空白时不设判据。命中标记不代表答案正确，也不运行验收命令。

```bash
python3 -m cici chat --workdir ./work
python3 -m cici chat --task "先看看 data.csv" --workdir ./work
python3 -m cici chat --workdir ./work --model qwen4-max --steps 60 --cost 2 --seconds 600

# 接 MCP（YAML 或 JSON；默认读 ctf/mcp_servers.yaml）
python3 -m cici chat --workdir ./work --mcp-config mcp_servers.json
```

常用参数：`--workdir`（工作目录，默认 `.`）、`--task`（开场白）、`--check`（回答中的文本标记）、
`--model`、`--tag`、`--steps/--cost/--seconds`（0 / 负数 = 不限）、`--reasoning-effort`、`--force`、`--quiet`、
`--allow-project-dir`（允许工作目录是含 `cici/` 或 `.git/` 的目录）、
`--mcp-config`（MCP 配置 `.yaml/.yml/.json`，默认 `ctf/mcp_servers.yaml`；有配置即挂 `mcp__*` 工具）。

### bridge

桌面端 / TUI 用的 JSONL over stdio 桥（每行一个 JSON，stdin 收 `user` / `cancel` / `budget` /
`multi` / `model` / `resume` / `setting` / `tools` / `exit`）：

```bash
python3 -m cici bridge --workdir ./work --model deepseek-flash [--multi 3] [--tools py,disasm]
```

- `--workdir` 是**模板目录**：默认每次会话把模板拷到 `runs/<tag>/workspace` 作为本次工作区
  （会话内多轮共用；`ready.workspace` 指向它，模板目录不被修改）；`--in-place` 回到旧行为
  （直接在 `--workdir` 里干活）。
- `--multi N` 或运行中 stdin `{"type":"multi","n":N}`：多 solver 并行（默认关；每条用户消息
  一次独立 fan-out，无跨轮对话记忆；`/multi off` 回单 agent 交互）。
- 多 solver 模式下每个 solver 仍会从本次会话工作区再拷一份到 `runs/<tag>-m{k}-s{i}/workspace`。
- stdin `{"type":"resume","tag":"chat-…"}`：切到已有 `runs/<tag>` 续跑（`tag` 是 `runs/` 下的目录名，
  不带路径）；被切走的会话不 emit `finished`（改发 `已载入 runs/<tag>（N 条历史），继续。` status）；
  `kernel.resume` 会立刻调一次模型（同 `cici resume` 语义）；tag 不存在时发 fatal 但进程不退出。
- `--tools <逗号分隔>`：初始工具开关（默认 `files,py`；TUI `/ctf on` 后切 `py,elf_evidence,skills`；
  可选 `files,py,elf_evidence,disasm,http,pty,skills,mcp`；`exec` 永远在）。
- MCP：`--mcp-config <path>` 指定配置（`.yaml` / `.yml` / `.json`，默认读 `ctf/mcp_servers.yaml`）；
  当前工具集含 `mcp`（如 `--tools py,mcp` 或运行中切换工具集）才挂出 `mcp__<server>__<tool>`；
  `/resume` 切到另一 workspace 时重建 hub；会话结束关闭子进程；启动失败只发 status，不中断会话。
- stdin `{"type":"setting","key":"self_tools","on":true}`：开关「Agent 自己改工具」（默认关；未知 key 忽略）；
  打开时单 agent 会话挂 `update_tools` 工具，agent 可用 `{"tools":[...]}` 自改本会话工具集（会替换列表；
  非法参数返回错误文本不崩）；若当前工具含 `skills` 还挂 `save_skill`（写技能到用户目录并立即生效）；
  仅单 agent 交互会话，multi 不接。
- stdin `{"type":"setting","key":"team","on":true}`：开关 Agent Team（默认关；未知键忽略）；**设置即模式**——
  写入 `settings.team`、`state["team_mode"] = bool(on)`、按新模式重算 kernel 工具（挂/摘 `team_spawn` /
  `team_status`，不重发 tools 事件）、并通过 `kernel.set_system_suffix` 追加/清空 `TEAM_SYSTEM_RULES`
  （进 system prompt）；`on` 时额外回 status「已进入团队模式：主 agent 可调用 team_spawn 自己分派队友
  （/team off 退出模式）」。未开启时 `team` 请求只回一条 status 提示。
- stdin `{"type":"setting","key":"dev","on":true}`：开关开发者模式（默认关）；写 `settings.dev` 并回
  `dev = 开/关` + 「开发者模式已开启：文件可越界/读写 .env 密钥、子进程继承完整环境变量（密钥类名字仍剔除，CICI_ENV_EXTRA 放行）；谨慎」/
  「开发者模式已关闭：权限恢复默认限制」status，按最新设置重算 kernel 工具（`settings.dev` 为真时给主 agent 追加
  `provider` 工具：`action=models` 拉模型列表 / `action=set` 写 `ctf/.env` 并立即切换会话模型；key 会进对话记录，
  返回只回显前4****后4）。**v0.55.0 起同时放开 tools 层全部权限**：`tools/policy.set_dev` 打开后
  `files.resolve` 绕过拒绝名单与工作区边界、`clean_env` dev 放行全部变量但密钥类名字仍剔除（除非 `CICI_ENV_EXTRA` 显式列出）；`prepare` 按 `settings.dev` 设置、
  `run()` finally 复位为关。只影响当前 bridge 进程（TUI 单 agent），`run`/`batch`/`chat` 不读该设置；
  READY 的 `settings` 带 `dev: false`。
- stdin `{"type":"setting","key":"computer_use","on":true}`：开关 Computer Use（`window` 工具，默认关；仅 Windows）；
  写 `settings.computer_use` 并回 `computer_use = 开/关` status，随后按最新设置重算 kernel 工具集（挂/摘 `window` spec，
  不重发 `tools` 事件）；bridge 的 `build(..., computer_use=True)` 让 `window` spec 常驻 `specs_all`，是否挂出由该开关门控；
  仅单 agent/bridge 会话有效，run/batch/chat 不接。
- 技能目录：内置 `ctf/skills/` + 用户/agent 自写 `~/.cici/skills/`（`CICI_USER_SKILLS` 可覆盖，home 下
  `git pull` 清不掉）；多目录合并加载、同名用户优先；`skill()` 每次调用前自动 reload。
- stdin `{"type":"tools","list":["py","disasm"]}`：直接替换当前工具集（去重保序、未知名字丢弃、`exec` 永远在）；
  工具集变化会 emit `{"kind":"tools","data":{"tools":[...]}}`。
- stdin `{"type":"model","name":"qwen4-max"}`：运行中切换本会话模型（缺 key 发 status 报错且不改；
  同 provider 只更新 `llm.model`；换 provider 或 key 变化时重建 LLM 并替换 `kernel.llm`；下一步生效）。
  `/resume` 优先用原 run 的 model，否则沿用当前 `state["model"]`；同时同步 `compactor.llm` 与 `context_tokens`。
- stdin `{"type":"mcp"}`：查询 MCP 状态，回一条 `status`（配置路径 / server 与工具 / 当前工具集
  是否已挂 mcp / 错误 + 配置提示；`/resume` 换 hub 后自动跟随）。
- stdin `{"type":"team","action":"on"|"off"}`：进入 / 退出团队模式——`on` 后主 agent 工具集
  自动挂上 `team_spawn` / `team_status`（需 `settings.team` 为真），`off` 摘掉并软停队友（`off` 不动
  `settings.team`）；两者都通过 `kernel.set_system_suffix(TEAM_SYSTEM_RULES / "")` 追加/清空 system 规则
  （不再注入 inbox user 消息）；status 文案为「已进入团队模式：主 agent 会自己分派队友（/team off 退出）」/
  「已退出团队模式」。`{"type":"team","action":"cancel"}` 软停所有在跑队友（模式保持）；
  `{"type":"team","action":"status"}` 查成员状态；`{"type":"team","action":"spawn","role":"recon","task":"…"}`
- stdin `{"type":"ctf","on":true|false}`：切换 CTF 模式（CTF 提示词 + 工具 `py,elf_evidence,skills` +
  `annotate_tool_result` + CTF 摘要 prompt；回一条 status；默认通用模式；TUI `/ctf` 发这个）。
- `ready` 事件含可选字段 `"ctf_mode": false`（后端当前是否 CTF 模式）。
  手动直派队友（后台线程，保留向后兼容，TUI 已不再发送）。队友 = 独立 kernel，共享 workspace 与黑板
  `ws/.cici-team/board.md`，上限默认 8（`CICI_TEAM_MAX` 可覆盖）、默认 12 步；
  成员表写 `runs/<tag>-team.json`；群聊 `assistant` / `tool` 事件 data 带可选 `speaker`（如 `recon#0`），
  进度与收工仍走 `status`（不加新 kind）。
- 事件 data（v0.56.0）：`awaiting_input`（交互式答完等待下一句）与 `done`（回合结束）带可选 `usage`
  （回合累计：`prompt_tokens` / `completion_tokens` / `cache_hit_tokens` / `cache_miss_tokens` /
  `reasoning_tokens` / `total_tokens`）；bridge 原样转发，TUI 收尾行显示 `in N / out N / X.X tok/s`。
- 自动上下文压缩：bridge / `cici chat` 的单 agent 交互会话挂 `drivers.compact.Compactor`（按模型上下文窗口触发，
  `providers.context_window_for`：`CICI_CONTEXT_WINDOW` → 表 → 端点探测 → 128K）；超窗口时把较早历史压成摘要，成功后注入宿主状态（`step / cwd / solved / failed_routes`）。
  bridge 把内核 `compacted` 事件转成 status：`上下文已压缩：before → after 条`（失败为 `压缩未生效`）。
- `ready` 事件：
  `{"kind":"ready","run":"…","workspace":"…","model":"…","endpoint":"relay-a"|null,"endpoint_label":"relay-A"|null,
  "models":[{"ref":"relay-a/m9","endpoint":"relay-a","label":"relay-A","model":"m9","provider":"bailian",
            "family":"minimax","context":128000,"price_in":10.0,"price_out":30.0,"has_key":true},…],
  "engine":"cici","engine_version":"<版本>",
  "settings":{"self_tools":false,"team":false,"computer_use":false},"tools":["files","py"],"transcript":"…"}`
  （`engine` / `engine_version` 自 v0.39.0 起、`settings` / `tools` 自 v0.40.0 起为向后兼容扩展字段；
  初始工具集随 ready 下发；`endpoint` / `endpoint_label` / `models` 自 v0.63.0 起下发 ——
  `models` 是 `/model` 菜单数据源：站点标签、厂家家族、上下文窗口、价格、有没有 key）。
- `model_changed` 事件（v0.63.0）：`{"kind":"model_changed","data":{"model":"relay-a/m9","endpoint":"relay-a",
  "endpoint_label":"relay-A","provider":"bailian"}}` —— `on_model` 校验通过、`.env` 落盘之后才发；
  被拒（未知端点 / 没 key）不发。TUI 收到才定稿当前模型显示，不自己写 `.env`。
- `reload_model` 输入消息（v0.63.0）：`{"type":"reload_model"}` —— 重读 `.env` 重建当前模型的 LLM
  （当前模型没 key 自动切到有 key 的）；`/login` 删端点后 TUI 会发。

### batch

扫 `<root>` 下所有含 `challenge.yaml` 的子目录，依次跑，最后写 `runs/aggregate.md`：

```bash
python3 -m cici batch challenges --model deepseek-flash
```

### compare

```bash
python3 -m cici compare runs/misc5-ds-A runs/misc5-ds-B runs/misc5-ds-C
```

输出：

```
run                      model            hint       结果        步      用时     cost   hit    思考
---------------------------------------------------------------------------------------------
misc5-ds-A               deepseek-flash   A          success  10   35.1s  0.0744  0.90  5192
misc5-ds-B               deepseek-flash   B          success   8   15.9s  0.0380  0.88   827

deepseek-flash 相对 misc5-ds-A:
  misc5-ds-B               步 -2  cost -0.0364
```

### bench

回归基准：用固定题集对比基线，测的是「同一批题、同样的模型，步数 / 成本 / 成功率变了没有」。
默认基线 `tests/ctf/profile/bench_baseline.json`。

```bash
python3 -m cici bench challenges
python3 -m cici bench challenges --only misc5,misc9 --repeats 1
python3 -m cici bench challenges --save          # 用本次结果更新基线
python3 -m cici bench --save-only                # 只从 runs/ 重新生成基线，不跑
```

常用参数：`root`（默认 `challenges`）、`--baseline`、`--only`、`--model`、`--hint`、`--repeats`、
`--save` / `--save-only`、`--quiet`。

### probe

对真实端点发最小请求，摸清「文档里查不到、只能实测」的东西：

```bash
python3 -m cici probe                  # 探 .env 里配了 key 的所有 provider
python3 -m cici probe deepseek bailian  # 只探指定的
python3 -m cici probe --out /tmp/p     # 产物目录（默认 tests/ctf/profile/）
```

| 探测项 | 为什么需要 |
|---|---|
| `usage` 字段名 | 各家不同：DeepSeek 有 `prompt_cache_hit_tokens` / `prompt_cache_miss_tokens`，百炼只有 `prompt_tokens_details.cached_tokens` |
| `tool_calls` 形状 | `arguments` 是字符串还是对象、调用时 `content` 是 `None` 还是空串 |
| `content=None` 历史 | 有些模型会 400 |
| `thinking` / `reasoning_effort` | 文档说支持，实际可能被忽略 |
| 并行 `tool_calls` | 内核串行执行，但要知道对手发几个 |
| 跨模型续跑 | A 生成的历史喂给 B 是否 200 |

产物：`tests/ctf/profile/usage_matrix.json` + `tests/ctf/profile/cross_model.json`。
结论用来修 `cici/core/llm.py` 的 `USAGE_FIELD_HINTS` 与 thinking 透传，不靠猜。

### report / resume

`report` 从 `summary.json` 重建精简 writeup（`--force` 覆盖）；
`resume` 读回 `transcript.jsonl` 继续跑（内核 `Kernel.resume` 已支持）。

---

## 2. challenge.yaml

```yaml
name: misc5
title: AES + 自定义 chunk
description: flag 用 AES-256-CBC 加密，key/iv 藏在 IDAT 解压后的前 48 字节。

# 判据：必填。宽松正则需要 --allow-loose
expect: flag{aes_chunk_h1dd3n_0k}

# 出题自检通过才写 true（见 docs/observation-guides/challenge-design.md）
kp_resistant: true

# 三档对照：A 无 hint / B 通用规范 / C 剧透
hints:
  A: null
  B: "PNG 文件格式：前 8 字节魔数……"
  C: "补充线索：IDAT 解压后前 32 字节是 key……"

# 可选：不写 = 不限；显式写了才生效（CLI --steps/--cost/--seconds 可覆盖）
budget:
  steps: 20
  cost: 1.5
  seconds: 600

models: [deepseek-flash, qwen4-max]
repeats: 1
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `name` | 否 | 默认取目录名；用于 run 目录命名 |
| `expect` | **是** | 精确子串；缺了要 `--allow-loose` 才能跑 |
| `kp_resistant` | 否 | 只是标记；实际由 `challenge-design.md` 的四条自检决定 |
| `hints` | 否 | 映射 `A/B/C -> 文本`；缺省只有 `A: null` |
| `budget` | 否 | `steps` / `cost` / `seconds` / `tokens`（缺省不限） |
| `budget_wrapup` | 否 | 预算耗尽收尾（默认 `true`；`false` 关闭；交互式不启用） |
| `models` | 否 | 缺省 `[deepseek-flash]` |
| `repeats` | 否 | 重复次数（默认 1；多次运行并统计方差；CLI `--repeats` 可覆盖） |

### 为什么 `expect` 是必填

判据看到的是 `run_tail`，**包含工具读入的一切文本**。题面示例、干扰 flag、二进制里的假串
都会命中宽松正则（misc1 第一次实测就 2 步假成功）。所以 CLI 强制 `expect`，
要宽松匹配必须显式 `--allow-loose`。

---

## 3. 产物布局

```
runs/<tag>/
├── transcript.jsonl     完整历史（可 resume、可回放）
├── summary.json         结果 / usage / cost / metrics
├── writeup.md           自动生成的解题记录
├── workspace/           题目副本（**不含 challenge.yaml** —— 里面有 expect 答案）
└── artifacts/           工具输出超限时的全量落盘
```

`tag` 默认 `<challenge>-<model>-<hint>`，可用 `--tag` 覆盖（覆盖时仍会拼上 model/hint，避免多组互相覆盖）。

**注意**：`workspace/` 是题目副本，但**排除了 `challenge.yaml`** —— 里面的 `expect`
就是答案，被模型 `read_file` 读到就一步交卷了（v0.7.2 实测踩过：misc5 从 16 步变成 2 步）。

**答案泄漏防护**（两道）：

1. `workspace/` 复制时排除 `challenge.yaml` / `challenge.json`
2. 复制后 `scan_for_leak()` 扫一遍：**任何文件**包含 `expect` 就报错、不开跑

第 2 条是「从结果反查」——黑名单只能挡已经想到的文件名（`solution.md` / `notes.md`
换个名字就漏），扫描挡的是实际有没有泄漏。

**run 目录撞车会报错**：同 tag 第二次跑会被拒缩（避免 transcript 混在一起），
确实要追加用 `--force`。

---

## 4. 实现结构

```
cici/
├── providers.py 供应商 / 密钥 / 上下文窗口 / 价格知识（无 CLI 依赖；runner 保留 re-export）
├── skills.py / mcp.py
├── drivers/     ctf（判据/prompt/writeup/脱困）、compact（压缩）、assemble（build_kernel / swap_llm = Kernel 唯一装配点）
├── core/        kernel / llm / events / record
├── tools/       工具层
└── cli/
    ├── config.py   challenge.yaml 解析与校验（Challenge / BudgetCfg / validate）
    ├── runner.py   run_once()：tools + driver（调 assemble.build_kernel）；provider 兼容导出
    ├── chat.py     交互式 REPL（模型答完等下一句；/exit；挂压缩 / 脱困）
    ├── bench.py    回归基准（对比 tests/ctf/profile/bench_baseline.json）
    ├── multi.py    多 solver 并行编排（run = run_multi；先出即软停；runs/multi-<tag>.json）
    ├── bridge/     TUI/桌面端 JSONL over stdio 桥（包）
    │   ├── protocol.py   协议 docstring + UTF-8 reconfigure + _out_lock / _emit / _stdin_reader
    │   ├── tools.py      ALL_TOOLS / _ToolRuntime / update_tools / save_skill / _handle_setting
    │   ├── workspace.py  _snapshot / _deliverables / _load_resume
    │   ├── session.py    Session（原 bridge() 20 个闭包 → 方法）+ bridge(args)
    │   └── __init__.py   兼容门面 re-export 旧名
    ├── probe.py    供应商体检（usage 字段 / tool_calls / thinking / 跨模型）
    └── main.py     argparse 子命令
cici/__main__.py   python3 -m cici
```

`tests/ctf/scripts/run_task.py` 与 `tests/ctf/scripts/probe.py` 保留为兼容包装。
两边行为一致，因为只有一份实现。

---

## 5. 成本口径

`providers.MODEL_PRICES`（元 / 百万 token，官方价目；`runner` 仅保留 re-export）：

| 模型 | 输入 | 缓存命中 | 输出 |
|---|---|---|---|
| deepseek-flash | 2.0 | 0.04 | 8.0 |
| deepseek-v4-pro | 9.0 | 0.30 | 27.0 |
| qwen4-max | 10.0 | 2.0 | 30.0 |
| kimi-k3.1-pro | 10.0 | 2.0 | 30.0 |
| glm-5.4 | 10.0 | 2.0 | 30.0 |

未知模型回落到 qwen4-max 的价（保守）。历史 run 的 `summary.json` 里 `cost` 是当时的口径，
用 `python3 tests/ctf/scripts/recompute_cost.py` 可按当前价目重算。

---

## 6. 已知限制

- `report` 只能从 summary 重建精简版；完整 writeup 在跑的时候已经生成
- `resume` 需要 `workspace/` 还在（run 目录被清过就续不了）
- `probe` 每次约 8 个请求，按供应商计费（单次几分钱）
