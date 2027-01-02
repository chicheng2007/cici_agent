# 版本索引（全版本一览）

五条版本线：**Cici-core**（Python 内核，`core/`）、**CTF 版 Cici**（`ctf/`）、**AgentUI**（`cici_agentui/`）、**Sandbox**（`cici_sandbox/`）与 **Lite**（`cici_lite/`）。
每个版本的完整更新说明见对应变更日志：

- core：[`core/Cici-core-v1.7.1/CHANGELOG.md`](core/Cici-core-v1.7.1/CHANGELOG.md)（收录 0.1.0 → 1.7.1 全部条目）
  各历史版本目录下也有独立 CHANGELOG（`core/history/Cici-core-vX.Y.Z/`）
  Cici-core v2.0.0：[`core/Cici-core-v2.0.0/CHANGELOG.md`](core/Cici-core-v2.0.0/CHANGELOG.md)（自主维护，对齐 Pi 风格）
- ctf：[`docs/ctf/CHANGELOG.md`](docs/ctf/CHANGELOG.md)；版本约定见 [`docs/ctf/VERSIONING.md`](docs/ctf/VERSIONING.md)
- agentui：[`cici_agentui/README.md`](cici_agentui/README.md)；版本号在 `cici_agentui/pyproject.toml` 与 `agentui/__init__.py`
- sandbox：[`cici_sandbox/CHANGELOG.md`](cici_sandbox/CHANGELOG.md)；版本号在 `cici_sandbox/__init__.py`，tag `sandbox-vX.Y.Z`
- lite：[`cici_lite/CHANGELOG.md`](cici_lite/CHANGELOG.md)；版本号在 `cici_lite/__init__.py`，tag `lite-vX.Y.Z`

本文件只列每个版本的一句话摘要，细节以变更日志为准。

## Cici-core（内核线，原版 v1.7.1 / Cici-core v2.0.0）

| 版本 | 日期 | 更新说明 |
|---|---|---|
| `2.0.0` | 2026-12-20 | `core/Cici-core-v2.0.0/` Cici-core v2.0.0（自主维护，对齐 Pi 风格；MAJOR）：thinking 回传 / 工具集 `bash`·`read`·`write`·`edit` / 输出 50KB·2000 行 / Pi 分段 prompt / 审批 `exec`→`bash`。277 用例全绿。 |
| `1.7.1` | 2026-12-10 | 代码审查（Cici-core-v1.7.0-代码审查报告.md）的问题逐条处理。277 用例全绿（命令与产物一致）。 |
| `1.7.0` | 2026-12-09 | 审批策略（Cici内核v1.7.0审核.md）：哪些工具要问、批准后记不记、会话之间是否串。 |
| `1.6.0` | 2026-12-09 | 流式输出 + 模型注册表（Cici内核v1.6.0审核.md）。269 用例全绿。 |
| `1.5.0` | 2026-12-09 | 存储接口化 + SQLite 实现（Cici内核v1.5.0审核.md）：SessionStore 协议 + 两种实现， |
| `1.4.0` | 2026-12-09 | 会话元数据 + 事件回放，runtime 内部按职责拆开（Cici内核v1.4.0审核.md）。248 用例全绿。 |
| `1.3.1` | 2026-12-09 | 分层约束（Cici内核v1.3.1审核.md）：每层只和相邻的下一层交互，并加一条架构测试守着它。 |
| `1.3.0` | 2026-12-09 | 运行时层（Cici内核v1.3.0审核.md）：cici/runtime/ 的 Runtime + Session。 |
| `1.2.0` | 2026-12-09 | 工具抽象层（Cici内核v1.2.0审核.md）：Tool 协议 + Registry，四个内置工具从「写死的 if 链」 |
| `1.1.1` | 2026-12-09 | 按层拆目录（Cici内核v1.1.1审核.md）：cici/core 这一个桶 → engine / providers / storage， |
| `1.1.0` | 2026-12-09 | 新增内置压缩策略（Cici内核v1.1.0审核.md）：钩子、护栏、checkpoint、keep_last_units 一直在， |
| `1.0.2` | 2026-12-09 | 模块级 fuzz（Cici内核v1.0.1审核.md）：新增 scripts/fuzz_modules.py，1000 轮 × 8 组直接撞 |
| `1.0.1` | 2026-12-09 | 工具层模块化（Cici工具层v1.0.0审核.md）：cici/tools/__init__.py 180 行 → 7 个文件各管一件事。 |
| `1.0.0` | 2026-12-09 | 版本线重置：0.5.11 → 1.0.0。这是第一个接口冻结的稳定版，代码零改动。 |
| `0.5.11` | 2026-12-09 | 模块化收尾（Cici内核v0.5.10审核.md）：把上一轮体检出的边界问题清掉，并立一条「不拿性能换结构」的红线。 |
| `0.5.10` | 2026-12-09 | 内核模块化收尾（Cici内核v0.5.9审核.md）：把 kernel.py 之外的三块混装也拆开， |
| `0.5.9` | 2026-12-09 | 内核 v0.5.8 复审（Cici内核v0.5.8审核.md）：清掉最后一批已知问题，并按职责拆分内核模块。 |
| `0.5.8` | 2026-12-09 | 把前四轮报告里挂着的「已知问题」清掉（Cici内核v0.5.7审核.md）。189 个测试（内核 139、工具 50）。 |
| `0.5.7` | 2026-12-09 | 内核 v0.5.6 HTTP 层 / 集成 fuzz（Cici内核v0.5.6审核.md）。HTTP fuzz 200 次 0 逃逸、 |
| `0.5.6` | 2026-12-09 | 内核 v0.5.5 深 fuzz 轮（Cici内核v0.5.5审核.md）。深 fuzz 500 种子 + 常规 200 + 工具层 100 轮全绿； |
| `0.5.5` | 2026-12-09 | 内核 v0.5.4 审核 + fuzz（Cici内核v0.5.4审核.md）。200 个随机种子 + 工具层 100 轮 × 20 操作全绿； |
| `0.5.4` | 2026-12-09 | 内核 v0.5.3 审核（Cici内核v0.5.3审核.md）的 K1–K6 + T1–T4 + N1。150 个测试全绿（内核 100、工具 50）。 |
| `0.5.3` | 2026-12-08 | 工具层 v0.5.1 审核（Cici工具层v0.5.1审核.md）的 N1–N4，全部为 nit。133 个测试全绿。 |
| `0.5.2` | 2026-12-08 | 工具层 v0.5.0 审核（Cici工具层v0.5.0审核.md）的 N-A…N-E。131 个测试全绿（工具层 33 → 42）。 |
| `0.5.1` | 2026-12-08 | 工具层审核（Cici工具层分析报告.md）的 T1–T11。122 个测试全绿（工具层 21 → 33）。 |
| `0.5.0` | 2026-12-08 | 工具层落地（cici/tools/），不与内核耦合：只产出 (specs, dispatch)，21 条测试独立跑。 |
| `0.4.4` | 2026-12-08 | 按模块化要求把内核收进 cici/core/，为工具层 / CLI / driver 留出独立目录： |
| `0.4.3` | 2026-12-08 | 代码审核（Cici内核v0.4.2代码审核.md）的 F1–F4。89 个测试全绿（新增 tests/core/test_synth_and_heal.py 8 条）。 |
| `0.4.2` | 2026-12-08 | 代码审核（Cici内核v0.4.1代码审核.md）跑出来的真 bug。81 个测试全绿（新增 tests/core/test_regressions.py 14 条）。 |
| `0.4.1` | 2026-12-08 | v0.4.0 复审（Cici内核v0.4.0复审意见.md，收口验收）的三条小项。67 个测试全绿。 |
| `0.4.0` | 2026-12-08 | v0.3.0 复审（Cici内核v0.3.0复审意见.md）落地。65 个测试全绿。 |
| `0.3.1` | 2026-12-08 | - VERSIONING.md 的里程碑表改为「已发布版本」表，只列真实存在的版本。 |
| `0.3.0` | 2026-12-08 | v0.2.0 复审（Cici内核v0.2.0复审意见.md）落地。49 个测试全绿。 |
| `0.2.1` | 2026-12-08 | - 备份脚本 scripts/backup.sh：git bundle（含全部分支与 tag，单文件可 git clone 恢复） |
| `0.2.0` | 2026-12-08 | 内核评审（Cici内核评审意见与可行方案.md）落地。骨架未动，只修正确性、返回顺序、 |
| `0.1.0` | 2026-12-08 | - 内核 cici/core/kernel.py：单线程多轮循环，run(Task) / resume(path) / request_stop() 三个入口。 |

## CTF 版 Cici（agent 线，当前 v0.64.0）

