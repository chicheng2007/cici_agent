# Cici Lite 变更日志

## [0.1.0] - 2026-12-28

- 新建独立 `cici_lite/` 版本线：自包含 v2.0.0 派生内核，只挂 `bash` 一个工具，不依赖 CTF、core 或 AgentUI。
- 新增 `Chat` 长对话状态：`Task(history=...)` 多轮续跑、默认自动压缩（12 units / keep 4）、JSONL transcript、`--continue` 与 `/new`。
- 新增标准库 REPL 与可选单文件 Textual TUI；REPL `Ctrl+C`、TUI `Esc` 调用 `request_stop()` 软停当前回合。
- 合并 shell/output/env/artifacts：宿主工作区执行、环境白名单、超时及 2 MB 输出杀进程组、头 50 KB + 尾 10 KB、hexdump 与 artifact 落盘。
- 新增 27 条离线测试（无 Textual 时 TUI 测试跳过）。
