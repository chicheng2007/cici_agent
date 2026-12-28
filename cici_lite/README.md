# Cici Lite

**当前版本 v0.2.0 · 独立版本线 `lite-vX.Y.Z`**

极简单工具 Agent：只有 `bash`，支持长交互式多轮对话、自动上下文压缩、软中断与 JSONL 续聊。默认是纯标准库 REPL，`--tui` 可切换到单文件 Textual 界面。

内核派生自 [`core/Cici-core-v2.0.0`](../core/Cici-core-v2.0.0/)（MIT），源码拷贝后自包含；不导入 `ctf/`、`core/`、`cici/` 或 `cici_agentui/`。

## 边界

- **不是沙箱**：`bash` 以当前宿主用户权限执行，`cwd=workspace`。命令可读写工作区外路径；Lite 没有文件路径限制、deny 名单、审批或容器隔离。
- 只有 `bash` 一个工具；`ls`、`cat`、`sed`、重定向写文件等都在命令里完成，没有 `read` / `edit` / `write` / `list_dir`。
- 多轮状态由 `Chat` 显式维护，每轮携带历史续跑；不使用 v2 `runtime/`、SQLite、SessionStore、供应商注册表或 AgentUI 协议。
- 子进程使用环境变量白名单，默认不向命令传递 `CICI_*`、API key、token 等敏感值。

## 安装与配置

需要 Python ≥ 3.10。**精简安装默认不含本目录**（精简 = `ctf` + `cici_agentui` + `scripts`）；装上它：

```bash
# 单行安装时选上：--with cici_lite（Windows -With cici_lite；交互编号菜单选 [1]）
git sparse-checkout add cici_lite      # 已 clone 的精简仓库
```

REPL 和模型客户端只用 Python 标准库。可选 TUI：

```bash
python3 -m pip install textual
```

模型只从环境变量读取，不读取 `.env`：

| 变量 | 含义 | 默认值 |
|---|---|---|
| `CICI_BASE_URL` | OpenAI 兼容端点 | `https://api.deepseek.com` |
| `CICI_API_KEY` | API key，优先 | 无 |
| `DEEPSEEK_API_KEY` | API key 备选 | 无 |
| `CICI_MODEL` | 模型名 | `deepseek-flash` |

两个 key 都未设置时，CLI 给出一句提示并返回退出码 `2`。

## 快速开始

以下命令在仓库根执行：

```bash
# 长对话 REPL；默认记录到 runs/lite-<YYYYmmdd-HHMMSS>.jsonl
python3 -m cici_lite --workdir .

# 指定每轮预算
python3 -m cici_lite --model deepseek-flash --steps 60 --cost 2 --seconds 600

# 只跑一句话后退出
python3 -m cici_lite "列出目录并统计 Python 文件数量"

# 从已有 JSONL 接着聊，新事件继续追加到该文件
python3 -m cici_lite --continue runs/lite-20261228-101500.jsonl

# 可选 Textual TUI；未安装时提示 pip install textual 并返回 2
python3 -m cici_lite --tui

# Windows 启动脚本：powershell -ExecutionPolicy Bypass -File scripts\start-lite.ps1（-Tui 走 Textual）

# JSONL over stdio（给 cici_hub 当子进程驱动：stdin user/cancel/budget/exit，stdout 事件行）
python3 -m cici_lite --jsonl --workdir . --transcript runs/lite-hub.jsonl
```

REPL 提示符为 `你> `，支持 readline 上翻历史。事件行显示 `⚙ bash <命令>`，助手正文直接输出，实际压缩时显示 `· 已压缩上下文`，回合末尾显示步数、成本与上下文条数。

### 斜杠命令与中断

| 操作 | 行为 |
|---|---|
| `/help` | 显示命令 |
| `/new` | 清空当前多轮历史，并新开一个 transcript 文件 |
| `/exit`、`/quit` | 关闭记录并退出 |
| REPL 第一次 `Ctrl+C` | `kernel.request_stop()` 软停当前回合；当前步收尾、历史落盘后回到提示符 |
| 同轮第二次 `Ctrl+C` | 退出 REPL |
| TUI `Esc` | 软停当前回合 |
| TUI `Ctrl+Q` | 退出 |
| `Ctrl+D` / EOF | 退出 REPL |

