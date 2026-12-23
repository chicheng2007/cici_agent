# Cici — CTF Agent 方案

> ⚠ 历史文档（v0.6.0 时点），现状见 README / CHANGELOG

> 记录时间：2026-12-08
> 状态：方案讨论稿 + 内核已落地（工具层未写）
> 定位：本地 CLI 运行的 CTF 解题 agent，模型全部使用国产大模型官方 API

---

## 1. 定位与范围

**做什么**：给一个题目（描述 / 附件路径 / 靶机地址），agent 在本地多步循环，调用 shell、持久会话、Python 解释器、HTTP，直到拿到 flag，并自动产出 writeup。

**v1 不做**：多 agent 并发、图形界面、在线题库对接、自动扫靶场、远程部署。

**运行方式**：`python -m cici "题目/路径/URL" [--mode web|pwn|rev|crypto|misc|auto]`

---

## 2. 事实基线（已联网核查，2026-12 官方文档）

### 2.1 官方端点

| provider | base_url | 主力模型名 | 上下文 | 输出 | Tool Calls | 思考开关 |
|---|---|---|---|---|---|---|
| DeepSeek | `https://api.deepseek.com` | `deepseek-flash`（V4.1-Flash-1017）/ `deepseek-v4-pro`（V4-Pro-0813） | 1M | 384K | 支持 | `thinking:{"type":"enabled"}` + `reasoning_effort`，**默认开启思考** |
| 智谱 | `https://open.bigmodel.cn/api/paas/v4` | `glm-5.4` | 1M | 128K | 支持 | `thinking.type` 仅支持 `enabled`；建议 `thinking.clear_thinking:false`；流式配 `tool_stream:true` |
| Kimi | `https://api.moonshot.cn/v1` | `kimi-k3.1-pro` / `kimi-k3.1-pro-highspeed` | 1M | — | 支持 | 模型名区分 |
| Qwen | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen4-max` | — | — | 支持 | `enable_thinking` |
| MiniMax | `https://api.minimaxi.com/v1` / `https://api.minimax.chat/v1`（两者均在线，未鉴权返回 401） | `MiniMax-M4` | — | — | 支持 | 待 probe |
| 百炼聚合 | `https://dashscope.aliyuncs.com/compatible-mode/v1` | 上表多家同名模型，带前缀（如 `MiniMax/MiniMax-M4`、`ZHIPU/GLM-5.4`） | 同源 | 同源 | 支持 | 各家字段透传 |

国际站：`https://dashscope-intl.aliyuncs.com/compatible-mode/v1`。

### 2.2 DeepSeek 价格（元 / 百万 token，闲时 / 高峰）

| 模型 | 输入·缓存命中 | 输入·未命中 | 输出 | 并发 |
|---|---|---|---|---|
| `deepseek-flash` | 0.02 / 0.04 | 1 / 2 | 4 / 8 | 2500 |
| `deepseek-v4-pro` | 0.15 / 0.30 | 4.5 / 9.0 | 13.5 / 27.0 | 500 |

高峰 = 北京时间周一至周五 9:00-12:00、14:00-18:00（不含法定节假日）。
**缓存命中比未命中便宜约 50 倍** —— 这是成本设计的核心依据。

### 2.3 接入决策

**聚合优先、直连兜底**：默认走阿里云百炼 `compatible-mode/v1`，一个 key 覆盖 qwen4-max / kimi-k3.1-pro / glm-5.4 / MiniMax-M4 / deepseek-v4-pro，方便按题型换模型、统一计费（实测只用 qwen4-max / deepseek 两家，glm 已弃用）；直连保留为配置项（限速更宽、独占功能、价格更低时切）。

---

## 3. 架构

```
CLI (python -m cici "任务" --mode X)
  └── Agent 循环 (max_steps=40, flag 命中即停)
        ├── LLMClient          OpenAI 兼容，宽松解析，丢弃 reasoning
        ├── 工具层             exec / session / py / fs / http / flag
        ├── 沙箱与策略         cwd 锁定、超时、危险命令确认档
        └── 运行目录           runs/<题名>/{transcript.jsonl, artifacts/, writeup.md}
```

### 3.1 Agent 循环

```
messages = [system(mode), user(task)]
for step in 1..MAX_STEPS:
    msg = llm.chat(messages, tools)
    messages.append(msg)                      # 只 append，绝不重排
    if not msg.tool_calls: return msg.content
    for call in msg.tool_calls:               # 串行执行，国模并行调用不稳
        text, done = dispatch(call)
        messages.append(tool_result(call.id, text))
        if done: return text
```

**工具异常不终止**：转成字符串回填给模型自我修正。这是效果差别最大的一个设计。

### 3.2 客户端要点