| 版本 | 日期 | 更新说明 |
|---|---|---|
| `0.64.0` | 2026-12-31 | #31 追评收敛：端点级/逐模型窗口价格声明（`context_window_for_ref`/`price_for_ref`，逐模型>端点>表>探测>兜底）；目录与压缩同口径；本地回环空 key 放行；`provider(action=models, endpoint=)` 走端点凭据；AgentUI v0.35.0（`*` 兜底标记）。测试 718 / 184。 |
| `0.63.0` | 2026-12-31 | #31 复核逐条落地：`model_catalog`/`label_for_ref` 目录由后端下发；`prepare` 先 `resolve_model`；`ready` 带 endpoint/label/目录；`model_changed` + `reload_model`；provider set endpoint 不抢默认、delete 不自动挑；AgentUI v0.34.0（/login 只配凭据+label+多选+二次确认，/model 显示家族/窗口/价格、不写 .env 等事件、裸名歧义报错）；测试 713 / 183。 |
| `0.62.2` | 2026-12-31 | 根因修：`_persist_default_model` 只写有 key 的模型；落盘路径跟 `runner.ROOT` 走（测试不再写脏 `ctf/.env`）；测试 702。 |
| `0.62.1` | 2026-12-31 | #31 续修：`fallback_model`（CICI_MODEL 没 key 自动回退）+ probe 错误体脱敏；AgentUI v0.33.0：顶栏显示模型+厂家、`/model` 厂家标签 + 无 key 拒绝切换、去掉 Ctrl+S 设默认；测试 700 / agentui 181。 |
| `0.62.0` | 2026-12-31 | 审计闭环协议（#34）：`core/audit.py`（盲审指令 / 预判-对账 0 LLM / VETO 配额+强制提交 / 良性对照 rubric）；team verify 盲审接线；测试 692。 |
| `0.61.2` | 2026-12-31 | 仓库改名 `cici_agent` → `cici-harness`（#33）：URL / 默认安装目录 / pyproject / update.py / 文档同步；README 提 agent harness。 |
| `0.61.1` | 2026-12-31 | 文档收尾：#8 结论（agentui 保持单一 TUI，README 定位说明）+ GAPS「明确暂缓」列表。 |
| `0.61.0` | 2026-12-31 | `edit_file` 多段唯一替换 + 同文件写串行；bridge 写 `manifest.json`；测试 686。 |
| `0.60.0` | 2026-12-31 | LLM 错误分类 + 溢出一次性恢复（auth 不重试 / overflow 裁历史重试一次）；压缩摘要校验 + 文件账本；输出单行超长折叠；测试 679。 |
| `0.59.1` | 2026-12-31 | 守卫测试化（#20/#25 第一刀）：`test_guards_static.py` 12 条静态守住 policy / clean_env / 输出上限 / 工具注册 / 内核默认；测试 669。 |
| `0.59.0` | 2026-12-31 | 多端点 + 归一 + 防串 key（#31 P1–P3）：`CICI_ENDPOINTS` / `endpoint/model` / `resolve_model`；`canonical_model` / `family_of` / `price_for` / `thinking_for`；`check_key_host`；`/model` 落盘；provider 端点 CRUD；AgentUI v0.32.0；测试 657 / 177。 |
| `0.58.0` | 2026-12-31 | 凭证发出边界（#31 P0）：`check_endpoint_url`（https-only，http 仅本机；`CICI_ALLOW_INSECURE_HTTP=1` 逃生）/ `redact` / `list_models` 校验；`envfile` 原子 0600+fsync+`delete_var`+`write_vars`（ctf 与 agentui 同策略）；`clean_env` dev/passthrough 仍剔密钥（`CICI_ENV_EXTRA` 放行）；`provider` 工具拒明文 http；AgentUI v0.31.0 `/login` 拒 http + host 确认；测试 644 / agentui 175。 |
| `0.57.1` | 2026-12-31 | 曝光（#30）：README 首屏三条卖点 + 30 秒试跑 + 实测对比 + English short summary；新增 `docs/ctf/REPRO.md`。 |
| `0.57.0` | 2026-12-31 | 上下文窗口自动探测（#32）：`providers.context_window_for`（`CICI_CONTEXT_WINDOW` → `CONTEXT_TOKENS` → 探 `/models`/`/props`/`/health`×0.8 → 128K 兜底），assemble/`swap_llm` 接入；`finish_reason=length` 无 tool_calls 追加「继续」（每 run ≤2 次）；测试 629 → 636。 |
| `0.56.11` | 2026-12-31 | 可发现性（#29）：仓库 description/topics/homepage 补齐 + README 顶部定位段（是什么 + 核心机制）。 |
| `0.56.10` | 2026-12-31 | fix(mcp)：MCP server 子进程 env 改走 `clean_env()` 白名单，不再 `dict(os.environ)` 全量继承（`DEEPSEEK_API_KEY` 等凭据不再传给第三方 MCP server；`mcp_servers.yaml` 的 `env:` 仍可追加）；新增 env 隔离测试 3 条（ctf 629）。 |
| `0.56.9` | 2026-12-28 | 删除 cici_hub 整条版本线（`cici_hub/`、`cici_agentui/hub_tui/`、`scripts/start-hub.ps1`、agentui hub 适配器 + 其测试；安装器/setup/文档/计数同步；agentui v0.30.0 / 172 用例；五条版本线；删 hub-v* tag）。 |
| `0.56.8` | 2026-12-28 | 文档同步：hub v0.3.1（health features / shutdown / 旧 daemon 自动重启 / list 带外部会话 / web 浅色）与计数（cici_hub 41、hub_tui 9）。 |
| `0.56.7` | 2026-12-28 | 文档同步：hub v0.3.0（外部会话发现）说明与计数（cici_hub 40、hub_tui 8）。 |
| `0.56.6` | 2026-12-28 | Windows 脚本：`setup.ps1` 桌面目录三级兜底 + 快捷方式逐项 try/catch + COM 失败改放桌面 `.bat` 兜底；`start-tui.ps1` WT 重开改 `Start-Process`（ShellExecute）+ 多路径找 wt.exe + `WT_SESSION`/`WT_PROFILE_ID` 判定（修 Win10 上不走 WT）。 |
| `0.56.5` | 2026-12-28 | 文档同步：README / tests/README / ctf/README 计数（cici_lite 30、cici_hub 37、hub_tui 7）与 hub v0.2 / lite v0.2 说明。 |
| `0.56.4` | 2026-12-28 | Windows 脚本修正 + 分线图标：五个 `.ps1` 右键「使用 PowerShell 运行」不再闪退（父进程 explorer → 停住等回车，`-NoPause`；try/catch/finally 红字报错）；`setup.ps1` 按已装组件建桌面快捷方式 Cici TUI / Cici Lite / Cici Hub 并各用本线双色图标（tui 淡蓝×淡紫 / lite 薄荷绿×青 / hub 玫粉×紫罗 / sandbox 琥珀橙×明黄 / core 银灰×靛蓝）。 |
| `0.56.2` | 2026-12-28 | 文档全量核实：`ctf/README.md` agentui 版本 0.28.0 → 0.29.0；根 README 目录表 7 行「安装默认不含」统一成「精简安装不含 + 怎么装」；`cici_lite` / `cici_hub` / `cici_sandbox` README 补可选组件安装与 `start-lite.ps1` / `start-hub.ps1`；GAPS 已补加安装条目；231 份 md 链接 0 断链。 |
| `0.56.1` | 2026-12-28 | 安装器区分精简 / 全量 + 组件自选：默认精简只装 `ctf` + `cici_agentui` + `scripts`（约 6MB）；`--with` / `--only` / `--full` / `--with-core`（Windows `-With` / `-Only` / `-Full` / `-WithCore`）与终端交互编号菜单；`setup --test` 按已装组件跑测试；新增 `start-lite.ps1` / `start-hub.ps1`；文档核实（agentui 172 → 177、sandbox/ lite/ hub 测试计数）。 |
| `0.56.0` | 2026-12-28 | 回合事件带 usage：内核 `awaiting_input` / `done` 事件 data 新增可选 `usage`（回合累计 prompt/completion/cache_hit/cache_miss/reasoning/total tokens），bridge 原样转发；AgentUI v0.28.0 收尾行追加 `in N / out N / X.X tok/s`（无 usage 格式不变；适配器透传 ask usage）；测试 ctf 626 / agentui 172。 |
| `0.55.0` | 2026-12-27 | 开发者模式放开全部权限：新增 `tools/policy.py` 进程级开关（`set_dev` / `is_dev`）；`clean_env` dev 时原样继承完整环境变量（含 `CICI_*` / 密钥）；`files.resolve` dev 时绕过拒绝名单与工作区边界，`write_file` 越界路径提示安全显示；bridge `prepare` 按 `settings.dev` 设置、`on_setting("dev")` 即时切换并回开启/关闭文案、`run()` finally 复位为关；AgentUI v0.27.1 `/settings` 开发者模式文案说明放开全部限制；仅 TUI 单 agent bridge 生效，run/batch/chat 不受影响；测试 624。 |
| `0.54.0` | 2026-12-27 | `/login` 自动拉模型 + `/settings` 开发者模式：`providers.list_models`（GET /models + 过滤非聊天模型 + ProviderError 状态码/超时/JSON 映射）；`cici/envfile.py`（原子写 `.env`）；bridge `provider` 工具（`settings.dev` 门控；`action=models` 拉列表 / `action=set` 写 CICI_BASE_URL/CICI_API_KEY/CICI_MODEL 并立即 `_reload_llm` 切 kernel+compactor，key 只回显前后 4 位）；`_handle_setting` 认 `dev`；AgentUI v0.27.0：`models_fetch.fetch_models`、`/login` 自动拉模型菜单/失败回退手输、`/settings` 第五项「开发者模式」；测试 616。 |
| `0.53.0` | 2026-12-27 | TUI `/ctf` 模式开关（ctf 手写实现，ChatGPT 拒做）：`Kernel.set_system` 运行中替换基础 system；bridge stdin `{"type":"ctf","on":bool}` + `ready.ctf_mode`；CTF 模式切回既有 CTF 提示词（`drivers/ctf.system_prompt`）/ 工具集 `py,elf_evidence,skills` / `annotate_tool_result` / CTF 压缩摘要；`--check` 判据不变；`/resume` 按历史提示识别；不新增工具、不改 `tools/` 与 `drivers/ctf.py`。AgentUI v0.25.0：`/ctf [on|off]` 命令 + 顶栏 `#mode` 当前模式（合并原 team/ctf 徽标：通用/⚑ CTF + 团队/蜂群×N）。补测 ctf +8 / agentui +6；测试 ctf 603 / agentui 150。 |
| `0.52.3` | 2026-12-27 | 通用工作区会话（`drivers/general.py`）：`chat` 与单智能体 `bridge` 新会话改用通用提示词（任务类型分流：编程/算法/数据分析/写作；简单问题直接答；区分事实·推断·未验证）与通用压缩摘要（保留用户约束/关键决策/实际进展）；不再对工具输出追加专项注记；默认工具 `files,py`（+ 基础 `exec`）；`--check` 改为只匹配本轮助手回答正文的字面标记（用户输入/工具输出/带 tool_calls/上一轮都不算，不执行命令）；旧会话按系统提示自动识别沿用原模式；`run` 流程不变。补测 `test_general.py` 9 条；测试 586 → 595。 |
| `0.52.2` | 2026-12-27 | 性能/稳健性（ChatGPT 6.3 Astra 改）：会话恢复单遍读取并复用记录水位（`resume_state` 贯穿 `Kernel.resume` / `context.initial_messages` / `Recorder(state=)`）；`read_events` 流式迭代 `_iter_events`、`load_meta` 找到身份行即返回；`run_once` 主线程 SIGINT 软停（`request_stop`）+ 落盘后抛 KeyboardInterrupt 交 CLI 转 130；不再把 `CICI_FLAG` 写进宿主 env；pty 走 `clean_env`；回收子进程管道 / HTTP 错误响应 / MCP 握手失败关闭。测试 579 → 586（+7 `test_perf_0522.py`）。 |
| `0.52.1` | 2026-12-25 | perf(core)：`record.py` 流式改造（外部提交收编）—— `Recorder` 启动只扫 meta/epoch/seq 高水位（`_scan_metadata`），`read_events` 逐行流式，`load_state` 的 `_meta_of` 只算一次；行为等价；新增 `test_record_scan.py` 3 条；测试 579。 |
| `0.52.0` | 2026-12-24 | 主 agent 真正自主分派：`Kernel.set_system_suffix` 运行中追加/撤销系统规则（改写 `msgs[0]`，切换时一次，缓存失效一次可接受）；`TEAM_SYSTEM_RULES` 进 system prompt 取代 inbox 提示（第一步就 team_spawn、点名 N 个起 N 个、结论前必须 verify、别回答没有开 agent 的能力）；`/settings` 开 Agent Team 即进入团队模式（设置即模式）；`/team on/off` 同样设 suffix；`make_kernel`/`do_resume` 补设规则；队友上限默认 4 → 8，`CICI_TEAM_MAX` 可覆盖；AgentUI v0.24.4 设置/READY 同步 `_team_mode`；测试 576。 |
| `0.51.0` | 2026-12-24 | 主 agent 自主分派队友：`team_spawn` description 改「你是队长，默认主动使用，不必等用户开口」；新增 `TEAM_MODE_HINT`，`/team on` 一次性注入 kernel inbox 下发队长职责（主 agent 回「收到」）；`/team` 文案改为「已进入团队模式：主 agent 会自己分派队友」/「已退出团队模式」；spawn 协议保留兼容；AgentUI v0.24.3 `/team` 只留 on/off/status/cancel + 用法提示（去掉手动派发）；测试 569。 |
| `0.50.0` | 2026-12-23 | Computer Use 强化版：`tools/win_host.py` 常驻 PowerShell UIA 后端（懒启动 / 串行 id 请求 / 超时重启 / 崩溃自愈 / 空转回收）+ `tools/win_uia_host.ps1`（JSON 行协议，纯 ASCII）+ `tools/window_tool.py`（`window` 工具：list/focus/tree/invoke/click/type/key/clipboard/screenshot；UIA 树预算 120 节点/深度 8/2.5s、layout 跳过与子树平铺、同构兄弟 `@repeat(N)` 折叠、q 聚焦裁剪、模态对话框标记；invoke/click/type/key 动作后轻量树 delta 校验）；`/settings` 的 `computer_use` 开关（bridge `_handle_setting` + `ToolRuntime.specs_for` 门控，默认关，仅 TUI/bridge，仅 Windows）；AgentUI v0.24.0 `/settings` 加 Computer Use 项；测试 566。 |
| `0.49.0` | 2026-12-23 | `/team` 群聊模式：TeamManager 事件结构化（assistant/tool 带 speaker，进度/收工走 status）；bridge `team` action on/off/cancel/spawn/status；`team_mode` 打开时主 agent 挂 `team_spawn` / `team_status`（仅 settings.team 也开），队友工具集过滤 team 自身；AgentUI v0.23.0 `/team` 开关群聊 + `◆ 队友` 渲染；测试 554。 |
| `0.48.0` | 2026-12-23 | `/team` 加开关（默认关）：settings 新增 team=false；bridge `_handle_setting` 认 team、`on_team` 未开启回提示、ready.settings 带 team；AgentUI v0.22.0 `/settings` team 项 + `/team` 未开启/任务阶段关闭拦截；测试 546。 |
| `0.47.0` | 2026-12-23 | TUI `/team` 智能体团队（命令式）：`drivers/team.py` TeamManager（6 角色 / 共享 workspace + 黑板 `.cici-team/board.md` / 上限 4 / 默认 12 步 / `runs/<tag>-team.json`）；bridge stdin `team` spawn/status/off（复用 status）；测试 543。 |
| `0.46.0` | 2026-12-23 | TUI `/mcp` 查询 MCP 状态：bridge stdin `{"type":"mcp"}` → status 报告（配置路径 / server / 工具 / 是否挂出 / 错误 + 配置提示）；`_stdin_reader` 第 9 可选回调 `on_mcp`；AgentUI v0.20.0 `/mcp`；测试 533。 |
| `0.45.0` | 2026-12-23 | bridge / chat 接 MCP：bridge `ALL_TOOLS` 加 `mcp` + `ToolRuntime.specs_for` 按 `mcp__` 前缀放行；`bridge`/`chat` 新增 `--mcp-config`（YAML/JSON，默认 `ctf/mcp_servers.yaml`）；Session prepare/resume 起 `McpHub`、结束 `close_all`；`mcp.load_config` 显式支持 `.json`；测试 529。 |
| `0.44.4` | 2026-12-23 | 文档全量勘误（纯文档 PATCH）：重写 ctf/README，修正 KERNEL / CLI / TOOLS / tests/README / docs/README / GAPS / VERSIONING 与历史标注；新增 test_repo_docs 4 条防回归；测试 521。 |
| `0.44.3` | 2026-12-23 | 内部重构（P2）：`cli/bridge.py`（750 行）拆为 `cli/bridge/` 包（protocol / tools / workspace / session + 兼容 `__init__`）；Session 类接管原 20 个闭包，JSONL 协议/事件/文案不变；测试 517。 |
| `0.44.2` | 2026-12-23 | 内部重构（P1）：拆 `core/kernel.py`（1348 → 1001）→ `core/context.py`（历史不变量 + 压缩应用）+ `core/guards.py`（L1 RepeatGuard / L2 StageReview / L3 Stagnation）；公开 API/事件/JSONL 不变，内部方法同名薄委托，`_fail_counts` 可读写属性；测试 512。 |
| `0.44.1` | 2026-12-23 | 内部重构（P0）：provider 知识抽到 `cici/providers.py`（runner re-export）；新增 `drivers/assemble.py`（build_kernel / swap_llm / Assemble）为 Kernel 唯一装配点，5 处构造统一（bridge/chat/resume 也挂压缩+state_facts，replay_reasoning 统一读 `CICI_REPLAY_REASONING`）；测试 496。 |
| `0.44.0` | 2026-12-23 | bridge / chat 接入自动上下文压缩：抽出 `compact.state_facts_of`；挂 `Compactor` + `state_facts` + `on_usage`；`/model` 同步 `compactor.llm` / `context_tokens`；`compacted` 事件转 status `上下文已压缩：before → after 条`；测试 489。 |
| `0.43.1` | 2026-12-23 | 补 pwnkit 署名/许可声明（纯文档）：THIRD_PARTY_NOTICES 加「经作者授权收录」节 + pwnkit_ev docstring + README License 段/致谢 + 子项目 License 行 + cici_agentui 包元数据；测试数不变 486。 |
| `0.43.0` | 2026-12-21 | bridge 运行中切换模型：stdin `{"type":"model","name":"…"}` → `_on_model` 更新 `state["model"]`/`llm.model`，换 provider/key 重建 LLM 并挂 `kernel.llm`，缺 key 报 status 不改；`/resume` 沿用 state model；AgentUI v0.17.0 `/model` 命令 + 模型菜单；测试 486。 |
| `0.42.2` | 2026-12-21 | 修 `.ps1` 的 UTF-8 BOM（`install.ps1` / `setup.ps1` / `start-tui.ps1`，修 `irm … | iex` 首行 `#`/`param` 报错；改纯 ASCII 源码 + `_u` 还原中文提示，避开 PS 5.1/GBK 误读）+ WT 重开/桌面快捷方式用 PowerShell 绝对路径 + `test_repo_scripts.py` 防回归 + README `-OutFile` 兜底；测试 482。 |
| `0.42.1` | 2026-12-21 | 占位符 key 视为未填：`runner.is_placeholder_key()` + `key_for()` / `_provider_key()` 过滤（空 / 全 x / `<…>` / `your-…` / `sk-xxx…` / 重复字符）；`.env.example` 原样不再显示已就绪；测试 480。 |
| `0.42.0` | 2026-12-21 | 内核改名 `core/Cici-core-v2.0.0`（Cici-core v2.0.0，自主维护，对齐 Pi 风格）+ skills 规范化（3 篇大技能自包含中文精简，9 条 tags 受控词表）+ `setup --test` 自动 `sparse-checkout add tests` + `.gitattributes` 只剔 v1/history/patches（ZIP 带 v2 内核）+ `install.* --with-core`；测试 478。 |
| `0.41.1` | 2026-12-20 | 安装瘦身：`install.sh` / `install.ps1` 改 sparse clone 只拉 `ctf` / `cici_agentui` / `scripts`（约 0.8MB vs 11.8MB；老 git 自动回退全量）；`.gitattributes` `export-ignore` 剔 `core` / `docs` / `tests` / `forensics-kit`（GitHub ZIP/tarball 同步瘦身）；`setup --test` / `-Test` 无 `tests/` 时提示跳过（退出码 0）；测试数不变 475。 |
| `0.41.0` | 2026-12-20 | agent 自加技能：多目录技能加载（内置 `ctf/skills/` + 用户 `~/.cici/skills/`，同名用户优先；`CICI_USER_SKILLS` 覆盖）+ `skill()` 热载 + `save_skill`（`self_tools` 且工具含 `skills`；写用户目录原子生效）；测试 475。 |
| `0.40.1` | 2026-12-20 | `start-tui.ps1` 自动进 Windows Terminal（wt 重开自己），wt 不存在/失败/非 0 降级原地跑；`-NoWt` / `CICI_NO_WT=1` 可关（issue #3）；测试数不变 468。 |
| `0.40.0` | 2026-12-20 | bridge 工具开关：`--tools`、`update_tools` 自改工具、stdin `setting`/`tools`、`ready.settings`/`tools`、`tools` 事件；仅单 agent 交互会话（multi 不接）；测试 468。 |
| `0.39.0` | 2026-12-20 | bridge `ready` 事件新增向后兼容可选字段 `engine: "cici"` / `engine_version`（TUI 顶栏与 ready 行显示引擎名和版本）；测试 461。 |
| `0.38.0` | 2026-12-20 | TUI `/resume <tag>`：bridge stdin `{"type":"resume","tag":"…"}` 切到已有 run 续跑（重建 kernel 后 `kernel.resume` 立即续跑；被切走会话不 emit finished/旧 done，改发 loaded status；tag 不存在 fatal 不退出）；测试 461。 |
| `0.37.0` | 2026-12-20 | bridge 每次会话新建工作区：`--workdir` 变成模板目录，默认拷到 `runs/<tag>/workspace`（会话内多轮共用、模板不改）；`--in-place` 回旧行为；`ready.workspace` 指向新会话目录；测试 458。 |
| `0.36.0` | 2026-12-20 | 多 solver 并行下注（对齐 prtseek chat.go:131）：`run --multi N` / `bridge --multi N` / TUI `/multi <N\|off>`，默认关；方向卡、独立 tag/别名/workspace、cost 按 C/N，先出 flag 即软停其余；`runs/multi-<tag>.json`；测试 456。 |
| `0.35.0` | 2026-12-20 | 预算耗尽收尾（对齐 prtseek worker.go:156）：steps/tokens/cost/seconds 撞线先给一次不带工具的纯文本 wrapup 写已确认结论（含 flag 可转 success；交互式跳过；`budget_wrapup` 可关；`budget` 事件新增 `limit=wrapup_failed`）；测试 449。 |
| `0.34.0` | 2026-12-20 | 回归 + bench 基线 v3：`bench --hint` 档位过滤 + `--save` 只合并本次组合；v0.30–v0.33 改动后 14 题 deepseek-flash A 档回归（旧 A 组 ok_rate 全 1.0；misc2 加 `files`，misc8 退化如实记录，misc11 A 越界判 0）；基线 33→36 组，测试 445。 |
| `0.33.1` | 2026-12-20 | 移除实验版副本（已全部回迁主版 ctf；无行为变化）。 |
| `0.33.0` | 2026-12-20 | 对齐 Pi 交付包：工具输出 50KB/10KB + grep 提示；`<model>` 去 provider 稳前缀；默认开 thinking 回传（`CICI_REPLAY_REASONING=0` 可关）；同时收入 `core/Cici-core-pi` v2.0.0。 |
| `0.32.0` | 2026-12-19 | prtseek 对照：L1 相同工具参数连续失败硬拦截（`repeat_block_after=3`，`tool_blocked`）；L2 每 8 次工具结果阶段复核；L3 非交互连续 3 次无证据答完 → `stalled`；C 压缩后注入宿主状态（`state_facts` + `## 已失败路线`）。 |
| `0.31.0` | 2026-12-19 | 确定性：固定别名 cwd（`<cwd>` 显示 `.cici-work`，symlink/Windows mklink /J 失败退回真实路径，`CICI_CWD_ALIAS=0` 可关）+ 可选 `--temperature`（run/batch，None 不发送，summary 记录）。 |
| `0.30.1` | 2026-12-19 | 修同 run 路径误报：`sensitive_hits` 增加 `own_root`，先抹掉本次 `runs/<tag>` 再抹 workspace；读自己的 artifacts 不算越界，别的 run 仍命中。 |
| `0.30.0` | 2026-12-19 | 根因三改：py 解释器与 exec 统一（CICI_PY > which python3 > which python > sys.executable，探活）；默认工具只挂 `exec`（`files` 可选挂文件三件套）；工具输出硬上限 1500+500 字符（env 可调）；补 chat/bridge/resume `--steps<=0` = 不限与 summary `reasoning_effort` 仅思考供应商记录。 |
| `0.29.0` | 2026-12-19 | `--steps 0`/负数 = 不限；`--reasoning-effort {low,high,max}`（参数 > env > high）+ summary 记录生效值与 `reasoning_chars_total/avg`；题目级 `thinking_hint`。 |
| `0.28.2` | 2026-12-19 | 按 v0.27 实测回退：`replay_reasoning` 默认关（env `CICI_REPLAY_REASONING=1` 可开）；越界特征抹掉自己 workspace 路径（修 /runs/ 误报）。 |
| `0.28.1` | 2026-12-19 | 修 0.28.0：TUI process-exit 提示 `/new`→`/restart`、不再禁用输入框；`events.KINDS` 补 `solved`（agentui v0.8.2）。 |
| `0.28.0` | 2026-12-19 | 交互式会话命中 success 只标记并广播 `solved` 不退出；bridge 仅 `--check` 设判据；TUI 子进程退出带 code 并显示会话结束（agentui v0.8.1）。 |
| `0.27.0` | 2026-12-19 | 对齐 Pi：推理链回传 + 显式 thinking/effort + SSE 流式 + 上下文压缩 + 工具并行 + length 保护；提示改分段零策略 + 工具 SNIPPET/GUIDELINES；14 题 README 四段化。 |
| `0.26.0` | 2026-12-19 | `escape_skill` 脱困自动带技能正文（≤2KB）；内核 `after_dispatch` 钩子 + `annotate_tool_result`（capstone 类失败自动注记进 tool 结果）。 |
| `0.25.0` | 2026-12-19 | 自适应脱困（行为反馈式）：`escape_after` state 加 `last_tool`；换工具即静默收工，没换则升级措辞并点名工具。 |
| `0.24.0` | 2026-12-19 | 脱困提示可重复 + 升级（`max_times=3` / `cooldown=8`，文案带第 N 次）；`SYSTEM_PROMPT` 指引反汇编优先用 `disasm`。 |
| `0.23.0` | 2026-12-19 | 新可选工具 `disasm`：自动降级反汇编（capstone → llvm-mc → llvm-objdump → objdump），`arch=auto` 判 ELF、文件偏移切片、limit 上限。 |
| `0.22.0` | 2026-12-19 | `exec` 新增 `wsl: true`（Windows 上调 WSL 的 Linux 工具链，工作区路径自动映射 `/mnt/<盘符>/…`）+ Windows 时 system prompt 告知。 |
| `0.21.0` | 2026-12-19 | 收编 ljagiello/ctf-skills 的 ctf-web / ctf-forensics / ctf-pwn（MIT）+ 转换脚本 + THIRD_PARTY_NOTICES + 全技能加载测试。 |
| `0.20.0` | 2026-12-19 | `challenge.yaml` 支持 `stagnation_threshold`/`stagnation_window`；`--stagnation` 默认用 yaml；提示词松绑（复杂题可多工具、卡住换思路）；新技能 `packed-riscv-re`。 |
| `0.19.0` | 2026-12-19 | 多平台直连（glm/kimi/minimax 有官方 key 才直连）；`CICI_BASE_URL`/`CICI_MODEL` 生效；chat/bridge 默认模型取 `CICI_MODEL`；TUI `/login` 配套。 |
| `0.18.0` | 2026-12-19 | 默认不设预算上限（`Budget.steps=None`）；删 14 题 budget 块；`run` 加 `--steps/--cost/--seconds`；bridge budget 消息。 |
| `0.17.2` | 2026-12-19 | bench 基线 v2：删 glm-5.4、补 misc11/web1/crypto1/crypto2、更新 misc1-A（只改基线 JSON）。 |
| `0.17.1` | 2026-12-19 | 补「API key 设置」文档；修 `.env.example` 的 `CICI_API_KEY=TOKEN` 有效行坑；setup 脚本提示语 + 回归测试。 |
| `0.17.0` | 2026-12-19 | cici bridge 支持 `{"type":"cancel"}`（软停当前回合，会话结束）；`_stdin_reader` 加 on_cancel + 3 条单测。 |
| `0.16.1` | 2026-12-19 | misc11 vuln 补可执行位；加 MIT LICENSE；.gitignore 忽略 .cici-hide-*。 |
| `0.16.0` | 2026-12-19 | 新增 crypto1（RSA 小公钥）+ crypto2（two-time pad）+ 2 条 crypto 技能。 |
| `0.15.1` | 2026-12-19 | 修 RunSpec.tools 缺失；bench 补传 hints/escape；v0.13–0.15 回归验证。 |
| `0.15.0` | 2026-12-19 | challenge.yaml 新增 `flag` 字段（只用于 CICI_FLAG 注入）；修 misc11 只存 sha256 拿不到 flag。 |
| `0.14.0` | 2026-12-19 | `http` 工具（cookie 跨调用持久）+ web1 题（未签名 cookie + X-Forwarded-For 伪造）；修 misc11 YAML 引号 + 全题 load 回归。 |
| `0.13.0` | 2026-12-18 | 工具按题型启用（基础 4 个 + challenge.yaml `tools:`）；`session_*`→`session(action)`、`list_skills`/`use_skill`→`skill(name)`。 |
| `0.12.0` | 2026-12-18 | `elf_evidence` ELF 静态证据采集（vendored pwnkit evidence 层）；修 is_binary UTF-8 边界误判、evidence target 路径泄漏。 |
| `0.11.0` | 2026-12-17 | `py` 常驻解释器工具（跨调用保状态）；修哨兵 bytes 比对 / 读线程早退 / 驱动丢行三个 bug。 |
| `0.10.0` | 2026-12-17 | MCP 接线回归 + Windows 全绿 + 仓库结构重组。 |
| `0.9.1` | 2026-12-09 | 为桌面端交付做的打包适配。测试仍 262。 |
| `0.9.0` | 2026-12-09 | 技能系统 + 工具层重构为注册表。测试 229 → 236。 |
| `0.8.6` | 2026-12-09 | 思考过程落盘（供桌面端折叠显示）。测试仍 590。 |
| `0.8.5` | 2026-12-09 | Windows 兼容：PTY 工具降级 + 新增 cici bridge（桌面端用的 JSONL 桥）。测试仍 590。 |
| `0.8.4` | 2026-12-09 | 并入外部分析报告的 373 项穷尽测试。项目测试 217 → 590（两套并存）。 |
| `0.8.3` | 2026-12-09 | 按外部分析报告（future/fix/cici-core-test-suite/分析报告.md，2026-12-08）修 4 项。测试 214 → 217。 |
| `0.8.2` | 2026-12-09 | fuzz 补上交互式覆盖（第 14 个 target）。测试仍 214。 |
| `0.8.1` | 2026-12-09 | fuzz 首跑发现 7 处健壮性缺陷，全部修复。测试 208 → 214。 |
| `0.8.0` | 2026-12-09 | 交互式对话：模型答完不结束，等用户下一句。测试 204 → 208。 |
| `0.7.20` | 2026-12-09 | 防「模型去找答案」：两层加固 + 一个调试脚本。测试 199 → 204。 |
| `0.7.19` | 2026-12-09 | PTY 会话层 + misc11 ret2win + 哈希判据。测试 186 → 199。 |
| `0.7.18` | 2026-12-09 | 新增动态脱困注入（决策备忘录 P1）。测试 184 → 186。 |
| `0.7.17` | 2026-12-09 | 清理误提交的垃圾文件 + 补齐归档。测试仍 184。 |
| `0.7.16` | 2026-12-09 | misc10 reverse-lite 出题与实跑 —— 工具链 hint 第一次显著有效。无代码改动，测试仍 184。 |
| `0.7.15` | 2026-12-09 | get_hint 工具落地（审核 P0）。测试 182 → 184。 |
| `0.7.14` | 2026-12-09 | 新增停滞观测（stagnation_threshold）—— 抓「同一思路、不同写法」，补 repeat_count 抓不到的那类。测试 178 → 182。 |
| `0.7.13` | 2026-12-09 | 新增回归基准 cici bench。测试 169 → 178。 |
| `0.7.12` | 2026-12-09 | misc9（自定义容器 + 假 flag 陷阱）出题与实跑 —— 第一次真正的失败。测试仍 169。 |
| `0.7.11` | 2026-12-09 | 首个失败样本分析的四条收尾。测试 168 → 169。 |
| `0.7.10` | 2026-12-09 | misc5 A 档补跑 5 次，撞出第一个失败样本，暴露两个内核缺陷。测试 166 → 168。 |
| `0.7.9` | 2026-12-09 | misc8（三阶段组合链）出题与实跑。无代码改动，测试仍 166 全绿。 |
| `0.7.8` | 2026-12-09 | misc6（LSB steg）+ misc7（私有协议）出题与实跑。无代码改动，测试仍 166 全绿。 |
| `0.7.7` | 2026-12-09 | misc5 18 组数据分析（misc5-18组-数据分析.md）的两条代码改动 + 两条数据结论。测试 163 → 166。 |
| `0.7.6` | 2026-12-09 | misc5 三档 × 两模型 × 3 repeats（18 组）实跑数据。无代码改动，测试仍 163 全绿。 |
| `0.7.5` | 2026-12-09 | v0.7.4 验收（Cici-v0.7.4-泄漏防护验收.md）的两条 nit。测试 162 → 163。 |
| `0.7.4` | 2026-12-09 | CLI 实测验收（Cici-v0.7.3-CLI实测验收.md）的 §2/§3/§4 + 两条小项。测试 156 → 162。 |
| `0.7.3` | 2026-12-09 | CLI 验收（Cici-v0.7.2-CLI修复验收.md）的 X1/X3 + 两个自查发现的新 bug。测试 153 → 156。 |
| `0.7.2` | 2026-12-09 | CLI 审核（Cici-v0.7.1-CLI审核.md）的 Q1–Q3 + glm 价格。测试 150 → 153。 |
| `0.7.1` | 2026-12-08 | 把供应商体检收进 CLI：python3 -m cici probe [provider ...]。 |
| `0.7.0` | 2026-12-08 | 新增 CLI 层：run / batch / compare / report / resume 五个子命令，challenge.yaml 规范，测试 141 → 150。 |
| `0.6.5` | 2026-12-08 | 默认模型改为 deepseek-flash（成本优先），qwen4-max 降级为难题专用。 |
| `0.6.4` | 2026-12-08 | 成本口径修正：改用官方价目，之前 qwen 的成本被低估约 5 倍。 |
| `0.6.3` | 2026-12-08 | misc5（KP-resistant）三档对照 + 模型选择决定。 |
| `0.6.2` | 2026-12-08 | 三处收尾：结论精修、完整 metrics 表、数据质量规则。纯文档，无代码改动。 |
| `0.6.1` | 2026-12-08 | misc4 三档对照 + 步间隔实测。测试 140 → 141。 |
| `0.6.0` | 2026-12-08 | 新增 driver 层与运行指标。测试 133 → 140。 |
| `0.5.3` | 2026-12-08 | 工具层 v0.5.1 审核（Cici工具层v0.5.1审核.md）的 N1–N4，全部为 nit。133 个测试全绿。 |
| `0.5.2` | 2026-12-08 | 工具层 v0.5.0 审核（Cici工具层v0.5.0审核.md）的 N-A…N-E。131 个测试全绿（工具层 33 → 42）。 |
| `0.5.1` | 2026-12-08 | 工具层审核（Cici工具层分析报告.md）的 T1–T11。122 个测试全绿（工具层 21 → 33）。 |
| `0.5.0` | 2026-12-08 | 工具层落地（cici/tools/），不与内核耦合：只产出 (specs, dispatch)，21 条测试独立跑。 |
| `0.4.4` | 2026-12-08 | 按模块化要求把内核收进 cici/core/，为工具层 / CLI / driver 留出独立目录： |
| `0.4.3` | 2026-12-08 | 代码审核（Cici内核v0.4.2代码审核.md）的 F1–F4。89 个测试全绿（新增 tests/core/test_synth_and_heal.py 8 条）。 |
| `0.4.2` | 2026-12-08 | 代码审核（Cici内核v0.4.1代码审核.md）跑出来的真 bug。81 个测试全绿（新增 tests/core/test_regressions.py 14 条）。 |
| `0.4.1` | 2026-12-08 | v0.4.0 复审（Cici内核v0.4.0复审意见.md，收口验收）的三条小项。67 个测试全绿。 |
| `0.4.0` | 2026-12-08 | v0.3.0 复审（Cici内核v0.3.0复审意见.md）落地。65 个测试全绿。 |
| `0.3.1` | 2026-12-08 | - VERSIONING.md 的里程碑表改为「已发布版本」表，只列真实存在的版本。 |
| `0.3.0` | 2026-12-08 | v0.2.0 复审（Cici内核v0.2.0复审意见.md）落地。49 个测试全绿。 |
| `0.2.1` | 2026-12-08 | - 备份脚本 scripts/backup.sh：git bundle（含全部分支与 tag，单文件可 git clone 恢复） |
| `0.2.0` | 2026-12-08 | 内核评审（Cici内核评审意见与可行方案.md）落地。骨架未动，只修正确性、返回顺序、 |
| `0.1.0` | 2026-12-08 | - 内核 cici/core/kernel.py：单线程多轮循环，run(Task) / resume(path) / request_stop() 三个入口。 |

