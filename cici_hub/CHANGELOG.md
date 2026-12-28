# 变更日志

## [0.3.1] - 2026-12-28

**fix：外部会话看不到的根因（旧 daemon 不认 `?external=1`）+ 状态页改浅色 + 老 daemon 自动重启**

- **根因**：`start-hub.ps1` 只探活（`/api/health` 200 就复用旧进程）→ 机器上还挂着老版本 daemon（实测 v0.1.0）在 8787；
  老 daemon 不认 `?external=1`，`/api/sessions?external=1` 只回它自己的会话列表 → 在 ctf TUI 开的新对话在 hub / 控制台一直不显示。
- `GET /api/health` 增 `features: ["jobs","external","notify","lite"]`；新增 `POST /api/shutdown`（让 daemon 退出，升级 / 重启用）与 CLI `shutdown`。
- `scripts/start-hub.ps1`：探活改成读 `/api/health` 的 `version`，和本地 `cici_hub.__version__` 不一致（升级过）→ 停掉旧 pid（`Stop-Process`）再起新 daemon；打印带版本号（`Cici Hub 已就绪：http://127.0.0.1:8787 v0.3.1`）。
- `cici_agentui/hub_tui/` 控制台：顶栏显示 `v<daemon 版本>`；daemon 版本里没有 `external` 能力时明确提示「daemon vX 过旧：看不到外部会话 —— 重启 daemon（cici_hub shutdown，或重跑 start-hub.ps1）」。
- CLI `cici_hub list` **默认带外部会话**（`ext` 标记，`--no-external` 只看 hub 自己管的）。
- `web/index.html` 状态页 / 任务看板从纯黑改成**浅色主题**（`#f7f8fb` 底、白卡片、深色字；表头灰、ok 绿 / bad 红 / warn 琥珀）。

测试：`cici_hub/tests` 40 → 41（+ `test_shutdown_endpoint_stops_daemon`；health 断言 features）；`cici_agentui/hub_tui/tests` 8 → 9（+ 旧 daemon 告警；顶栏版本断言）。

## [0.3.0] - 2026-12-28

**feat：发现外部会话（TUI / CLI 自己起的 ctf、lite 会话也能在 hub 里看到）**

问题：hub 只认自己登记表（registry）里的会话；直接在 ctf TUI / CLI 里开的会话（`cici bridge` 自己起的 `ctf/runs/<tag>`）、
`cici_lite` 的 JSONL 对话，在 hub / 控制台里完全看不到 —— 看起来"hub 检测不到 ctf 会话"。

- 新增 `discover.py`：只读扫描 `ctf/runs`、`cici_lite/runs`（复用 `runs.list_runs`），把不在 registry 里的 tag 当外部会话列出：
  id = `ext:<kind>:<tag>`，带 `external: true`、`kind/tag/challenge/model/steps/cost/ok/reason/files/mtime`；
  状态：ctf 无 summary 且 120s 内还在写 → `running`；有 summary → `done`；其余（含 lite）→ `idle`（或在写 → `running`）。
  `discover.find(kind, tag, known_tags=...)` / `parse_external_id("ext:ctf:tag")`。
- `GET /api/sessions?external=1`（或 `external=true`）：在 registry 会话后面追加外部会话（按更新时间倒序，`limit` 默认 50）；
  不带参数时行为不变（旧客户端 / 单测兼容）。`GET /api/external/<kind>/<tag>`：单条外部会话详情（404 / 400 校验同 runs）。
- `cici_agentui/hub_tui/`（控制台）：`HubClient.list_sessions()` 默认带 `?external=1`，`get_external(kind, tag)`；
  会话表里外部会话状态显示 `ext·running` / `ext·done` / `ext·idle`，顶栏 `会话 N（hub A · 外部 B）`；
  Enter 在外部会话上 → 细节区只读摘要 + 产物文件清单（不能接入聊天）；`d` 拒绝删除（提示"外部会话只读"）。

测试：`cici_hub/tests` 37 → 40（+ `test_discover.py` 2、`test_jobs_api.py::test_external_sessions_in_api` 1）；
`cici_agentui/hub_tui/tests` 7 → 8（+ 外部会话只读：`ext·done` 状态 / Enter 详情 / `d` 不删）。

## [0.2.0] - 2026-12-28

**feat：让 hub 干 TUI 干不了的事 —— 批量任务队列、lite 接入、治理、通知、聚合统计、多端 attach、任务看板**

