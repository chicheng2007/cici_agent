# Cici Hub

**当前版本 v0.3.1** · [变更日志](CHANGELOG.md) · [返回仓库](../README.md)

`cici_hub` 是 Cici 的**控制面**：一个常驻本地 daemon，负责登记 / 启停被管理的 agent 会话子进程
（`ctf bridge` 与 `cici_lite --jsonl`）、维护 SSE 事件总线、**批量任务队列（jobs）**、只读扫描所有
Cici 产物（`ctf/runs`、`cici_lite/runs`、`cici_sandbox/output`）并聚合统计、治理（并发上限 / 空闲回收 /
超时 / 清死会话）与通知（webhook / 自定义命令）。

> 和直接开 TUI 的区别：TUI 是单会话界面，hub 是**后台队列 + 多会话 + 聚合视图**——放着批量跑题、
> 关掉 TUI 会话照跑、多端同时看同一个会话、脚本/curl 全都能驱动。

表现层直接复用现有 `cici_agentui`（`--adapter hub`）：TUI 的 app / menus / protocol / 命令一行不改，
新增一个 `HubBackend` 通过 HTTP + SSE 连 hub。

## 架构

```
┌──────────────────────────┬────────────────────────────────────────────────────┐
│ 表现层 cici_agentui      │  --adapter hub：HubBackend（HTTP 发命令 / SSE 收事件）│
└──────────────────────────┴───────────────────────────┬────────────────────────┘
                                                       │ HTTP + SSE（默认 127.0.0.1:8787）
┌──────────────────────────┬───────────────────────────┴────────────────────────┐
│ 控制面 cici_hub          │ python -m cici_hub serve                           │
│                          │  registry（会话表 / 状态机 / seq 环形缓冲）          │
│                          │  adapters/bridge.py（驱动 `python -m cici bridge`） │
│                          │  runs.py（只读扫描产物 + 统计）                     │
└──────────────────────────┴───────────┬────────────────────────────────────────┘
                                       │ stdin/stdout JSONL
┌──────────────────────────┬───────────┴────────────────────────────────────────┐
│ 被管理的 agent           │ ctf bridge（全协议，首选）；cici_lite v0.2 再接     │
│                          │ cici_sandbox 仅只读扫描 output/                     │
└──────────────────────────┴────────────────────────────────────────────────────┘
```

**关键设计**：hub 的 SSE 事件 = `cici bridge` 的原始 JSON 行（外加 `seq`），所以 agentui 侧直接
`from .cici_bridge import translate_line` 复用现成翻译器，TUI 的 `_route` 原样吃。
状态机：`user` → `busy`；`awaiting_input` / `done` / `finished` → `idle`；进程退出 → `dead`。

不写 Web 控制台（只留一个 `/` 极简状态页给 curl / 手机应急）；浏览器界面留到 hub-v0.2。

## 目录

```
cici_hub/
├── __init__.py          __version__ = "0.1.0"
├── __main__.py          python -m cici_hub → cli.main
├── cli.py               serve | list | new | send | interrupt | logs(attach) | runs | stats | stop(rm) | health | open
│                        | batch | jobs | job | job-cancel | job-rm
├── server.py            ThreadingHTTPServer：/api/* + SSE + /（极简状态页）
├── registry.py          HubSession + Registry（事件序号 / 环形缓冲 500 / 订阅 / 状态机 / 持久化）
├── adapters/
│   ├── __init__.py      make_adapter(kind, …)
│   ├── bridge.py        起 `python -m cici bridge …` 子进程；读线程 → 事件缓冲 + 广播
│   └── lite.py          v0.1 只读（cici_lite/runs）；v0.2 接 `cici_lite --jsonl`
├── runs.py              只读扫描：ctf/runs、cici_lite/runs、cici_sandbox/output + 统计（按 kind/model/挑战/日）
├── jobs.py              批量任务队列：Job / JobItem / JobManager（调度线程、事件、落盘续跑）
├── notify.py            通知：webhook / 自定义命令（answer / session_end / job_done）
├── discover.py          外部会话发现：只读扫描 ctf/runs、cici_lite/runs 里 hub 没起的会话（ext:<kind>:<tag>）
├── discover.py          外部会话发现：只读扫描 ctf/runs、cici_lite/runs 里 hub 没起的会话（ext:<kind>:<tag>）
├── web/index.html       状态页 / 任务看板（浅色主题；vanilla JS，每 2s 刷 health/jobs/sessions/stats）
├── state/               运行期（.gitignore）：sessions.json、hub.log
├── tests/               离线测试 40 条（假 bridge / 假 lite / 假适配器；HTTP 用 port=0）
├── README.md  CHANGELOG.md
└── .gitignore
```