## AgentUI（TUI 线，当前 v0.35.1）

| 版本 | 日期 | 更新说明 |
|---|---|---|
| `0.35.1` | 2026-12-31 | #31 复核补钉：`test_model_command_direct` 改走 `_tmp_env` + 配 key（不再读本机真 .env，CI 无 key 环境必红的问题修掉）；同类用例扫了一遍无别的漏网。测试 184。 |
| `0.35.0` | 2026-12-31 | #31 追评：`/model` 兜底窗口/价格加 `*` + 提示行；本地回环端点空 key 放行；`/login` 帮助文案修正。测试 184。 |
| `0.34.1` | 2026-12-31 | 没配 key 的平台模型不再出现在 `/model` 列表（过滤目录里 `has_key=false` 的条目；无目录时按平台/端点 key 过滤；空列表提示先配凭据）。 |
| `0.34.0` | 2026-12-31 | #31 复核：`/login` 只管端点/凭据（去掉 Ctrl+S、`*编号`、设默认；加 label、模型多选、删端点二次确认 + reload_model）；`/model` 显示 `（站点）模型 [family·窗口·价格]`（数据来自后端目录，不反推平台）、不写 .env 等 `model_changed`、裸名歧义报错；测试 183。 |
| `0.33.0` | 2026-12-31 | 顶栏显示当前模型 + 厂家（`◆ （DeepSeek 官方）deepseek-flash`）；`/model` 每个条目带厂家/站点标注（按实际走的平台给）；无 key 模型标 `— 无 key` 且拒绝切换/不写 `CICI_MODEL`；去掉 `Ctrl+S` 设默认（改用 `*编号`）；测试 181。 |
| `0.32.0` | 2026-12-31 | 多端点（#31 P1）：`/model` 合并 `CICI_ENDPOINTS` 端点模型（显示 `（站点）model`、发 `endpoint/model`、落盘 `CICI_MODEL`）；`/login` 自定义端点存端点记录 + `del <id>` 删除；`envfile.remove_var`；测试 177。 |
| `0.31.0` | 2026-12-31 | 凭证边界（#31 P0）：`models_fetch.check_endpoint_url`（https-only，http 仅 localhost）+ `redact`；`/login` 自定义端点 `c_url` 校验 + 首次向 host 发 key 前确认（`c_confirm`）；`envfile` 原子 0600 + fsync + `delete_var` / `write_vars`；测试 175。 |
| `0.30.0` | 2026-12-28 | 删除 hub 适配器：删 `adapters/hub.py`、`--adapter hub` 与 `--hub/--hub-token/--session/--workspace/--hub-kind` 参数、`tests/test_hub_adapter.py`；测试 177 → 172。 |
| `0.29.0` | 2026-12-28 | 新增 `adapters/hub.py`（`HubBackend`，`--adapter hub`）：连 `cici_hub` daemon（HTTP 发命令 + SSE 收事件），复用 `cici_bridge.translate_line` 翻译，SSE 断线按 `since` 重连；`--hub` / `--hub-token` / `--session` / `--workspace` / `--hub-kind`；`--adapter hub` 不需要 `--backend`；测试 172 → 177（`test_hub_adapter.py` 5 条）。 |
| `0.28.0` | 2026-12-28 | 回合 tok/s：`protocol` ask/done data 补可选 `usage`；cici bridge 适配器 `awaiting_input → ask` 透传 usage；`_last_usage` 从 ASK/DONE 取 usage，`_finish_turn` 收尾行追加 `in N / out N / X.X tok/s`（tok/s = completion_tokens / 回合耗时，无 usage 时格式不变）；测试 170 → 172（smoke +2；adapter 断言补 usage）。 |
| `0.27.2` | 2026-12-27 | 开发者模式进入警告 + 顶栏标记：`_refresh_mode()` 在 `dev` 开时追加红色 `⚠ 开发者模式`（通用/⚑ CTF 与团队/蜂群后）；`_toggle_setting("dev")` 打开时在 transcript 给红字警告（敏感文件 / 越界 / 完整环境变量 / API key 进记录 / 可配供应商，用完在 /settings 关闭），关闭时提示权限恢复默认限制；`on_mount()` 启动即开着则开场提醒一次；测试 168 → 170（smoke +2）。 |
| `0.27.1` | 2026-12-27 | `/settings` 开发者模式文案改成「放开全部限制：允许 agent 配置供应商（provider 工具）、读写 .env / 密钥等敏感文件、访问工作区外路径、子进程继承完整环境变量（含 API key）；key 会进对话记录，默认关」（配合 ctf v0.55.0 权限放开）；仅文案，测试 168 不变。 |
| `0.27.0` | 2026-12-27 | `/login` 自动拉模型：新增 `models_fetch.fetch_models`；自定义端点填完 URL+key 后台 GET `/models` 弹模型菜单选默认（失败退回手输 CICI_MODEL），预设平台保存 key 后也试拉（失败维持已保存完成）；`/settings` 加第五项 `dev`「开发者模式」（默认关，打开后 bridge 挂 `provider` 工具，key 会进对话记录）；`settings.DEFAULTS` 加 `dev: false`；测试 161 → 168（models_fetch 4 + smoke 3）。 |
| `0.26.0` | 2026-12-27 | 鼠标增强：新增 `clipboard.py` 系统剪贴板读写兜底（Windows/WSL PowerShell、macOS pbcopy/pbpaste、Wayland wl-paste/wl-copy、X11 xclip；失败不抛）；划选文本松开鼠标即自动复制（OSC 52 + 系统剪贴板兜底，`#tip` 闪现 `✓ 已复制 N 字`）；右键粘贴剪贴板到当前输入框（`ChatInput` 光标处插入 / `HistoryInput` 追加 / 无焦点则主输入框），空剪贴板给提示；`Ctrl+C` 复制照旧；测试 154 → 161（clipboard 4 + smoke 3）。 |
| `0.25.1` | 2026-12-27 | 命令候选 `Enter` 直接执行当前高亮项（`/he` + Enter → `/help`；`/` + ↓ + Enter → `/clear`）；输入框上方新增 `#tip` 功能提示行每 6 秒轮播一条（`FEATURE_TIPS`：/ctf、/team、/multi、/model、/mcp、/resume、/settings、/step、/login、/reload）；`/settings` 加第四项 `tips` 提示轮播（默认开，关掉清空 #tip 并暂停定时器，纯 TUI 设置不同步给 bridge）；去掉 Ctrl+J 换行（与 Shift+Enter 重复，Ctrl+J 不再插换行）；测试 150 → 154。 |
| `0.25.0` | 2026-12-27 | `/ctf [on|off]` 命令（发 `{"type":"ctf","on":bool}`；无参切换）、顶栏 `#mode` 当前模式（合并原 team/ctf 徽标：`通用` / `⚑ CTF`，协作时追加 ` · 团队` / ` · 蜂群×N`）、`READY.ctf_mode` 同步本地状态；`protocol.encode_ctf` / `backend.set_ctf` / subprocess_jsonl 写行；测试 144 → 150。 |
| `0.24.5` | 2026-12-27 | 性能（ChatGPT 6.3 Astra 改）：`parse_event` 单次解码；流式分片 50ms 合并刷新 + `_end_stream`；spin timer 空闲暂停；滚动跟底判定；`Ctrl+End` 回底部；`runs_list` scandir + 按需读 JSON；输入历史去重/上限 200/草稿恢复。测试 137 → 144（+7 `test_perf_0245.py`）。 |
| `0.24.4` | 2026-12-24 | `/settings` 开 Agent Team 即进入团队模式：`_toggle_setting("team")` 与 READY 同步 `_team_mode = bool(settings.team)`（顶栏 badge 照旧）；settings 项说明改「打开即进入团队模式（= /team on）…最多 8 个」；`/team` 无参照旧切换；测试 135 → 137。 |
| `0.24.3` | 2026-12-24 | `/team` 去掉手动派发：只留无参切换 / `on` / `off` / `status` / `cancel`，其他参数只显示用法提示（不发 `team` spawn 请求）；COMMANDS/settings 文案改「主 agent 自己分派队友」；删 `TEAM_ROLES`；`backend.team_spawn` / `encode_team` 保留协议兼容；测试 133 → 135。 |
| `0.24.2` | 2026-12-23 | 修 Windows `/reload` 失效：`_reexec` 的 `os.execv` argv 固定为 `python -m agentui`（无空格无引号），原参数 JSON 经环境变量 `AGENTUI_RELOAD_ARGS` 传给新进程，`main()` 取出即清并还原 argv（Windows CRT 不再拆坏带引号的 `--backend`）；测试 131 → 133。 |
| `0.24.1` | 2026-12-23 | 修 cici 适配器丢 speaker：`translate_line` 的 assistant / tool 保留 `speaker` 字段 → `/team` 群聊里队友发言（`◆ verify#0`）不再消失/被并进主 agent 气泡；`reasoning` 行不再当灰字打印；测试 127 → 131。 |
| `0.24.0` | 2026-12-23 | `/settings` 加 `computer_use`「Computer Use（窗口操控）」（默认关）：`settings.DEFAULTS` 加 `computer_use: false`，菜单第三项；打开后 bridge 给 agent 挂 `window` 工具（仅 Windows，会动鼠标键盘）；测试 125 → 127。 |
| `0.23.0` | 2026-12-24 | `/team` 改群聊模式：`/team`/`on`/`off`/`status`/`cancel`/`<角色> <任务>`；删除无参角色菜单与任务输入阶段；`team_mode` / `team_cancel` 后端接口；assistant/tool 带 speaker 时显示 `◆ recon#0` 且不污染主流式；READY 重置团队模式；测试 120 → 125。 |
| `0.22.1` | 2026-12-24 | 顶栏右上角 `agent team` 标记：`/settings` 打开 `team` 时显示（`#team` + `.teambadge`），`on_mount` / `_toggle_setting("team")` / READY 同步后刷新；文案统一为「Agent Team」；测试 117 → 120。 |
| `0.22.0` | 2026-12-24 | `/settings` 新增 `team` 开关（默认关，持久化）：未开启时 `/team` 只提示不发请求、无参不弹角色菜单；任务输入阶段被关提示已取消；`settings.DEFAULTS` 加 `team: false`；测试 114 → 117。 |
| `0.21.0` | 2026-12-24 | `/team` 智能体团队命令：无参弹 6 角色菜单 → 输入任务；`/team <角色> <任务>` 直接派；`/team status` / `/team off`；`protocol.encode_team`、`Backend.team_spawn/team_status/team_off`、`SubprocessJsonlBackend` 透传；测试 108 → 114。 |
| `0.20.0` | 2026-12-24 | `/mcp` 命令查看 MCP 状态：发 `{"type":"mcp"}` 给后端，bridge 回一条 status 显示（配置 / server / 工具 / 是否挂出 / 错误）；`protocol.encode_mcp()`、`Backend.query_mcp()`（默认 no-op）、`SubprocessJsonlBackend.query_mcp()`；测试 105 → 108。 |
| `0.19.0` | 2026-12-24 | 顶栏右上角计时：忙线中实时显示当前回合计时（`✳ 思考 12s` → 首段输出后自动切 `✳ 输出 35s`，结束或等用户输入时清空）；`_spin` 改按 `_busy` 驱动，streaming 不再停表；transcript 的「思考中…」行行为不变；测试 102 → 105。 |
| `0.18.0` | 2026-12-24 | TUI 多行输入：`ChatInput(TextArea)` 替换输入框（Enter 发送 / Ctrl+J·Shift+Enter 换行 / 行尾 `\` + Enter 续行 / 粘贴多行，最高 8 行自适应高度）；`/login` 贴 key 切独立 `#secret` 单行遮蔽输入（TextArea 无密码模式）；composer 高度 auto；协议/命令/菜单不变；测试 97 → 102。 |
| `0.17.2` | 2026-12-24 | app.py 瘦身（内部重构，行为不变）：menus.py 通用选择菜单（/resume /model /settings 共用一套渲染/移动/输入协议）+ update.py 更新检查；app.py 1300 → ~1058 行；测试 89 → 97。 |
| `0.17.1` | 2026-12-23 | `pyproject.toml` 补 `license = { text = "MIT" }` 与 `[project.urls] Repository`；README 末尾补 MIT License 行；逻辑/测试不变（89）。 |
| `0.17.0` | 2026-12-21 | `/model [名字]` 运行中切换本会话模型：`encode_model` / `set_model`；无参弹模型菜单（有 key ✓、无 key —、当前 ●，↑↓/数字/Enter，q/Esc 取消）；READY 同步 `_model`；89 测试。 |
| `0.16.0` | 2026-12-21 | TUI 插话 / 提早发送：忙线时输入框保持可用，`_submit` 不再拒绝，消息立即发送给后端（显示 `↪ …（已发，下一步生效）`），不动 `_busy`/`_t0`/spinner；协议新增 `user_input` 事件（不再降级 log），`_route` 显示「已插入对话」；`esc` 仍是中断；86 测试。 |
| `0.15.0` | 2026-12-21 | `/reload` 原地重启 TUI：`os.execv` 换进程映象（窗口不关、同 pid/控制台，原命令行参数重放，新代码/设置立即生效）；与 `/restart`（只重启后端）区分，`/update` 后 `/reload` 即生效；83 测试。 |
| `0.14.1` | 2026-12-21 | 占位符 key 视为未填：`envfile.is_placeholder()` + `_login_ready` 过滤（含 custom 的 `all(...)`）；`/login` 菜单没填真 key 显示 `—` 而不是 `✓`；80 测试。 |
| `0.14.0` | 2026-12-20 | 更新检测三态 + 不静默 + 非 git 兜底：`git_check_update` 返回 `(behind/current/error, n, detail)`（非交互 fetch、无 upstream 用 `ls-remote` 比对）；顶栏 `⬆` 标记（`/update` 成功清除）；error 显示一行 dim 原因；非 git / 没装 git 时 `remote_version()` 抓 GitHub raw 对比本机版本；78 测试。 |
| `0.13.1` | 2026-12-20 | `/settings` 的 self_tools 描述更新为「update_tools / save_skill 自己改工具与技能」；逻辑不变，74 测试。 |
| `0.13.0` | 2026-12-20 | `/settings` 菜单（self_tools 开关）+ `~/.cici_tui_settings.json` 持久化工具集；protocol `setting`/`tools`、`TOOLS` 事件、`set_setting`/`set_tools`；READY 同步；74 测试。 |
| `0.12.0` | 2026-12-20 | 显示引擎名和版本：`ready` 可选 `engine`/`engine_version` → 顶栏 `#engine` + ready 系统行；默认标题改 `Cici AgentUI`（`--title` 可覆盖）；68 测试。 |
| `0.11.1` | 2026-12-20 | 桌面入口带 icon：`assets/cici-icon.ico`（16/32/48/64/128/256 多尺寸，build_tui.py 可重生成）；`setup.ps1` 创建桌面 `Cici TUI.lnk`（`-NoShortcut` 可跳过，install.ps1 透传）；64 测试。 |
| `0.11.0` | 2026-12-20 | `/resume` 无参弹会话选择菜单：`list_runs()` 按 mtime 倒序列 `runs/`（滚动窗口 6 行+提示），`↑↓`/数字/Enter 选、`q`/Esc 取消、其他文本按 tag 容错；带参 `/resume <tag>` 仍直连；64 测试。 |
| `0.10.2` | 2026-12-20 | 命令候选列表改滚动窗口（`SUGGEST_VISIBLE=6`，`suggest_window()`，上下还有 N 条提示，高亮项留在窗口内）；60 测试。 |
| `0.10.1` | 2026-12-20 | TUI 接入 cici icon：欢迎页 LOGO_BIG + 顶栏 LOGO_SMALL；`cici_agentui/assets/` 入库（svg、透明/深底多尺寸 png、build_tui.py、preview.png），README 顶部加 icon；58 测试。 |
| `0.10.0` | 2026-12-20 | `/resume <tag>` 续跑已有 run、protocol `{"type":"resume","tag":"…"}` + `encode_resume`、`Backend.resume` / `SubprocessJsonlBackend.resume`；58 测试。 |
| `0.9.0` | 2026-12-20 | 多 solver 并行：`/multi <N\|off>`、protocol `{"type":"multi","n":N}` + `encode_multi`、`Backend.set_multi` / `SubprocessJsonlBackend`；56 测试。 |
| `0.8.2` | 2026-12-19 | 修 0.8.1：process-exit 提示改 `/restart`、输入框不再置灰（原来 `/new` 不存在且按钮被禁）；55 测试。 |
| `0.8.1` | 2026-12-19 | 子进程 EOF 后 `proc.wait` 取退出码并放进 DONE（process-exit, code）；TUI 收到后显示「会话已结束（reason=…）；输入 /new 重新开始」并置灰输入框；55 测试。 |
| `0.8.0` | 2026-12-19 | 启动时后台 `git fetch` 检查新版，落后提示 `/update`（`AGENTUI_NO_UPDATE_CHECK=1` 可关）；55 测试。 |
| `0.7.2` | 2026-12-19 | Ctrl+C 还给输入框复制（移除 app 级绑定）；退出改为 Ctrl+Q / 空闲 esc×2 / `/quit`；51 测试。 |
| `0.7.1` | 2026-12-19 | 修 `/login` 默认平台判定：`platform_for_model` 按 ctf 同规则先看官方 key（glm/kimi/minimax），避免 ● 落在百炼；48 测试。 |
| `0.7.0` | 2026-12-19 | 新增 `/login`：平台菜单配置 API key 写入 `ctf/.env`（5 家官方/聚合 + 自定义），Ctrl+S / `*编号` 设默认 `CICI_MODEL`；47 测试。 |
| `0.6.0` | 2026-12-19 | 输入 `/` 弹出命令候选（实时过滤、↑↓ 选择、Tab 补全、Esc 关闭）；`HELP_TEXT` 由 `COMMANDS` 生成；39 测试。 |
| `0.5.0` | 2026-12-19 | 新增 `/update`：在 TUI 里 `git pull --ff-only` 更新仓库（后台线程 + 结果显示，重启生效）；33 测试。 |
| `0.4.0` | 2026-12-19 | `/step <N\|off>` 临时设步数上限；protocol 加 `{"type":"budget"}` + `encode_budget`；`Backend.set_budget`；30 测试。 |
| `0.3.1` | 2026-12-19 | 修 TUI 输入框/提示条不可见：composer/footer 高度补上 border-top 占行（27 测试）。 |
| `0.3.0` | 2026-12-19 | cancel 接通 cici bridge（软停、结束会话）；done 行显示耗时/成本；`--adapter cici` 默认 cwd 指向 `ctf/`；26 测试。 |
| `0.2.0` | 2026-12-19 | 通用终端聊天前端 `cici_agentui/`（Textual，淡蓝×淡紫）：protocol / Backend 接口 / 适配器（demo、通用 JSONL、cici bridge）/ app / widgets；23 测试。含审核修复：ask 解锁、cici 字段翻译、↑↓ 历史、ERROR 清理、挂载竞态。 |

