# Cici

本地运行的 CTF 解题 agent。给它一个题目目录，它自己看文件、跑命令、写脚本、拿 flag。

**当前版本 v0.10.0**（内核 core 1.0.0，支持交互式对话 + MCP 接线；详见 `docs/ctf/CHANGELOG.md`）。

---

## 快速开始

```bash
pip install -r requirements.txt
cp .env.example .env            # 填 DEEPSEEK_API_KEY（或 QWEN_API_KEY），见下节「API key 设置」

# 一次性任务：跑到判据满足或预算耗尽
python3 -m cici run challenges/misc5 --hint A

# 交互式对话：模型答完等你下一句
python3 -m cici chat --workdir /tmp/work
```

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
- `CICI_REPLAY_REASONING=0`：关掉推理回放（默认开：对齐 Pi 让模型接着想；本次实测 reasoning 37.9k→19.4k、缓存 96.4%；v0.28.2 的默认关是在输出太小/前缀不稳前提下测的）。
- `CICI_STREAM=0`：关回非流式（默认 SSE 流式）；`CICI_STREAM_IDLE_TIMEOUT`：流空闲判死秒数（默认 120）。
- 真实环境变量优先于 `.env`：`DEEPSEEK_API_KEY=sk-... python3 -m cici run challenges/misc1 --hint A` 也认。
- 验证：`python3 -m cici probe deepseek`（真发一个小请求）；不花钱先看计划用 `--dry`。
- 常见报错：
  - `模型 X 走 Y，但缺 key（.env 里加 …_API_KEY）` → 对应变量没填 / 不在 `ctf/.env`
  - `HTTP 401` → key 不对；**手动填了 `CICI_API_KEY` 时它会顶掉 `DEEPSEEK_API_KEY`**（`.env.example` 里已默认注释掉）

---

## 命令

| 命令 | 作用 |
|---|---|
| `run` | 跑一个 challenge（A/B/C 三档 hint、`--model`、`--repeats`、`--no-escape`、`--stagnation`） |
| `chat` | 交互式对话（模型答完停下，等你说下一句；`/exit` 结束） |
| `bridge` | JSONL over stdio —— 给桌面端用的桥 |
| `batch` | 扫目录跑所有 challenge |
| `compare` | 对比若干 run 的指标 |
| `report` | 从 transcript 重建 writeup |
| `resume` | 从 checkpoint 断点续跑 |
| `bench` | 回归基准：对比基线（`--baseline` 指定；默认 `profile/bench_baseline.json`） |
| `probe` | 探测供应商 API（usage 字段 / tool_calls / 跨模型） |

---

## 目录

```
ctf/
├── cici/                    agent 本体（40 个 .py）
│   ├── core/                内核：循环、预算、事件、记录、压缩、停滞、脱困、交互
│   ├── tools/               工具：exec（基础）；files / py / elf_evidence / disasm / http / get_hint / PTY 按需
│   ├── drivers/             CTF 驱动：flag 判据（含 sha256）、system prompt、writeup、脱困策略
│   └── cli/                 9 个命令
├── challenges/              11 道示例题（misc1 – misc11，含 challenge.yaml）
├── skills/                  技能（markdown，agent 自己判断用不用）
├── .env.example             供应商 / 模型 / key 配置样本
└── requirements.txt
```

---

## 题目（11 道）

`challenges/misc1` – `challenges/misc11`。每道题一个目录：
`challenge.yaml`（题干 / 提示 / flag 判据）+ `README.md` + 附件。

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

---

## 相关项目

- `../core/` —— Python 内核（v1.7.1）完整版：源码 + 历史版本 + 补丁 + 文档
- `../forensics-kit/` —— 取证版 Cici 的工程包（MCP 工具层 + 提示词层）
- `../tests/` —— ctf 的测试工具（262 + 373 用例、fuzz、脚本、bench 基线）
- `../docs/` —— 工程文档（KERNEL / TOOLS / CLI / CHANGELOG / 观察 / 报告 / 审核）

License: MIT，见仓库根 [LICENSE](../LICENSE)。
