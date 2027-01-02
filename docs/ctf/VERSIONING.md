# 版本与改动记录规范

## 版本号

`MAJOR.MINOR.PATCH`，当前处于 `0.x` 阶段：

| 递增 | 触发条件 |
|---|---|
| `MINOR` | 新增能力：新工具、CLI、模式分档；或**破坏内核接口**（构造函数 / `dispatch` 契约 / 事件字段 / JSONL 格式） |
| `PATCH` | 修 bug、调 prompt、补文档、内部重构（不影响对外契约）。**bugfix 一律走 PATCH，不升 MINOR** |
| `MAJOR` | 只在第一个稳定版发布时到 1（内核接口 / JSONL 格式冻结） |

版本号唯一来源：`cici/__init__.py` 里的 `__version__`。其他地方不硬编码。

## 每次改动的固定动作

1. 改代码
2. 改 `cici/__init__.py: __version__`
3. 在 `CHANGELOG.md` 顶部加条目（新增 / 变更 / 修复 / 移除，一句话说清**为什么**）
4. 提交：`git add -A && git commit -m "type(scope): subject"`
   - `type`：`feat` / `fix` / `docs` / `refactor` / `test` / `chore`
   - 例：`feat(tools): 增加 exec 工具与输出截断落盘`
5. 打标签：`git tag v0.x.y`
6. 跑一致性检查：
   - 校验 `__version__` / CHANGELOG / VERSIONING 表 / git tag 四者一致
   - 不一致就不算发布完成（这条是本轮漏记 v0.6.0 之后加的）
7. 备份：`bash tests/ctf/scripts/backup.sh`
   - 产出 `Cici-<时间>-v<版本>.bundle`（单文件含全部分支与 tag，可 `git clone` 完整恢复）
   - 同时打包文档明文副本，脱离 git 也能直接看
   - 自动 `git bundle verify` 校验，保留最近 10 份
   - 默认落在 `/mnt/d/piwork/_backups/Cici`，可用 `CICI_BACKUP_DIR` 改

   > 备份目录**必须在仓库之外**，否则坏盘 / 误删时会和源码一起没。
   > 恢复验证：`git clone <bundle> Cici-restored`

一次改动一条 CHANGELOG，不改历史条目。

## 版本与里程碑对应


## 已发布版本