---

## 沙箱 Sandbox（cici_sandbox 线，当前 v0.3.0）

| 版本 | 日期 | 更新说明 |
|---|---|---|
| `0.3.0` | 2026-12-28 | 分离 worker 与任务身份，增加 seccomp 策略、输入消费与按天清理；截断判失败，改进 Docker 报错与清理反馈。需重建镜像。 |
| `0.2.0` | 2026-12-27 | 增加有界 Docker 管道处理、输出超限校验、image / memory 配置校验、无网络本地镜像执行、进程中断回收与输入路径竞态检查；新增 19 条测试（共 32 条，含 1 条可选 Docker 集成用例）。 |
| `0.1.0` | 2026-12-27 | 独立通用 Docker 任务沙箱（新版本线）：一次性运行 Shell/Python（`python -m cici_sandbox build|run` 或 `from cici_sandbox import run_once`）；断网 `--network=none`、只读 rootfs、`--cap-drop=ALL`、`no-new-privileges`、pids/memory/cpu/ulimit 限制、`/work`+`/tmp` tmpfs 不挂宿主目录；输入只从 `input/` 显式选取（`--file`），只在零退出时把清单里的普通文件导出到 `output/<run_id>/`；worker 用 `dir_fd`+`O_NOFOLLOW` 落盘，JSON 协议有界（8MB 输入 / 4MB 导出 / 128KB 流 / 0.1–60s）；宿主仅依赖标准库 + Docker CLI，不导入 Cici；`cici_sandbox/tests` 13 条（12 纯函数 + 1 Docker 集成 skip）。 |

