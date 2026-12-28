# 变更日志

## [0.1.0] - 2026-12-28

- 新建 Cici 控制面 `cici_hub/`（独立版本线 `hub-v0.1.0`）：常驻本地 daemon，登记 / 启停被管理的
  agent 会话子进程、SSE 事件总线、只读扫描所有 Cici 产物（`ctf/runs`、`cici_lite/runs`、
  `cici_sandbox/output`）并聚合统计。
- `registry.py`：`HubSession` 对象 + 全局 `Registry`；事件 seq 单调、500 条环形缓冲、
  `subscribe(since)` 先补发再实时、状态机（`user`→busy、`awaiting_input`/`done`/`finished`→idle、
  进程退出→dead）、`state/sessions.json` 持久化。
- `adapters/bridge.py`：驱动 `python -m cici bridge …` 子进程，读线程把原始 JSON 行发布到事件总线，
  线程安全写 stdin（`user` / `cancel` / `budget` / `model` / `tools` / `setting` / `multi` /
  `resume` / `mcp` / `team` / `ctf` / `exit`）。`adapters/lite.py` v0.1 只读占位。
- `server.py`：ThreadingHTTPServer 提供 `/api/health`、会话 CRUD 与全部 bridge 语义端点、
  `/api/sessions/<id>/events` SSE（`since` 补发 + 15s ping）、`/api/runs*` 白名单只读扫描、
  `/api/stats`；`/` 极简状态页。默认 `127.0.0.1:8787`；非回环 host 无 token 拒绝启动；
  token 启用时 `/api/*` 校验 Bearer（SSE 允许 `?token=`）；`../` 与绝对路径一律 404。
- `cli.py`：`serve | list | new | send | interrupt | logs | runs | stats | stop | health | open`。
- `cici_agentui/` v0.29.0：新增 `adapters/hub.py`（`HubBackend`，`--adapter hub`），复用
  `cici_bridge.translate_line` 翻译 SSE 事件，HTTP 转发全部命令，SSE 断开按 `since` 重连；
  `__main__.py` 新增 `--hub` / `--hub-token` / `--session` / `--workspace` / `--hub-kind`。
- 测试：`cici_hub/tests` 15 条（registry / runs / api / bridge adapter / 隔离性），
  `cici_agentui/tests` 172 → 177（`test_hub_adapter.py` 5 条）。