| 版本 | 内容 |
|---|---|
| `0.1.0` | 内核：循环、事件、预算、JSONL、resume、宽松解析（无工具） |
| `0.2.0` | 内核评审修正：判据切片、早退顺序、伪调用护栏、自愈、JSONL v1、计费拆分、before_call 契约 |
| `0.2.1` | 备份脚本（`git bundle` + 文档明文）与备份策略 |
| `0.3.0` | 复审修正：计费盲区止损、before_call 内容身份判据、compacted/healed 落盘、resume 自动播种 |
| `0.3.1` | 删除预先分配的未来版本号 |
| `0.4.0` | 压缩三件套：判据视图 `run_tail`、`prune+append`、`checkpoint` 快照；外加 D1–D6 六条小契约 |
| `0.4.1` | 收口验收三条：压缩超支当场停、`external_usage` 补缓存/思考字段、跨 run 判据边界写进文档 |
| `0.4.2` | 代码审核修正：伪调用回填 `tool_calls`、`keep_last` 与 `prune+append` 解耦、done 只记一次、Recorder 失败不静默、`FormatError` → fatal、`max_retries=0` 语义 |
| `0.4.3` | 代码审核修正：合成 id 跨进程唯一、`<tool_call>` / `Action:` 参数形状、多孤儿插入顺序、`stagnation_window` 负数 |
| `0.4.4` | 模块化重构：内核收进 `cici/core/`，`cici/__init__.py` 只做再导出；测试迁到 `tests/core/` |
| `0.5.0` | 工具层：`exec` / `read_file` / `write_file` / `list_dir` + 输出渲染（截断/二进制/环境脱敏） |
| `0.5.1` | 工具层审核修正：溢出立即 kill、环境白名单、密钥文件拒绝、大文件流式、自动 artifact、二进制 hexdump |
| `0.5.2` | 工具层复审修正：拒绝清单按路径段（目录型密钥包）、artifact 外部提示、删 dead 参数、deny 贯通、序号 regex |
| `0.5.3` | 工具层 nit 收口：拒绝清单大小写不敏感、去静默绕过、`secrets` 不默认拦、写文件 20MB 上限 |
| `0.6.0` | 新增 driver 层（判据 / prompt / writeup）+ `Result.metrics` 步间隔；判据默认精确匹配 |
| `0.6.1` | `make_check` / `find_flag` 合并、`step_intervals.py`、出题自检清单、三档对照结论（通用知识无效） |
| `0.6.2` | 结论精修（B≈A 源于 KP bypass，非「知识无用」）、16 个 run 的完整步间隔表、数据质量规则 |
| `0.6.3` | misc5（KP-resistant）三档对照 + 弃用 glm（默认 qwen4-max / deepseek-flash） |
| `0.6.4` | 成本口径修正：按官方价目（qwen4-max 10/2/30），历史成本重算（旧 0.71 → 真实 2.73 元） |
| `0.6.5` | 默认模型改为 `deepseek-flash`（成本优先），`qwen4-max` 降为难题专用 |
| `0.7.0` | 新增 CLI：`run` / `batch` / `compare` / `report` / `resume` + `challenge.yaml` 规范 |
| `0.7.1` | 供应商体检收进 CLI（`cici probe`），`scripts/probe.py` 改为薄包装 |
| `0.7.2` | CLI 审核修正：hint 名落地、缺 key 报错可诊断、`repeats` 真循环 + 标准差、glm 价格 |
| `0.7.3` | CLI 验收修正：环境变量合并、compare 用 hint 名、dry 算成本上限、**workspace 排除 challenge.yaml**（泄露答案） |
| `0.7.4` | 泄漏从结果反查（`scan_for_leak`）、run 目录撞车报错、老数据 hint 标 `?`、dry 报估算 |
| `0.7.5` | `scan_for_leak` 分块扫描（大文件不 OOM）；核实 `--force` 已接入 |
| `0.7.6` | misc5 三档 × 两模型 × 3 repeats（18 组）实跑数据：C 显著、B 被方差盖过 |
| `0.7.7` | `repeats` 按 hint 档分（A5/B3/C2）+ `cost_saved_by_cache` 指标 |
| `0.7.8` | misc6（LSB）+ misc7（私有协议）出题与实跑：hint 在三个领域无优势 |
| `0.7.9` | misc8 组合链实跑：B 档平均零收益、C 档稳定有效；hint 库应改为脱困兜底 |
| `0.7.10` | 首个失败样本暴露两缺陷：空答复判 `fatal`、`metrics` 封口最后一步 |
| `0.7.11` | LLM 硬超时（慢速流式 608s 的补丁）+ code-hygiene 三条 + Welch 复算 |
| `0.7.12` | misc9（容器 + 假 flag 陷阱）：首次 5 次步数耗尽；出越界访问警告 |
| `0.7.13` | 新增 `cici bench` 回归基准（26 组基线、三条退化判定、退出码可接 CI） |
| `0.7.14` | 新增停滞观测 `stagnation_threshold`（命令特征相似度中位数，抓「同思路不同写法」） |
| `0.7.15` | `get_hint(scope)` 工具 + `hint_library` / `hint_budget` + `hints_used` 记录 |
| `0.7.16` | misc10 reverse-lite：工具链 hint 首次显著（qwen B−A = −2 步，sd 0） |
| `0.7.17` | 清理误提交的空文件 + 补齐 12 份未归档的审核/分析/决策 |
| `0.7.18` | 动态脱困注入 `escape_after`：misc9 A 档 0/3 → 3/3，成本 −57% |
| `0.7.19` | PTY 会话层 + misc11 ret2win + `expect_sha256` 哈希判据 + `suspicious` 越界记录 |
| `0.7.20` | 防找答案：flag 只进 PTY 子进程环境 + 跑题时隐藏 `challenges/` `.env` |
| `0.8.0` | **交互式对话**：`Kernel(inbox, interactive)` + `cici chat`（模型答完等用户下一句） |
| `0.8.1` | **fuzz 首跑修 7 处健壮性缺陷**（畸形 usage / 消息不再崩），78000 次 0 发现 |
| `0.8.2` | fuzz 补交互式覆盖（第 14 个 target），84000 次 0 发现 |
| `0.8.3` | 按外部分析报告修 P1（伪调用嵌套参数被截断）+ P2 + 导出补全 |
| `0.8.4` | 并入外部分析报告的 373 项穷尽测试（217 → **590**） |
| `0.8.5` | Windows 兼容（PTY 降级）+ `cici bridge`（桌面端 JSONL 桥） |
| `0.8.6` | 思考过程落盘（`reasoning` 事件，只进记录不进历史） |
| `0.9.0` | **技能系统**（`skills/*.md` + list_skills/use_skill）+ **工具层重构为注册表**（129 → **236** 测试） |
| `0.9.1` | 打包适配：`CICI_ROOT` + `skills_dir()` + 修两处裸 `ROOT`；MCP 接线暂时移除 |
| `0.10.0` | MCP 接线回 runner；修 Windows exec 引号双重转义；测试 Windows 适配（627 通过）；删 exe 打包与 Rust；仓库迁入 `ccagent/` |
| `0.11.0` | `py` 常驻解释器工具（跨调用保状态）；修哨兵 bytes 比对 / 读线程早退 / 驱动丢行三个 bug |
| `0.12.0` | `elf_evidence` ELF 静态证据采集（vendored pwnkit evidence 层）；修 is_binary UTF-8 边界误判、evidence target 路径泄漏 |
| `0.13.0` | 工具按题型启用（基础 4 个 + challenge.yaml `tools:`）；`session_*` → `session(action)`、`list_skills`/`use_skill` → `skill(name)` |
| `0.14.0` | `http` 工具（cookie 跨调用持久）；web1 题（未签名 cookie + X-Forwarded-For 伪造）；修 misc11 YAML 引号 + 全题 load 回归 |
| `0.15.0` | challenge.yaml 新增 `flag` 字段（只用于 CICI_FLAG 注入）；修 misc11 只存 sha256 导致 vuln 拿不到 flag |
| `0.15.1` | 修 v0.13 起 `RunSpec.tools` 缺失导致 run/batch/bench 跑不起来；bench 补传 hints/escape；回归验证（misc1/5/10/11、web1） |
| `0.16.0` | 新增 crypto1（RSA 小公钥）+ crypto2（two-time pad）+ 2 条 crypto 技能 |
| `0.16.1` | 对外发布前修补：misc11 vuln 补可执行位（100755）+ MIT LICENSE + 忽略 `.cici-hide-*` |
| `0.17.0` | bridge 协议加 `{"type":"cancel"}`（kernel.request_stop 软停，会话结束）；`_stdin_reader` 加 on_cancel + 单测 |
| `0.17.1` | 补「API key 设置」文档；修 `.env.example` 的 `CICI_API_KEY=TOKEN` 有效行坑；setup 脚本提示语 + 回归测试 |
| `0.17.2` | bench 基线 v2：删 glm-5.4、补 misc11/web1/crypto1/crypto2、更新 misc1-A（只改 tests/ctf/profile/bench_baseline.json） |
| `0.18.0` | 默认不设预算上限（`Budget.steps=None`）；删 14 题 budget 块；`run` 加 `--steps/--cost/--seconds`；bridge budget 消息 + TUI `/step`（agentui v0.4.0） |
| `0.19.0` | 多平台直连（glm/kimi/minimax 有官方 key 才直连）+ `CICI_BASE_URL`/`CICI_MODEL` 生效；chat/bridge 默认模型取 `CICI_MODEL`；TUI `/login`（agentui v0.7.0） |
| `0.20.0` | `challenge.yaml` 支持 `stagnation_threshold` / `stagnation_window`；`--stagnation` 默认用 yaml；提示词松绑（多工具 / 卡住换思路）；新技能 `packed-riscv-re` |
| `0.21.0` | 收编 ljagiello/ctf-skills 的 ctf-web / ctf-forensics / ctf-pwn（MIT）+ 转换脚本 + THIRD_PARTY_NOTICES + 全技能加载测试 |
| `0.22.0` | `exec` 新增 `wsl: true`（Windows 上调 WSL 的 Linux 工具链，工作区路径自动映射 `/mnt/<盘符>/…`）+ Windows 时 system prompt 告知 |
| `0.23.0` | 新可选工具 `disasm`：自动降级反汇编（capstone → llvm-mc → llvm-objdump → objdump），`arch=auto` 判 ELF e_machine，文件偏移切片 + limit |
| `0.24.0` | 脱困提示可重复 + 升级（`max_times=3` / `cooldown=8`，文案带第 N 次）；`SYSTEM_PROMPT` 指引反汇编优先用 `disasm` |
| `0.25.0` | 自适应脱困（行为反馈式）：`escape_after` state 加 `last_tool`；换工具即静默收工，没换则升级措辞并点名工具 |
| `0.26.0` | `escape_skill` 脱困自动带技能正文（≤2KB 小技能）+ `Kernel(after_dispatch=...)` 钩子 + `annotate_tool_result` 工具结果卡住特征自动注记 |
| `0.27.0` | 对齐 Pi：推理链回传（reasoning_content）+ thinking/effort + SSE 流式 + Compactor 上下文压缩 + 工具并行 + length 保护；提示分段零策略（工具 SNIPPET/GUIDELINES、tool_meta）；14 题 README 四段化 |
| `0.28.0` | 交互式会话命中 success 只标记并广播 `solved` 不结束；bridge 仅 `--check` 时设判据；TUI 子进程退出带 code 并显示会话结束 |
| `0.28.1` | 修 TUI process-exit 提示（`/new` → `/restart`、不再禁用输入框）；`events.KINDS` 补 `solved` |
| `0.28.2` | 按 v0.27 实测回退：`replay_reasoning` 默认关（`CICI_REPLAY_REASONING=1` 可开）；越界特征 `sensitive_hits` 抹掉自己的 workspace 路径（修 /runs/ 误报） |
| `0.29.0` | `--steps 0`/负数 = 不限；`reasoning_effort` 正式参数（参数 > env > high，CLI `--reasoning-effort`）；summary 加 `reasoning_chars_total/avg`；题目级 `thinking_hint` |
| `0.30.0` | 根因三改：py 解释器 `CICI_PY > which python3 > which python > sys.executable`（探活）；默认工具只挂 `exec`（`files` 可选挂文件三件套）；工具输出硬上限 1500+500 字符（env 可调）+ evidence 落 artifact；补 chat/bridge/resume `--steps<=0` 一律不限与 summary `reasoning_effort` 仅思考供应商记录 |
| `0.30.1` | 修同 run 路径误报：`sensitive_hits` 增加 `own_root`，先抹掉本次 `runs/<tag>` 再抹 workspace；读自己的 artifacts 不再算越界，别的 run 仍命中 |
| `0.31.0` | 确定性：`system_prompt(cwd_alias=...)` + runner 固定别名 `.cici-work`（symlink / Windows mklink /J，失败退回真实路径，`CICI_CWD_ALIAS=0` 可关）+ 可选 `--temperature`（run/batch，summary 记录） |
| `0.32.0` | prtseek 对照：L1 重复失败硬拦截（`repeat_block_after=3`、`tool_blocked`）；L2 每 8 次工具结果阶段复核；L3 非交互连续 3 次无证据答完 → `stalled`；C 压缩成功后注入宿主状态（`state_facts` / `## 已失败路线`） |
| `0.33.0` | 对齐 Pi 交付包：工具输出 50KB/10KB + grep 提示；`<model>` 去 provider 稳前缀；默认开 thinking 回传（`CICI_REPLAY_REASONING=0` 可关）；同时收入 `core/Cici-core-v2.0.0`（v2.0.0） |
| `0.33.1` | 移除实验版 ctf_lite / scripts_lite / tests/ctf_lite（已全部回迁 ctf；无行为变化） |
| `0.34.0` | `cici bench --hint` 档位过滤 + `--save` 只合并本次组合（保留未跑组）+ bench 基线 v3（v0.30–v0.33 改动后 14 题 deepseek-flash A 档回归，misc2 加 `files`） |
| `0.35.0` | 预算耗尽收尾（对齐 prtseek worker.go:156）：steps/tokens/cost/seconds 撞线先做一次不带工具的纯文本 wrapup（`budget_wrapup` 可关；交互式跳过；收尾含 flag 可转 success；`budget` 事件新增 `limit=wrapup_failed`） |
| `0.36.0` | 多 solver 并行（对齐 prtseek chat.go:131）：`run` / `bridge --multi N` + TUI `/multi <N\|off>`，默认关；方向卡、独立 tag/别名/workspace、cost 按 C/N，先出 flag 即软停其余；`runs/multi-<tag>.json` |
| `0.37.0` | bridge 每次会话新建工作区：`--workdir` 变模板目录（默认拷到 `runs/<tag>/workspace`，会话内多轮共用）；`--in-place` 回旧行为；`ready.workspace` 指向新会话目录 |
| `0.38.0` | TUI `/resume <tag>`：bridge stdin `{"type":"resume","tag":"…"}` 切到已有 run 续跑（`_load_resume` + 重建 kernel.resume；被切走会话不 emit finished / 不发旧 done，改发 loaded status；tag 不存在 fatal 不退出）；agentui v0.10.0 |
| `0.39.0` | TUI 显示引擎名和版本：bridge `ready` 增 `engine`/`engine_version`（向后兼容可选字段）；AgentUI v0.12.0 顶栏/ready 行显示引擎、默认标题 `Cici AgentUI` |
| `0.40.0` | TUI `/settings` + 工具集持久化：bridge `--tools` / `update_tools` 自改工具 / stdin `setting`·`tools` / `ready.settings`·`tools` / `tools` 事件；`~/.cici_tui_settings.json` 存设置（AgentUI v0.13.0） |
| `0.40.1` | `start-tui.ps1` 自动进 Windows Terminal（wt 重开自己），失败/不存在/非 0 降级原地跑；`-NoWt` / `CICI_NO_WT=1` 可关（issue #3；lnk 不变） |
| `0.41.0` | agent 自加技能：多目录加载（内置 `ctf/skills/` + 用户 `~/.cici/skills/`，同名用户优先；`CICI_USER_SKILLS` 可覆盖）+ `SkillBook.reload()` / `skill()` 热载 + `save_skill`（仅 `self_tools` 且工具含 `skills`；原子写用户目录，立即生效）；AgentUI v0.13.1 文案 |
| `0.41.1` | 安装瘦身：`install.*` sparse clone 只拉 `ctf` / `cici_agentui` / `scripts`（老 git 回退全量）+ `.gitattributes` `export-ignore` 剔 `core`/`docs`/`tests`/`forensics-kit`；`setup --test/-Test` 无 `tests/` 时提示跳过（退出码 0） |
| `0.42.0` | 内核改名 `core/Cici-core-v2.0.0`（Cici-core v2.0.0，自主维护，对齐 Pi 风格；tag `core-v2.0.0`）+ skills 自包含中文精简 / tags 受控词表（9 条）+ `setup --test` 自动 `sparse-checkout add tests` + export-ignore 只剔 v1/history/patches（ZIP 带 v2）+ `install.* --with-core` |
| `0.42.1` | 占位符 key 视为未填：`runner.is_placeholder_key()` + `key_for()` / `_provider_key()` 过滤（`.env.example` 原样不触发已就绪）；AgentUI v0.14.1 `envfile.is_placeholder()` + `/login` 菜单 ✓ 判定 |
| `0.42.2` | 修 `.ps1` UTF-8 BOM（`install.ps1` / `setup.ps1` / `start-tui.ps1` 去掉 BOM，修 `irm … | iex` 首行 `#` / `param` 报错）+ PS 绝对路径引用（WT 重开与桌面快捷方式）+ `test_repo_scripts.py` 防回归 + README `-OutFile` 兜底 |
| `0.43.0` | bridge 运行中切换模型：stdin `{"type":"model","name":"…"}` → `_on_model` 更新 `state["model"]`/`llm.model`，换 provider/key 重建 LLM 并挂 `kernel.llm`，缺 key 报 status 不改；`/resume` 沿用 state model；AgentUI v0.17.0 `/model` 命令 + 模型菜单 |
| `0.43.1` | 补 pwnkit 署名/许可声明：`THIRD_PARTY_NOTICES.md` 加经作者授权收录节（Cyy0722/ctf `pwnkit` 分支）+ `pwnkit_ev` docstring / README License 段 / 子项目 License 行 + cici_agentui 包元数据（agentui v0.17.1） |
| `0.44.0` | bridge / chat 接入自动上下文压缩：`compact.state_facts_of` 共用；bridge `_make_kernel` / resume 挂 `Compactor` + `state_facts` + `on_usage`；`/model` 同步 `compactor.llm` / `context_tokens`；`compacted` 事件转 status `上下文已压缩：before → after 条` |
| `0.44.1` | 内部重构：provider 知识抽到 `cici/providers.py`（runner re-export）；新增 `drivers/assemble.py`（`build_kernel` / `swap_llm` / `Assemble`）作为 `Kernel` 唯一装配点，5 处调用统一（bridge/chat/resume 也挂压缩+state_facts，replay_reasoning 统一读 `CICI_REPLAY_REASONING`） |
| `0.44.2` | 内部重构：拆 `core/kernel.py` → `core/context.py`（历史不变量 + 压缩应用）+ `core/guards.py`（L1 RepeatGuard / L2 StageReview / L3 Stagnation）；内部方法同名薄委托，`_fail_counts` 保留可读写属性，测试/事件/JSONL 不变 |
| `0.44.3` | 内部重构：`cli/bridge.py` 拆成 `cli/bridge/` 包（protocol / tools / workspace / session + 兼容门面 `__init__.py`）；`Session` 类接管原 20 个闭包与 nonlocal；JSONL 协议/事件/文案不变 |
| `0.44.4` | 文档全量勘误（9 处过时 / 自相矛盾）：重写 ctf/README，更新 KERNEL/CLI/TOOLS/tests/README/docs/README/GAPS/VERSIONING，PLAN/REPORT 标历史；新增 test_repo_docs 4 条防回归 |
| `0.45.0` | bridge / chat 接 MCP：bridge `ALL_TOOLS` 加 `mcp` + `mcp__` 前缀放行；`--mcp-config`（YAML/JSON）；Session prepare/resume 起 `McpHub`、结束 `close_all`；`load_config` 显式支持 `.json` |
| `0.46.0` | TUI `/mcp` 查询 MCP 状态：bridge stdin `{"type":"mcp"}` → status 报告（配置 / server / 工具 / 是否挂出 / 错误）；`_stdin_reader` 第 9 可选回调 `on_mcp`；AgentUI v0.20.0 `/mcp` + `encode_mcp` + `query_mcp` |
| `0.47.0` | TUI `/team` 智能体团队（命令式）：`drivers/team.py` TeamManager（6 角色 / 共享黑板 `.cici-team/board.md` / 上限 4 / 默认 12 步 / `runs/<tag>-team.json`）；bridge stdin `team` spawn/status/off；AgentUI v0.21.0 `/team` + `encode_team` + `team_spawn/status/off` |
| `0.48.0` | `/team` 加开关（默认关）：settings.team 默认 false；bridge `_handle_setting` 认 team、`on_team` 未开启回提示、ready.settings 带 team；AgentUI v0.22.0 `/settings` team 项 + `/team` 拦截 |
| `0.49.0` | `/team` 群聊模式：`team` action on/off/cancel/spawn/status；`team_mode` 挂/摘主 agent 的 `team_spawn` / `team_status` 工具；assistant/tool 事件加可选 speaker；TeamManager 事件结构化；AgentUI v0.23.0 `/team` 群聊模式 + `◆ 队友` 渲染 |
| `0.50.0` | Computer Use 强化版：常驻 PowerShell UIA 后端（`win_host.py` + `win_uia_host.ps1`，JSON 行协议/串行/超时重启/崩溃自愈）；`window` 工具 9 动作；UIA 树预算/折叠/q 过滤/模态标记；动作后 delta 校验；`/settings` `computer_use` 默认关、仅 Windows、仅 TUI/bridge；AgentUI v0.24.0 `/settings` 第三项 |
| `0.51.0` | 主 agent 自主分派队友：`team_spawn` 描述改主动使用；`/team on` 向 kernel inbox 注入队长职责 `TEAM_MODE_HINT`；文案改为「已进入团队模式：主 agent 会自己分派队友」；TUI 去掉手动 spawn（协议保留兼容）；AgentUI v0.24.3 `/team` 只留 on/off/status/cancel + 用法提示 |
| `0.52.1` | 性能：`record.py` 流式改造——`Recorder` 启动只扫 meta/epoch/seq 高水位（`_scan_metadata`），`read_events` 逐行流式，`load_state` 的 `_meta_of` 只算一次；行为等价；新增 test_record_scan 3 条 |
| `0.52.0` | 主 agent 真正自主分派：`Kernel.set_system_suffix` 运行中追加/撤销系统规则；`TEAM_SYSTEM_RULES` 进 system prompt（取代 inbox 提示）；`/settings` 开 Agent Team 即进入团队模式（设置即模式）；队友上限 8 + `CICI_TEAM_MAX`；AgentUI v0.24.4 设置/READY 同步 `_team_mode` |
| `0.53.0` | TUI `/ctf` 模式开关：`Kernel.set_system`（运行中替换 system）+ bridge stdin `ctf`；CTF 模式切回既有 CTF 提示词/工具集(`py,elf_evidence,skills`)/`annotate_tool_result`/CTF 摘要 prompt；`--check` 判据不变；AgentUI v0.25.0 `/ctf` 命令 + `⚑ ctf` 徽标 |
| `0.54.0` | `/login` 自动拉模型 + `/settings` 开发者模式：`providers.list_models`（GET /models + 过滤 + `ProviderError`）；`cici/envfile.py`（原子写 `.env`）；bridge `provider` 工具（`settings.dev` 门控；`action=models` 拉列表 / `action=set` 写 `.env` 并立即 `_reload_llm` 切换，key 只回显前后 4 位）；`_handle_setting` 认 `dev`；AgentUI v0.27.0 `models_fetch.fetch_models`、`/login` 自动拉模型菜单/失败回退手输、`/settings` 第五项开发者模式 |
| `0.55.0` | 开发者模式放开全部权限：`tools/policy.py` 进程级开关；`clean_env` dev 原样继承完整 env；`files.resolve` dev 绕过拒绝名单与工作区边界、`write_file` 越界提示安全显示；bridge `prepare` 按 `settings.dev` 设置、`on_setting("dev")` 即时切换 + 详细文案、`run()` finally 复位；AgentUI v0.27.1 开发者模式设置文案说明放开全部限制 |
| `0.64.0` | #31 追评收敛：端点级/逐模型 `context_window`/`price_in`/`price_out` 声明；`context_window_for_ref`/`price_for_ref`（逐模型>端点>表/env>探测>兜底）；目录与压缩同口径探测（`context_source`/`price_source`）；本地回环端点空 key 放行；`provider(action=models, endpoint=)` 走端点凭据；AgentUI v0.35.0（`*` 兜底标记 + /login 文案修正）；测试 718 / agentui 184 |
| `0.63.0` | #31 复核：`model_catalog` / `label_for_ref` / `PLATFORM_LABELS`（目录由后端下发）；`prepare` 先 `resolve_model`（纯端点用户不再 fatal）；`ready` 带 endpoint/endpoint_label/models；`model_changed` 事件 + `reload_model` 消息；`provider set endpoint` 不抢默认、`delete` 不自动挑；AgentUI v0.34.0（/login 只配凭据 + label + 多选 + 二次确认；/model 显示[家族·窗口·价格]、不写 .env 等 `model_changed`、裸名歧义报错）；测试 713 / agentui 183 |
| `0.62.2` | #31 续修根因：`_persist_default_model` 只写「有 key」的模型（没 key 不落盘）；落盘路径跟 `runner.ROOT` 走（测试不再写脏仓库 `ctf/.env`）；测试 702 |
| `0.62.1` | #31 续修：`CICI_MODEL` 指向没 key 的平台 → `providers.fallback_model` 回退到有 key 的平台（bridge `prepare` 不再 fatal）；`probe` 错误体落盘前 `redact`；AgentUI v0.33.0（顶栏模型+厂家、`/model` 厂家标签、Ctrl+S 取消、无 key 不允许切）；测试 700 |
| `0.62.0` | 审计闭环协议 `core/audit.py`（#34）：盲审指令 / 预判-对账（0 LLM `reconcile`）/ VETO 配额 + 强制提交（`next_verdict`）/ 良性对照 rubric / 证据 sha256；team `verify` 角色在 `CICI_AUDIT_PROTOCOL=1` 下走盲审；测试 692 |
| `0.61.2` | 仓库改名 `cici_agent` → `cici-harness`（issue #33）：README / 安装脚本 / pyproject / update.py / REPRO 里的 raw/clone URL 换新名；install 默认目录改 `~/cici-harness`（老 `~/cici_agent` 沿用）；README 首屏提「model-agnostic agent harness」 |
| `0.61.1` | 文档：agentui README「定位说明（#8 结论）」；GAPS 标注仍未做的路线项（#8/#15/#16/#20 收尾） |
| `0.61.0` | `edit_file` 多段唯一替换（整批原子、唯一性校验、JSON 串、路径守卫）+ 同文件写串行锁；bridge 写 `runs/<tag>/manifest.json`（模式/工具/设置/预算）；测试 686 |
| `0.60.0` | LLM 错误分类 + 溢出一次性恢复（`classify_llm_error` / `trim_for_overflow`，auth 不重试、overflow 裁历史重试一次）；压缩摘要校验（tool_calls/length/空 → `compact_rejected`）+ 文件账本（`touched_files` → `## 触碰过的文件`）；输出单行折叠（`fold_long_lines` 2000/1000/512）；测试 679 |
| `0.59.1` | 守卫测试化（#20/#25 第一刀）：`test_guards_static.py` 12 条（policy / clean_env / 输出上限 / 工具注册 / 内核默认）；测试 669 |
| `0.59.0` | 多端点（`CICI_ENDPOINTS` / `CICI_DEFAULT_ENDPOINT` / `endpoint/model` / `resolve_model` / `model_choices` / provider 端点 CRUD）+ 厂家模型名归一（`canonical_model` / `family_of` / `price_for` / `thinking_for`）+ 防串 key（`check_key_host`，`CICI_ALLOW_CROSS=1` 逃生）；`/model` 落盘默认；AgentUI v0.32.0 `/model` 显示端点模型、`/login` 存端点 + `del`；测试 657 / agentui 177 |
| `0.58.0` | 凭证发出边界（#31 P0）：`check_endpoint_url`（https-only，http 仅 localhost；`CICI_ALLOW_INSECURE_HTTP=1` 逃生）/ `redact` / `list_models` 校验；`envfile` 原子 0600 + fsync + `delete_var` + `write_vars`（ctf 与 agentui 同一策略）；`clean_env` dev/passthrough 仍剔密钥（`CICI_ENV_EXTRA` 放行）；`provider` 工具拒明文 http；AgentUI v0.31.0 `/login` 拒 http + host 首确认；测试 644 / agentui 175 |
| `0.57.1` | 文档（issue #30 曝光/涨星）：README 首屏加「三条卖点 + 30 秒试跑（Win/Linux）+ 实测对比 + English short summary」；新增 `docs/ctf/REPRO.md`（8 次实测对比表 + 复现命令 + 第三方复现记录模板）；docs 索引补 REPRO.md |
| `0.57.0` | 上下文窗口自动探测（`context_window_for`：`CICI_CONTEXT_WINDOW` → `CONTEXT_TOKENS` → 探测 `/models`/`/props`/`/health`×0.8 → 128K 兜底；assemble/swap_llm 接入）；`finish_reason=length` 无 tool_calls 追加「继续」（每 run ≤2 次）；测试 +7（636） |
| `0.56.11` | 文档（issue #29）：仓库 description / topics 补齐 + README 顶部定位段（是什么 + 核心机制） |
| `0.56.10` | fix(mcp)：MCP server 子进程 env 改走 `clean_env()` 白名单（`CICI_*` 与密钥不再传给第三方 MCP server），`env:` 仍追加；新增 3 条 env 隔离测试（ctf 629） |
| `0.56.9` | 删除 cici_hub 整条版本线：删 `cici_hub/`、`cici_agentui/hub_tui/`、`scripts/start-hub.ps1`、agentui 的 `adapters/hub.py`（`--adapter hub`）+ hub 适配器测试；安装器 / setup 快捷方式 / 文档 / 测试计数同步（agentui 0.30.0，172 用例；五条版本线） |
| `0.56.8` | 文档同步：hub v0.3.1（health features / shutdown / start-hub 旧 daemon 自动重启 / list 默认带外部会话 / web 浅色主题）；计数 cici_hub 41、hub_tui 9 |
| `0.56.7` | 文档同步：hub v0.3.0 外部会话发现（`discover.py` / `GET /api/sessions?external=1` / 控制台 `ext·` 只读）；计数 cici_hub 40、hub_tui 8 |
| `0.56.6` | Windows 脚本修正：`setup.ps1` 桌面目录三级兜底 + 快捷方式单项 try/catch + COM 失败改放桌面 `.bat` 兜底；`start-tui.ps1` WT 重开改 `Start-Process`（ShellExecute）+ 三处找 wt.exe + `WT_SESSION`/`WT_PROFILE_ID` 判定，修 Win10 PS5.1 上 `& wt` 拿不到 `$LASTEXITCODE` 不走 WT |
| `0.56.5` | 文档同步：cici_lite 30 / cici_hub 37 / hub_tui 7 计数；hub v0.2（批量任务 / lite 接入 / 治理 / 通知 / 统计 v2 / 多端 attach / 独立控制台 `cici_agentui/hub_tui/`）说明；agentui 仍 v0.29.0 |
| `0.56.4` | 五个 `.ps1` 右键「使用 PowerShell 运行」不再闪退（`Test-FromExplorer` / `Wait-IfExplorer` / `try-catch-finally` / `-NoPause`）；`setup.ps1` 桌面快捷方式按已装组件建 Cici TUI / Lite / Hub 并各用本线双色图标；`build_tui.py` 加 `PALETTES`（tui 淡蓝×淡紫 / lite 薄荷绿×青 / hub 玫粉×紫罗 / sandbox 琥珀橙×明黄 / core 银灰×靛蓝）+ `write_variants()`，生成 `cici-icon-<line>.ico/.svg/-<size>.png` |
| `0.56.2` | 文档全量核实：`ctf/README.md` agentui 版本 0.28.0 → 0.29.0；根 README 目录表把 `core/` `forensics-kit/` `docs/` `cici_lite/` `cici_hub/` `cici_sandbox/` 的「安装默认不含」统一成「精简安装不含 + 怎么装」；`cici_lite` / `cici_hub` / `cici_sandbox` README 补可选组件安装与 `start-lite.ps1` / `start-hub.ps1` 启动说明；GAPS 已补列表加安装条目；231 份 md 相对链接 0 断链 |
| `0.56.1` | 安装器区分精简 / 全量 + 组件自选（默认精简 = `ctf` + `cici_agentui` + `scripts`；`--with` / `--only` / `--full` / `--with-core` / 交互选择）；`setup --test` 覆盖子项目测试；新增 `start-lite.ps1` / `start-hub.ps1`；文档核实（agentui 177 等） |
| `0.56.0` | 回合事件带 usage：`awaiting_input` / `done` 事件 data 新增可选 `usage`（回合 tokens 累计）；AgentUI v0.28.0 收尾行追加 `in N / out N / X.X tok/s`（无 usage 格式不变），bridge 适配器透传 ask usage |
| `0.52.3` | 通用工作区会话（`drivers/general.py`）：提示词 / 压缩摘要 / `--check` 回答标记判定只认本轮助手回答正文；`chat` 与单 agent `bridge` 默认工具改 `files,py`；旧会话按系统提示自动识别沿用；`run` 流程不变 |
| `0.52.2` | 单遍恢复会话、复用记录水位、回收进程资源（ChatGPT 6.3 Astra）；AgentUI v0.24.5 减少重绘和历史读取；补测 7+7 条（ctf 586 / agentui 144） |