---

## Lite（cici_lite 线，当前 v0.2.0）

| 版本 | 日期 | 更新说明 |
|---|---|---|
| `0.2.0` | 2026-12-28 | `--jsonl` 协议（`cici_lite/jsonl.py`：stdin `user/cancel/budget/exit`；stdout `ready` / 内核事件 / `finished` / `fatal`）供 `cici_hub` 当被管子进程；测试 30。 |
| `0.1.0` | 2026-12-28 | 新建极简单工具长对话 Agent：只有 bash；v2.0.0 自包含派生内核；多轮历史、自动压缩、Ctrl+C / Esc 软停、JSONL transcript 与 `--continue`；标准库 REPL + 可选单文件 Textual TUI；27 条离线测试。 |

---

## Hub（cici_hub 线，**已删除** 2026-12-28：实践没用起来，整条版本线移除，见 ctf v0.56.9）

| 版本 | 日期 | 更新说明 |
|---|---|---|
| `0.3.1` | 2026-12-28 | 外部会话看不到的根因修掉：`/api/health` 带 `features`、`POST /api/shutdown`、`start-hub.ps1` 旧 daemon 自动重启、控制台顶栏显示 daemon 版本并在过旧时提示、CLI `list` 默认带外部会话（`--no-external`）；web 状态页改浅色主题。测试 41（hub）+ 9（hub_tui）。 |
| `0.3.0` | 2026-12-28 | 外部会话发现：`discover.py` 只读扫 `ctf/runs`、`cici_lite/runs` 列 `ext:<kind>:<tag>`（`GET /api/sessions?external=1`、`/api/external/<kind>/<tag>`），TUI/CLI 自己开的会话在 hub 控制台可见（`ext·running/done/idle`，只读：Enter 看摘要+产物文件，不能接入/删除）；测试 40（hub）+ 8（hub_tui）。 |
| `0.2.0` | 2026-12-28 | 让 hub 干 TUI 干不了的事：批量任务队列（`/api/jobs` + `batch/jobs/job/job-cancel/job-rm`，按并发调度、落盘续跑、SSE）；`cici_lite --jsonl` 接入（`adapters/lite.py` 子进程驱动）；治理（`--max-sessions` / `--idle-kill` / `--session-timeout` / `--prune-dead` + `reap_once`）；通知（`--notify-cmd` / `--notify-webhook`：answer / session_end / job_done）；统计 v2（三类产物 + by_kind/by_model/by_challenge/by_day）；多端 `attach` / `rm`；状态页升级任务看板；独立 hub 控制台 TUI `cici_agentui/hub_tui/`（`python -m hub_tui`：会话/任务总览、批量跑题、新建会话、Enter 接入聊天；agentui 本体不动 0.29.0）；测试 37（hub）+ 7（hub_tui）。 |
| `0.1.0` | 2026-12-28 | 新建 Cici 控制面（独立版本线 `hub-v0.1.0`）：常驻本地 daemon，登记 / 启停会话子进程（ctf bridge）、SSE 事件总线（bridge 原始 JSON 行 + seq）、只读扫描 `ctf/runs` / `cici_lite/runs` / `cici_sandbox/output` 与聚合统计；HTTP API + SSE + `/` 极简状态页；非回环 host 无 token 拒绝启动、`/api/*` Bearer 校验、产物白名单与路径穿越拒绝；CLI `serve/list/new/send/interrupt/logs/runs/stats/stop/health/open`；TUI 经 `--adapter hub` 复用；`cici_hub/tests` 15 条（registry / runs / api / bridge adapter / 隔离性）。 |

