# Cici Hub

**当前版本 v0.1.0** · [变更日志](CHANGELOG.md) · [返回仓库](../README.md)

`cici_hub` 是 Cici 的**控制面**：一个常驻本地 daemon，负责登记 / 启停被管理的 agent 会话子进程、
维护 SSE 事件总线、只读扫描所有 Cici 产物（`ctf/runs`、`cici_lite/runs`、`cici_sandbox/output`）
并聚合统计。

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
├── cli.py               serve | list | new | send | interrupt | logs | runs | stats | stop | health | open
├── server.py            ThreadingHTTPServer：/api/* + SSE + /（极简状态页）
├── registry.py          HubSession + Registry（事件序号 / 环形缓冲 500 / 订阅 / 状态机 / 持久化）
├── adapters/
│   ├── __init__.py      make_adapter(kind, …)
│   ├── bridge.py        起 `python -m cici bridge …` 子进程；读线程 → 事件缓冲 + 广播
│   └── lite.py          v0.1 只读（cici_lite/runs）；v0.2 接 `cici_lite --jsonl`
├── runs.py              只读扫描：ctf/runs、cici_lite/runs、cici_sandbox/output + 统计
├── web/index.html       极简状态页（无 JS 框架，每 2s 刷 /api/health 文本）
├── state/               运行期（.gitignore）：sessions.json、hub.log
├── tests/               离线测试（不真起 ctf bridge；HTTP 用 port=0）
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

# 2) 用 TUI 连 hub（表现层复用 cici_agentui）
python3 -m agentui --adapter hub --hub http://127.0.0.1:8787 --hub-token t0k
#    或指定已有会话：--session s1a2b3c4

# 3) 命令行/curl 应急
curl -s -H 'Authorization: Bearer t0k' http://127.0.0.1:8787/api/sessions | python3 -m json.tool
curl -s http://127.0.0.1:8787/api/runs?kind=ctf | head
```

Windows 启动脚本：`powershell -ExecutionPolicy Bypass -File scripts\start-hub.ps1`（未运行则起 daemon，再以 `--adapter hub` 打开 TUI；`-NoTui` 只起 daemon）。**精简安装默认不含本目录**：`--with cici_hub`（Windows `-With cici_hub`；交互菜单 `[2]`）或 `git sparse-checkout add cici_hub`。

hub 起会话默认 cwd 是仓库的 `ctf/`；`--workspace` 是模板目录，与 bridge 的 `--workdir` 语义一致，
会话实际工作区在 `ctf/runs/<tag>/workspace`。`POST /api/sessions` 缺省 tag 为 `hub-<YYYYmmdd-HHMMSS>`。

## HTTP API

| 方法 路径 | 作用 / 转发到 bridge stdin |
|---|---|
| `GET /api/health` | `{ok, version, pid, sessions}` |
| `GET /api/sessions` | 会话列表（按 `updated_at` 倒序） |
| `POST /api/sessions` | `{kind:"ctf", workspace:"…", model?, tools?, multi?, steps?, cost?, seconds?, tag?}` → 起 bridge，回 `{id, tag}` |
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
| `GET /api/stats` | `{runs, ok_rate, total_cost, by_model, by_challenge}`（从 `ctf/runs/*/summary.json` 聚合） |
| `GET /` | 极简状态页：版本 + 会话状态文本（每 2s 刷 `/api/health`） |

## CLI

子命令（hub 地址与 token 用 `--hub` / `--token`，默认 `http://127.0.0.1:8787` 与环境 `CICI_HUB_TOKEN`）：

| 命令 | 说明 |
|---|---|
| `serve [--host 127.0.0.1] [--port 8787] [--token T]` | 启动 hub daemon |
| `health` | `GET /api/health` |
| `list [--json]` | 列出会话 |
| `new [--kind ctf] [--workspace .] [--model M] [--tools a,b] [--multi N] [--steps N] [--cost C] [--seconds S] [--tag TAG]` | 新建会话（起 ctf bridge 子进程） |
| `send <id> <text...>` | 发用户消息 |
| `interrupt <id>` | 软停当前回合 |
| `logs <id> [--since N]` | 跟随 SSE 事件 |
| `runs [--kind ctf\|lite\|sandbox]` | 只读扫描产物 |
| `stats` | 聚合统计 |
| `stop <id>` | 删除/停止会话（先 `exit`，3s 后 kill） |
| `open` | 打印并打开极简状态页 |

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
python3 -m pytest cici_hub/tests -q     # 离线全绿（15 条）
```

`tests/` 不真起 ctf bridge：`test_adapters_bridge.py` 用临时 `cici/__main__.py` 假 bridge 验证真实
`BridgeAdapter`；HTTP 测试用 `port=0` + 内存假适配器；`test_isolated.py` 确认 hub 只 import 标准库 + 自己。

## 版本与 tag

版本号在 `cici_hub/__init__.py`；tag：`hub-vX.Y.Z`（当前 `hub-v0.1.0`）。