1. **批量任务队列 `jobs.py`** —— `POST /api/jobs` / `python -m cici_hub batch misc1,misc2,web1 --parallel 2 --wait`：
   items（`challenge` / `prompt`，支持 `--file tasks.json`）+ 默认参数（kind/model/workspace/tools/steps/cost/seconds/multi）；调度线程按 `parallel` 与全局 `max_sessions` 起停会话（每项一个 adapter 子进程）；从会话事件里抓 `finished`（`answer/flag`、`reason`、`steps`、`cost`、`usage`）或 `fatal`，收结果后关会话腾槽位；单项状态 `queued/running/done/failed/error/cancelled`，任务状态 `queued/running/done/partial/error/cancelled`；事件 `job`/`item` 支持 SSE（`GET /api/jobs/<id>/events?since=N`）；落盘 `state/jobs/<id>.json`（原子写），daemon 重启后 running 项回退 queued 续跑（`resume`）。HTTP：`GET/POST /api/jobs`、`GET/DELETE /api/jobs/<id>`、`POST /api/jobs/<id>/cancel`；CLI：`batch`（`--challenges` / 位置参数 / `--file` / `--parallel` / `--wait` / `--json`）、`jobs`、`job <id> [--watch]`、`job-cancel`、`job-rm`。
2. **`cici_lite` 真正接入** —— `cici_lite v0.2.0` 新增 `--jsonl`（stdin `user/cancel/budget/exit`，stdout `ready` / 内核事件 / `finished` / `fatal`）；`adapters/lite.py` 从只读占位升级为子进程驱动（`python -m cici_lite --jsonl --workdir … --transcript cici_lite/runs/<tag>.jsonl`，cwd=仓库根），与 `BridgeAdapter` 同名语义方法；`POST /api/sessions` 与 jobs 都支持 `kind=lite`。
3. **治理** —— `serve --max-sessions N`（超过拒绝新建，429；jobs 也受它限制）、`--idle-kill SEC`（空闲过久自动收）、`--session-timeout SEC`（总时长到点先 `cancel` 再 `exit`）、`--prune-dead`（启动清死会话）；`HubHTTPServer.reap_once()` 每 0.5s：进程自己退了但没发 process-exit 也会标 `dead` 并通知；已死会话残留进程会被 kill。
4. **通知 `notify.py`** —— `--notify-cmd "cmd …"`（payload JSON 走 stdin，另带环境变量 `CICI_HUB_EVENT` / `CICI_HUB_PAYLOAD`）/ `--notify-webhook URL`（POST JSON）；事件：`answer`（出答案 / 成功，每会话一次）、`session_end`（进程退出 / 被收，每会话一次）、`job_done`（任务结束，含逐项结果）。异步线程 + 吞异常，绝不拖慢 hub；`Notifier.sent()` 留最近 50 条（未配置时只记录不发送）。
5. **聚合统计 v2 `runs.stats(kind=None, by=None)`** —— 覆盖三类产物：`runs`/`ok`/`ok_rate`/`total_cost`/`steps_total`（ctf 口径，向后兼容）、`runs_total`、`by_kind`（ctf/lite/sandbox）、`by_model`、`by_challenge`、`by_day`；`GET /api/stats?kind=&by=`、`stats --kind --by`。
6. **多端 attach / 只读旁听** —— SSE 订阅本就广播（`to_dict()` 新增 `subscribers` 计数）；新增 `attach <id>`（= `logs` 别名）、`rm <id>`（= `stop` 别名）。
   独立 **hub 控制台 TUI** `cici_agentui/hub_tui/`（新目录，**agentui 本体一行不改**）：`HubClient`（自己的 urllib HTTP 客户端）+ `HubConsoleApp`（左：会话表，右：批量任务表，下：细节区；`n` 新会话、`b` 批量跑题、Enter 接入聊天 / 看逐项、`c` 取消任务、`d` 删会话、`r` 刷新、`q` 退出）；接入聊天复用 agentui 现有 `--adapter hub --session <id>`（`HubBackend`），退出聊天回控制台。入口 `python -m hub_tui`（cwd=`cici_agentui/`），Windows 用 `scripts/start-hub.ps1`。
7. **状态页升级成任务看板** —— `web/index.html`：vanilla JS 每 2s 拉 `/api/health` `/api/jobs`（逐项详情 + cancel 按钮）`/api/sessions` `/api/stats`，token 存 localStorage。
8. **`POST /api/sessions` 增强** —— `kind` 支持 `ctf` / `lite`；新增 `task`（ctf 传 `--task`；lite 建完立刻发 user 消息）与 `ctf:true`（bridge 开会话时直接切 CTF 模式）；`max_sessions` 达上限 429。

测试：`cici_hub/tests` 15 → 37（+ `test_jobs.py` 9、`test_lite_adapter.py` 2、`test_notify.py` 3、`test_governance.py` 5、`test_jobs_api.py` 3 含 stats v2；`test_api.py` 改为 lite 可建会话、未知 kind 400）；`cici_agentui/hub_tui/tests` 7 条（控制台离线：解析 / 客户端 / 列表 / 批量 + 新建 / 接入 + 细节 + 取消 + 删会话 / 掉线 / agentui 未被改动）。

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
