# Cici Lite 变更日志

## [0.2.0] - 2026-12-28

**feat：`--jsonl` 协议（给 `cici_hub` 当被管子进程）**

- 新增 `cici_lite/jsonl.py`：`run_jsonl(chat, stdin, stdout)` —— stdin 每行 JSON 命令（`{"type":"user","text":"…"}` / `{"type":"cancel"}` / `{"type":"budget","steps","cost","seconds"}` / `{"type":"exit"}` 或 EOF）；stdout 每行 JSON 事件（`ready` / `user` 回显 / 内核事件（`tool_start` `assistant` `tool_end` …，data 带 `step`）/ 每轮结束 `finished`（`reason` `answer` `steps` `cost` `usage`）/ `fatal`（本轮异常不退出））。坏行、非对象、未知 type 直接忽略；`cancel` 调 `kernel.request_stop()` 软停（下一条命令照常处理）。
- CLI 增 `--jsonl`：进 JSONL 模式（不打印人类可读输出，退出时也不打印 transcript 提示，避免污染协议流）；`cici_hub` 的 `LiteAdapter` 用 `python -m cici_lite --jsonl --workdir … --model … --transcript cici_lite/runs/<tag>.jsonl` 驱动，hub 能像管 ctf bridge 一样管 lite 会话（批量任务也可 `kind=lite`）。
- 测试 27 → 30（`tests/test_jsonl.py` 3 条：ready + 两轮 finished + budget；fatal 不杀循环；坏行/未知/取消忽略）。

## [0.2.0] - 2026-12-28

**feat：`--jsonl` 协议（给 `cici_hub` 当被管子进程）**

- 新增 `cici_lite/jsonl.py`：`run_jsonl(chat, stdin, stdout)` —— stdin 每行 JSON 命令（`{"type":"user","text":"…"}` / `{"type":"cancel"}` / `{"type":"budget","steps","cost","seconds"}` / `{"type":"exit"}` 或 EOF）；stdout 每行 JSON 事件（`ready` / `user` 回显 / 内核事件（`tool_start` `assistant` `tool_end` …，data 带 `step`）/ 每轮结束 `finished`（`reason` `answer` `steps` `cost` `usage`）/ `fatal`（本轮异常不退出））。坏行、非对象、未知 type 直接忽略；`cancel` 调 `kernel.request_stop()` 软停（下一条命令照常处理）。
- CLI 增 `--jsonl`：进 JSONL 模式（不打印人类可读输出，退出时也不打印 transcript 提示，避免污染协议流）；`cici_hub` 的 `LiteAdapter` 用 `python -m cici_lite --jsonl --workdir … --model … --transcript cici_lite/runs/<tag>.jsonl` 驱动，hub 能像管 ctf bridge 一样管 lite 会话（批量任务也可 `kind=lite`）。
- 测试 27 → 30（`tests/test_jsonl.py` 3 条：ready + 两轮 finished + budget；fatal 不杀循环；坏行/未知/取消忽略）。

## [0.1.0] - 2026-12-28

- 新建独立 `cici_lite/` 版本线：自包含 v2.0.0 派生内核，只挂 `bash` 一个工具，不依赖 CTF、core 或 AgentUI。
- 新增 `Chat` 长对话状态：`Task(history=...)` 多轮续跑、默认自动压缩（12 units / keep 4）、JSONL transcript、`--continue` 与 `/new`。
- 新增标准库 REPL 与可选单文件 Textual TUI；REPL `Ctrl+C`、TUI `Esc` 调用 `request_stop()` 软停当前回合。
- 合并 shell/output/env/artifacts：宿主工作区执行、环境白名单、超时及 2 MB 输出杀进程组、头 50 KB + 尾 10 KB、hexdump 与 artifact 落盘。
- 新增 27 条离线测试（无 Textual 时 TUI 测试跳过）。