## 快速开始

在**仓库根目录**执行：

```bash
# 1) 起 hub（默认 127.0.0.1:8787；本机可不带 token）
python3 -m cici_hub serve --port 8787
#    带 token（非回环 host 必填；token 不会打印）
python3 -m cici_hub serve --port 8787 --token t0k

# 2) 开 hub 控制台（独立 TUI，在 cici_agentui/hub_tui/）：会话/任务总览 + 批量跑题 + Enter 接入聊天
cd cici_agentui && python3 -m hub_tui --hub http://127.0.0.1:8787 --hub-token t0k
#    Windows 一站式：powershell -ExecutionPolicy Bypass -File scripts\start-hub.ps1
# 或直接用单会话聊天 TUI（agentui --adapter hub，复用现有适配器）
python3 -m agentui --adapter hub --hub http://127.0.0.1:8787 --hub-token t0k --session s1a2b3c4

# 3) 命令行/curl 应急
curl -s -H 'Authorization: Bearer t0k' http://127.0.0.1:8787/api/sessions | python3 -m json.tool
curl -s http://127.0.0.1:8787/api/runs?kind=ctf | head

# 4) 批量跑题（TUI 做不到的活）：并发 2，等结果
python3 -m cici_hub batch misc1,misc2,web1 --parallel 2 --model deepseek-flash --wait
python3 -m cici_hub jobs              # 任务列表
python3 -m cici_hub job <job-id> --watch

# 5) 治理 + 通知（daemon 启动参数）
python3 -m cici_hub serve --max-sessions 4 --idle-kill 1800 --session-timeout 7200 \
    --notify-webhook http://127.0.0.1:9000/hook --prune-dead
```

Windows 启动脚本：`powershell -ExecutionPolicy Bypass -File scripts\start-hub.ps1`（未运行则起 daemon，再以 `--adapter hub` 打开 TUI；`-NoTui` 只起 daemon）。**精简安装默认不含本目录**：`--with cici_hub`（Windows `-With cici_hub`；交互菜单 `[2]`）或 `git sparse-checkout add cici_hub`。

hub 起会话默认 cwd 是仓库的 `ctf/`；`--workspace` 是模板目录，与 bridge 的 `--workdir` 语义一致，
会话实际工作区在 `ctf/runs/<tag>/workspace`。`POST /api/sessions` 缺省 tag 为 `hub-<YYYYmmdd-HHMMSS>`。

## HTTP API