---

## 仓库结构（2026-12-17 重组）

仓库根即 `ccagent/`（`.git` 迁入）；项目按目录分。

| 目录 | 内容 |
|---|---|
| `core/` | 内核源码 + 20 个历史版本 + 补丁 + 审核文档 |
| `core/Cici-core-v2.0.0/` | Cici-core v2.0.0（自主维护，对齐 Pi 风格；原版 v1.7.1 不动） |
| `ctf/` | CTF 版 Cici（当前 v0.64.0） |
| `forensics-kit/` | 取证版工程包（MCP 工具层 + 提示词 + 校验器） |
| `cici_agentui/` | 通用终端聊天前端（Textual，当前 v0.35.1） |
| `cici_sandbox/` | 独立通用任务沙箱（Docker，当前 v0.3.0） |
| `cici_lite/` | 极简单工具长对话 Agent（REPL / 可选 Textual TUI，当前 v0.2.0） |
| `scripts/` | 一键准备 / 启动 / 安装（`setup.ps1` / `start-tui.ps1` / `start-lite.ps1` / `setup.sh` / `install.ps1` / `install.sh`） |
| `tests/` | ctf 测试（629 unittest + 373 pytest）+ fuzz + 出题脚本 |
| `docs/` | 工程文档（KERNEL / TOOLS / CLI / CHANGELOG / GAPS / 观察 / 报告） |