**未来工作不预分配版本号。** 下一版叫什么、是 MINOR 还是 PATCH，等做完、看它到底动了什么再定。
预先写 `0.x.0` 会让文档出现一堆实际不存在的版本，对着它核对只会误导。
里程碑本身记在 `PLAN.md`，那里也不挂版本号。

## 记录一致性

- `PLAN.md`：产品方案（会改，改动也在 CHANGELOG 里提一句）
- `KERNEL.md`：内核技术契约（**接口变了必须同步改**，否则视为文档 bug）
- `CHANGELOG.md`：只增不改
- `docs/reviews/`：外部审核原文（只读）+ `README.md` 索引（针对版本 / 问题编号 / 落地版本）
  改内核前先读最近一份；新增能力时按索引末尾的「问题模式」自查

## 备份策略

| 层 | 内容 | 保存位置 | 坏盘风险 |
|---|---|---|---|
| 工作区 | 全部文件 | `D:\piwork\ccagent` | 有 |
| git 历史 | 每次提交 | `D:\piwork\ccagent\.git` | 与源码同盘，一并丢 |
| bundle 快照 | 全部分支 + tag，单文件可 clone | `/mnt/d/piwork/_backups/Cici` | 不同目录，仍同盘 |
| 文档明文 | `*.md` + `docs/` 的 tar.gz | 同上 | 同上 |
| **内核归档** | 只含 `cici/` + `tests/` + 契约文档，解包即可跑测试 | `/mnt/d/piwork/_backups/Cici/core` | 同上 |
| **版本快照** | HEAD 的完整工作树（可直接浏览、直接跑测试），带 `SNAPSHOT.md` + sha256 清单 | `/mnt/d/piwork/_backups/Cici/snapshots` | 同上 |