| 方法 路径 | 作用 / 转发到 bridge stdin |
|---|---|
| `GET /api/health` | `{ok, version, pid, sessions, features}`；`features` = `["jobs","external","notify","lite"]`（控制台 / 脚本据此判断 daemon 是否过旧） |
| `POST /api/shutdown` | 让 daemon 退出（升级 / 重启用；CLI `shutdown`） |
| `GET /api/sessions[?external=1]` | 会话列表（按 `updated_at` 倒序）；`external=1` 时追加**外部会话**（TUI / CLI 自己起的 `ctf/runs`、`cici_lite/runs`，id=`ext:<kind>:<tag>`，`external:true`，只读） |
| `GET /api/external/<kind>/<tag>` | 单条外部会话详情（摘要 + 产物文件清单；404 / 400 同 runs） |
| `POST /api/sessions` | `{kind:"ctf"|"lite", workspace:"…", model?, tools?, multi?, steps?, cost?, seconds?, tag?, task?, ctf?}` → 起 bridge / `cici_lite --jsonl`，回 `{id, tag}`；`task` 给 ctf 走 `--task`、给 lite 建完立刻发 user；`ctf:true` 直接切 CTF 模式；超过 `--max-sessions` → 429 |
| `GET /api/sessions/<id>` / `DELETE` | 详情 / 发 `{"type":"exit"}`，等 3s 再 kill，标 `dead` |
| `POST /api/sessions/<id>/messages` | `{text}` → `{"type":"user","text":…}` |
| `POST …/interrupt` | `{"type":"cancel"}` |
| `POST …/budget` | `{"type":"budget", steps?, cost?, seconds?, tokens?}` |
| `POST …/model` | `{"type":"model","name":…}` |
| `POST …/tools` | `{"type":"tools","list":[…]}` |
| `POST …/setting` | `{"type":"setting","key":…,"on":bool}` |
| `POST …/multi` | `{"type":"multi","n":n}` |
| `POST …/resume` | `{"type":"resume","tag":…}` |
| `POST …/mcp` | `{"type":"mcp"}` |
| `POST …/team` | `{"type":"team", action, role?, task?}` |
| `POST …/ctf` | `{"type":"ctf","on":bool}` |
| `GET …/events?since=N` | SSE：`id: <seq>` + `data: <bridge JSON + "seq">`；先补发缓冲再实时；15s `: ping` |
| `GET /api/runs[?kind=ctf\|lite\|sandbox]` | 统一列表：`{kind, tag, mtime, ok, reason, steps, cost, model, challenge, files}` |
| `GET /api/runs/<kind>/<tag>/files` | 白名单文件名列表 |
| `GET /api/runs/<kind>/<tag>/file?name=…&tail=N` | 读白名单文件（`summary.json`、`transcript.jsonl`、`writeup.md`、`multi-*.json`、`team-*.json`、sandbox output 清单）；`../` 与绝对路径一律 404 |
| `GET /api/stats[?kind=ctf\|lite\|sandbox&by=model\|challenge\|day\|kind]` | `{runs, ok, ok_rate, total_cost, steps_total, runs_total, by_kind, by_model, by_challenge, by_day}`（三类产物全量聚合；`runs/ok_rate/total_cost` 是 ctf 口径，向后兼容） |
| `GET /api/jobs` / `POST /api/jobs` | 任务列表（摘要）/ 提交任务：`{items:[{challenge, prompt?, model?, steps?, …}], parallel?, kind?, model?, workspace?, tools?, steps?, cost?, seconds?, multi?}` |
| `GET /api/jobs/<id>` / `DELETE` | 任务详情（含逐项结果）/ 删除已结束任务（未结束 409） |
| `POST /api/jobs/<id>/cancel` | 取消任务（queued → cancelled；running → 收掉会话） |
| `GET /api/jobs/<id>/events?since=N` | 任务 SSE：`job` / `item` 事件（`id: <seq>` + `data: {...,"seq":N}`），任务结束自动收流 |
| `GET /` | 状态页 / **任务看板**：health + jobs（逐项 + cancel）+ sessions + stats，每 2s 刷新 |

## CLI

子命令（hub 地址与 token 用 `--hub` / `--token`，默认 `http://127.0.0.1:8787` 与环境 `CICI_HUB_TOKEN`）：