- 五家/聚合统一 `/v1/chat/completions`，只差 `extra_body`（thinking 开关字段名各异）
- `arguments` 宽松解析：剥 ``` 包裹 → JSON 修复 → 失败回填原文重来
- 文本伪调用兜底：`<tool_call>` / `Action:` 正则解析，避免整轮空转
- **`reasoning_content` 一律丢弃**，不回灌上下文
- 模型名不硬编码，全在 `.env`

---

## 4. 工具集 v1（控制在 6 个以内，国模在 8+ 时开始选错）

| 工具 | 说明 |
|---|---|
| `exec(command, timeout)` | 一次性 shell，cwd 锁在运行目录，捕获 stdout/stderr/exit |
| `session(new/read/write/kill, name)` | 持久 PTY 会话，pwn 交互、nc 连接必需 |
| `py(code)` | 常驻 Python 解释器，全局命名空间保留对象（pwntools `remote()`、z3 solver） |
| `fs(read/write/ls/grep/edit)` | 文件操作，`edit` 精确替换，大文件不重写 |
| `http(method,url,headers,body)` | web 题手工打点，保留 cookie |
| `flag(submit)` | 命中 `flag{...}` 即停并写 writeup |

**v2 再加**：`spawn_subagent`、MCP 客户端（可直接接现有 mcp__* 服务）、字典爆破、常见工具封装（checksec / one_gadget / ROPgadget）。

---

## 5. 上下文与成本策略（硬约束）

1. **输出截断 + 落盘**：工具输出超 8KB 截断，全量存 `artifacts/`，返回里带路径。`binwalk` / `tcpdump` / `sqlmap` 一次几 MB，不截断 agent 活不过三步。
2. **前缀缓存必须吃到**：system prompt 与工具 schema 字节级稳定；历史只 append；不在开头插内容。40 步循环下这一条决定成本差一个数量级。
3. **thinking 分阶段**：解题推理（crypto/rev）开；爆破、批量探测、格式转换关。
4. **单步只做一件事**：prompt 要求"先看再打"，禁止一次生成大段脚本 —— 国模长脚本出错率显著更高。
5. **reasoning 不落历史**，只落 JSONL 供回放。

估算：单题 40 步 × 平均 30K 输入 ≈ 1.2M token，`deepseek-flash` 约 1~2 元/题，`deepseek-v4-pro` 约 5~11 元/题。

---

## 6. 模型路由

- **默认 `deepseek-flash`**（成本优先）：真实价目 2 / 0.04 / 8 元每百万 token，
  实测 0.008~0.081 元/题，最便宜且表现稳定
- **`qwen4-max` 用于难题**（步数优先）：单价 10 / 2 / 30，贵约 5 倍，
  但 misc3 里 7 步解出（deepseek 14 步）——**赢在步数、输在单价**
- **不使用 glm**（2026-12-08 决定）：misc1/2 与 deepseek 持平但慢 3~4 倍、贵 2 倍；
  misc3 唯一一次 25 步耗尽，思考 token 是 qwen 的 9 倍、全花在格式细节上
- 历史数据保留在 `runs/glm-*` 与 `docs/observations/01–03`，不再新增

| 题型 | 首选 | 理由 |
|---|---|---|
| 通用 / web / pwn 脚本 | `deepseek-flash` | 便宜、tool 调用稳、1M 上下文 |
| crypto / 复杂逻辑 | `deepseek-v4-pro` 或 `qwen4-max` | 推理强 |
| rev / misc 大二进制、巨日志 | `kimi-k3.1-pro` | 1M 上下文，长文理解 |
| 爆破类高频低智力步 | `deepseek-flash` | 便宜；qwen 7 步更快但贵 2.8 倍 |

---

## 7. 目录结构（模块化）

```
Cici/
├── PLAN.md                 # 产品方案
├── KERNEL.md               # 内核技术契约
├── TOOLS.md                # 工具层设计
├── REPORT.md               # 项目报告
├── CHANGELOG.md / VERSIONING.md
├── .env.example            # 五家 + 百炼，key 全部 TOKEN 占位
├── cici/
│   ├── __init__.py         # 便利导出 + __version__
│   ├── demo.py             # 兼容入口（转 cici.core.demo）
│   ├── core/               # 【已实现】内核：循环 / 模型 / 记录 / 事件
│   │   ├── kernel.py
│   │   ├── llm.py
│   │   ├── record.py
│   │   ├── events.py
│   │   └── demo.py
│   ├── tools/              # 【下一步】工具层：exec / read / write / list
│   ├── cli/                # 命令行入口：run / resume / probe
│   └── drivers/            # 场景驱动：CTF 的 flag 判据、writeup
├── tests/
│   └── core/               # 内核的 89 条测试
├── scripts/                # probe.py / backup.sh / backup_core.sh
├── profile/                # 真实模型实测数据
└── docs/reviews/           # 外部评审原文 + 索引
```

分层原则：

1. **core 不知道 tools**——内核只吃 `dispatch(name, args) -> str`
2. **tools 不知道 core**——工具层只产出 `(specs, dispatch)`
3. **drivers 组装两者**——CTF 的 flag 判据、题型 prompt、writeup 都在这里
4. **cli 只做参数解析与展示**
5. 顶层 `cici/__init__.py` 只做便利导出，不写逻辑

---

## 8. 里程碑

| 阶段 | 内容 | 验收 |
|---|---|---|
| M0 | `probe.py`：五家各打 2 个请求（普通 + 带 tool），输出实测表（tool_calls / parallel / tool_choice / reasoning 字段 / 首 token 延迟 / 实测 ctx） | 表能填满，事实不留猜测 |
| **M1a 内核 v0.1.0**（已完成 2026-12-08） | `cici/core/kernel.py` 单循环 + 事件 + 预算 + JSONL + resume；`llm.py` 五家客户端与宽松解析 | 21 个离线测试全绿 |
| **M1a' 内核 v0.2.0**（已完成 2026-12-08） | 评审修正：判据只看新增消息、判据先于预算、文本伪调用护栏、孤儿 tool_call 自愈、JSONL v1（run_id/seq/epoch）、计费拆缓存单价、before_call 契约 | 39 个离线测试全绿 |
| **M1a'' 内核 v0.3.0**（已完成 2026-12-08） | 复审修正：计费盲区止损、before_call 内容身份判据、compacted/healed 落盘、resume 自动播种、usage clamp | 49 个离线测试全绿 |
| M1b | 工具层：`exec`/`fs` + 截断落盘 | 真模型做一道 misc |
| M2 | `session`(PTY) + `py` 常驻解释器 | 能做一道 pwn |
| M3 | mode 分档 prompt + flag 自动捕获 + writeup 生成 + 模型路由 | 出完整 writeup |
| M4 | `http` 工具、爆破、工具封装、MCP 接入 | 渗透类题型可用 |

### 内核已实现的不变量（有测试覆盖）

1. 每个 `tool_call` 必有配对 `tool` 消息（id 一致）
2. 历史只追加，前缀不被改写
3. `reasoning_content` 不进历史
4. 任意时刻 messages 可序列化 → `resume(path)` 续跑
5. 预算单点计数（步数 / token / 秒 / 元）
6. 异常不逃逸：工具异常回填，模型异常退避重试
7. 参数非法 JSON 时**不执行工具**，回填提示让模型重来
8. 文本伪调用（`<tool_call>` / `{"name":..,"arguments":..}` / `Action:`）只在「整条纯调用体 + 工具名在名单内」时生效
9. 成功判据只收到本次 run 新增的消息（题面里的 flag 示例不会假赢）
10. 判据先于预算早退（赢在超支那一步记 success）
11. 退出路径统一补齐孤儿 `tool_call`（resume 不 400）
12. 计费区分缓存命中单价（DeepSeek 差 50×，不分会误触预算）
13. 缺 usage 时按估算计费、连续盲区止损（记 0 = 低估 = 预算被静默击穿）
14. 压缩只能删整单元或末尾追加，原地改字节一律拒收（缓存前缀不许悄悄变）

---

## 9. 待定 / 待办

- [ ] 确认手上有哪家的 key：百炼聚合（一个够用）还是某家官方直连
- [ ] 第一道验收题（`TARGET`）：题目 / 附件 / 靶机地址
- [ ] `probe.py` 实测补齐 MiniMax M4、Qwen4-max 的 thinking 字段与上下文长度
- [ ] 危险命令是否需人工确认（v1 全自动，cwd 锁定；v2 加确认档）

---

## 10. 环境注意事项（踩过的坑，别再踩）

1. **两个文件系统**：`write` 工具走 Windows 路径（`D:/piwork/...` 或相对路径），`bash` 是 WSL（`/mnt/d/piwork/...`）。写 `D:/...` 会被当成相对路径，落到 `D:/piwork/D:/...` 下。**统一用相对路径**，或 write 用 `D:/` 前缀时确认在写 Windows 侧。
2. **bash 里的 `$VAR` 被外层提前展开**：`for u in a b; do echo $u; done` 输出空。写脚本要转义成 `\$u`，或改用 write 工具写文件再执行。
3. **CTF 工具链在 WSL 侧**：gdb / pwntools / nc / sqlmap 只有 Linux 有，跨 `/mnt` 调用 Windows 侧工具会慢且权限异常。agent 就跑在 WSL。
4. `python3 --version` = 3.14，Node 20 可用，git 2.34。