同盘的备份只防误删和改坏，不防坏盘。要真防，把 `CICI_BACKUP_DIR` 指到另一块盘、
网络位置、或 `git remote add origin <远端>` + `git push --tags`（文档历史随仓库一起走）。

每次发布（tag 后）跑 `tests/ctf/scripts/backup.sh`；重构前、写新模块前手动跑一次。

**内核单独归档**：`bash tests/ctf/scripts/backup_core.sh`

- 只导出 `cici/` + `tests/` + `KERNEL.md` / `TOOLS.md` / `CHANGELOG.md` / `VERSIONING.md`，用 `git archive` 取 `HEAD`
- 落 `/mnt/d/piwork/_backups/Cici/core/Cici-core-v<版本>-<时间>.tar.gz`
- **解包后自动跑一遍全量测试，不通过就删掉这份备份**（备份不能只是"有文件"）
- 带 `.sha256`，保留最近 10 份
- 内核有改动、或对外发一版之后跑一次

**当前版本快照**：`bash tests/ctf/scripts/snapshot.sh`
- 用 `git archive HEAD` 导出**完整工作树**到一个独立目录：
  `/mnt/d/piwork/_backups/Cici/snapshots/Cici-v<版本>-<时间>/`
- 目录里带 `SNAPSHOT.md`（版本 / commit / 时间 / 跑法），**可直接 `cd` 进去跑测试**
- 导出后自动跑一遍全量测试，不通过就删掉这份快照
- 自动清理 `__pycache__`，并生成逐文件 sha256 清单（`<快照>.sha256`）
- 不含 `.env` / 密钥（`.env` 从未入库）
- 每个发版或阶段性里程碑跑一次