| 命令 | 说明 |
|---|---|
| `serve [--host 127.0.0.1] [--port 8787] [--token T] [--max-sessions N] [--idle-kill SEC] [--session-timeout SEC] [--notify-cmd CMD] [--notify-webhook URL] [--prune-dead] [--jobs-dir DIR] [--no-resume-jobs]` | 启动 hub daemon（治理 + 通知 + 任务续跑） |
| `health` | `GET /api/health` |
| `list [--json] [--no-external]` | 列出会话（默认连外部会话一起，`ext` 标记；`--no-external` 只看 hub 自己管的） |
| `new [--kind ctf|lite] [--workspace .] [--model M] [--tools a,b] [--multi N] [--steps N] [--cost C] [--seconds S] [--tag TAG]` | 新建会话（起 bridge / lite 子进程） |
| `send <id> <text...>` | 发用户消息 |
| `interrupt <id>` | 软停当前回合 |
| `logs <id> [--since N]` / `attach <id>` | 跟随 SSE 事件（可多端同时接同一个会话） |
| `runs [--kind ctf\|lite\|sandbox]` | 只读扫描产物 |
| `stats [--kind ctf|lite|sandbox] [--by model|challenge|day|kind]` | 聚合统计（所有产物） |
| `stop <id>` / `rm <id>` | 删除/停止会话（先 `exit`，3s 后 kill） |
| `shutdown` | 让 hub daemon 退出（升级 / 重启用） |
| `open` | 打印并打开状态页 / 任务看板 |
| `batch [challenges...] [--challenges a,b] [--file tasks.json] [--parallel 2] [--kind ctf|lite] [--model M] [--workspace W] [--tools a,b] [--steps N] [--cost C] [--seconds S] [--multi N] [--wait] [--json]` | 提交批量任务（`--wait` 等结束，全 ok 返回 0） |
| `jobs [--json]` | 任务列表 |
| `job <id> [--watch] [--json]` | 任务详情（`--watch` 轮询到结束） |
| `job-cancel <id>` / `job-rm <id>` | 取消 / 删除任务 |

## 与 agentui 配合

```bash
python3 -m agentui --adapter hub \
  --hub http://127.0.0.1:8787 --hub-token t0k \
  [--session s1a2b3c4] [--workspace ./work] [--hub-kind ctf]
```

`HubBackend` 的行为：
- **会话解析**：`--session` 指定 → 直接用；否则 `GET /api/sessions` 取第一个 `state != dead` 的会话；
  没有 → `POST /api/sessions` 新建。
- **事件**：后台线程连 `/api/sessions/<id>/events?since=<last>`，逐行 `data: {...}`；
  `translate_line` 翻译成 protocol 规范化事件交给 TUI；断线 1s 后用 `since=<last>` 重连。
- **命令**：`/model`、`/ctf`、`/team`、`/resume`、`/multi`、`/mcp`、`/settings`、`/step`、`esc` 中断等
  全部经 HTTP 打到 hub，由 hub 写进 bridge stdin。
- **退出**：`shutdown()` 只关 SSE 连接，不删会话（会话继续由 hub 持有）。
- **hub 控制台（v0.2）**：`cici_agentui/hub_tui/` 独立目录（**不动 agentui 本体**，也不新增 agentui 命令）——
  `HubClient`（自己的 urllib 客户端）+ `HubConsoleApp`（左会话表 / 右任务表 / 下细节区；`n` 新会话 `ctf [任务]`、
  `b` 批量跑题 `misc1,misc2 --parallel 2`、Enter 接入聊天或看任务逐项、`c` 取消任务、`d` 删会话、`r` 刷新、`q` 退出）。
  选中会话按 Enter 时退出控制台、用 agentui 现有 `--adapter hub --session <id>` 开聊天窗口，退出聊天回控制台。
  会话表同时列出**外部会话**（TUI / CLI 自己开的 ctf、lite：状态 `ext·running` / `ext·done` / `ext·idle`，只读：Enter 看摘要与产物文件，`d` 不能删）。
  会话表同时列出**外部会话**（TUI / CLI 自己开的 ctf、lite：状态 `ext·running` / `ext·done` / `ext·idle`，只读：Enter 看摘要与产物文件，`d` 不能删）。

## 批量任务（jobs）

- 提交：`POST /api/jobs` 或 `cici_hub batch`；每项 = 一道题（`challenge` → 工作区 `ctf/challenges/<name>`）
  或自定 `prompt`；默认参数（kind/model/workspace/tools/steps/cost/seconds/multi）可被单项覆盖。