退出时打印 transcript 路径。`/new` 之后旧文件保留，新对话写入带新时间后缀的文件。

## CLI 参数

| 参数 | 默认值 | 说明 |
|---|---:|---|
| `task` | 无 | 提供后只跑一轮；省略则进入 REPL |
| `--workdir PATH` | `.` | bash 工作目录 |
| `--model NAME` | 环境变量或 `deepseek-flash` | 模型名 |
| `--steps N` | `60` | 每轮模型步数预算 |
| `--cost N` | 无 | 每轮成本预算；默认单价为 0 |
| `--seconds N` | 无 | 每轮秒数预算 |
| `--tool-timeout N` | `120` | 单次 bash 默认超时，上限 600 秒 |
| `--compress` | 开 | 自动压缩，阈值 12 units、保留最近 4 units |
| `--no-compress` | — | 关闭自动压缩 |
| `--continue FILE` | 无 | 从 JSONL 恢复历史并继续追加 |
| `--transcript FILE` | `runs/lite-<时间>.jsonl` | 新对话记录路径 |
| `--tui` | 关 | 启动 Textual TUI |

退出码：`0` 正常；`1` 回合失败或一句话任务无答案；`2` 参数错误、缺 key 或 `--tui` 未安装 Textual。

## Python API

```python
from cici_lite import Chat, MockLLM, answer

chat = Chat(
    workspace=".",
    llm=MockLLM([answer("第一句"), answer("记得上一句，这是第二句")]),
    transcript=None,       # 离线示例不落盘
    compress=True,
)
print(chat.ask("你好").answer)
print(chat.ask("接着上一句说").answer)
print(chat.history())      # 深拷贝的多轮消息
chat.close()
```

真实模型只需省略 `llm=...`。`Chat.resume_from(path)` 等价于 CLI 的 `--continue`，`reset()` 对应 `/new`。`steps` / `cost` / `seconds` 都是**每轮**预算。`on_event` 可在构造后重新赋值，TUI 用它接收工作线程事件。

## 目录

```text
cici_lite/
├── __init__.py / __main__.py  API、版本与模块入口
├── cli.py                    参数、REPL、SIGINT 与 --tui 分派
├── chat.py                   多轮历史、续聊、/new、Compressor 装配
├── tui.py                    可选 Textual 单文件界面
├── kernel.py                 v2 主循环（仅调整自包含 import）
├── invariants.py             历史配对与压缩改写护栏
├── parsing.py                宽松 tool_call 解析
├── models.py / events.py     Budget / Task / Result / Event
├── dispatch.py / usage.py    工具分派与 usage 计费
├── compress.py               v2 Compressor
├── llm.py                    OpenAI 兼容客户端、MockLLM、环境配置
├── record.py                 JSONL Recorder、checkpoint、读取重建
├── bash.py                   唯一工具、输出截断、artifact、环境白名单
├── prompt.py                 只含 bash 的 Pi 风格 system prompt
└── tests/                    离线测试
```

bash 输出在内存中达到 2 MB 或超时即杀进程组；长文本保留头 50 KB 与尾 10 KB，完整输出写入 `<workspace>/.cici-artifacts/NNNN-bash.txt`。二进制输出使用 hexdump。

## 测试

```bash
python3 -m pytest cici_lite/tests -q
```

当前 27 条用例，不需要 key 或网络；未安装 Textual 时 TUI 用例跳过。

## 版本与许可

Lite 独立演进，版本号在 `cici_lite/__init__.py`，发布 tag 为 `lite-vX.Y.Z`，不改动 CTF、AgentUI 或 Sandbox 的版本。首个 tag：`lite-v0.1.0`。

派生自 Cici-core v2.0.0，遵循仓库 [MIT License](../LICENSE)。详见 [CHANGELOG](CHANGELOG.md)。