- 调度：按 `parallel`（1–16，默认 2）与全局 `--max-sessions` 起会话；ctf 项用 `--task` 一次性下发，
  lite 项建好后立刻发 user 消息。
- 收结果：会话事件里出现 `finished`（bridge / lite 都有：`reason` `answer` `steps` `cost` `usage`）→
  `ok` = `reason in (answer, success)` → `done`；`reason` 为 `fatal/error` 或 `fatal` 事件 → `error`；
  其余（如 `budget` / `interrupted`）→ `failed`；收完即 `exit` 关会话腾槽位。
- 状态：单项 `queued/running/done/failed/error/cancelled`；任务 `queued/running/done/partial/error/cancelled`。
- 落盘：`state/jobs/<id>.json`；daemon 重启把 running 回退 queued 继续跑（`--no-resume-jobs` 关）。

## 治理

| 参数 | 作用 |
|---|---|
| `--max-sessions N` | 同时在跑的会话上限；超过 `POST /api/sessions` → 429，jobs 也不再起新会话 |
| `--idle-kill SEC` | `idle`（等用户输入）超过 SEC 秒：发 `exit`、标 `dead`、通知 |
| `--session-timeout SEC` | 会话总时长超过 SEC 秒：先 `cancel` 再 `exit`、标 `dead`、通知 |
| `--prune-dead` | 启动时清掉 `state/sessions.json` 里的已死会话 |

每 0.5s 的 `reap_once()` 还会发现“进程自己退了但没发 process-exit”的会话，标 `dead` 并通知；已死会话残留进程被 kill。

## 通知（notify）

`--notify-cmd "命令 …"`（payload JSON 从 stdin 进，环境变量 `CICI_HUB_EVENT` / `CICI_HUB_PAYLOAD`）
或 `--notify-webhook URL`（POST JSON）。事件：

| 事件 | 何时 | 字段 |
|---|---|---|
| `answer` | 会话出答案 / 成功（每会话一次） | `session, kind, tag, reason, answer, steps, cost` |
| `session_end` | 会话结束（进程退出 / 被收 / 被杀，每会话一次） | `session, kind, tag, state, steps, cost` |
| `job_done` | 批量任务进入终态 | `job, state, counts, total, results[{index, challenge, status, ok, answer, steps, cost}]` |

发送全异步 + 吞异常（`--notify-cmd` / webhook 失败不影响 hub）；`Notifier.sent()` 留最近 50 条。

## 安全说明

**能连 hub ≈ 能在你机器上跑命令**：被驱动的 ctf bridge 的 bash/exec 是宿主权限。
- 默认只监听 `127.0.0.1:8787`；
- `--host` 为非回环地址时必须提供 `--token`（或环境 `CICI_HUB_TOKEN`），否则拒绝启动；
- 启用 token 时全部 `/api/*` 校验 `Authorization: Bearer <t>`（SSE 额外允许 `?token=`）；
  `/` 只回状态页静态文本；
- token 不打印；`state/sessions.json` 只记录元数据与 pid；
- 产物读取有白名单与路径穿越拒绝（`../`、绝对路径一律 404）。

## 测试

```bash
python3 -m pytest cici_hub/tests -q     # 离线全绿（41 条）
python3 -m pytest cici_agentui/hub_tui/tests -q   # 控制台 TUI（9 条）
```

`tests/` 不真起 ctf bridge：`test_adapters_bridge.py` / `test_lite_adapter.py` 用临时 `cici/__main__.py`、
`cici_lite/__main__.py` 假进程验证真实适配器；`test_jobs.py` / `test_jobs_api.py` 用内存假适配器测调度、
续跑、取消、SSE、统计 v2；`test_governance.py` 测并发上限、idle-kill、超时、通知去重；`test_notify.py` 测
webhook / 命令；`test_isolated.py` 确认 hub 只 import 标准库 + 自己。

## 版本与 tag

版本号在 `cici_hub/__init__.py`；tag：`hub-vX.Y.Z`（当前 `hub-v0.3.1`）。
