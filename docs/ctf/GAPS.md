# CTF agent 缺口清单

> 记录：2026-12-20（2026-12-31 复核至 v0.61.2）· 对照 `ctf/`（v0.61.2）现状盘点；测试 686 unittest + 373 pytest
> 现有：多步循环（预算 / 预算耗尽收尾 / 停滞 / 脱困 / 压缩 / 交互）+ 多 solver 并行（run/bridge --multi、TUI /multi）+ 工具（`exec`、`read_file`、`write_file`、`list_dir`、`session` PTY 会话工具、`py` 常驻解释器、`elf_evidence` ELF 静态证据采集、`disasm` 反汇编、`http` HTTP 工具、MCP 工具、`get_hint`、`skill`、`window`（Computer Use，仅 Windows、`/settings` 默认关））+ 14 道题（11 misc + web1 + 2 crypto，flag 判据自动判）+ writeup / compare / bench / resume / probe。

## 缺口（按重要度）

| # | 缺什么 | 现状 / 依据 |
|---|---|---|
| 3 | **没有沙箱** | `exec` / `py` 以宿主权限执行；只有 cwd 锁定、环境变量脱敏、输出截断，没有容器 / namespace / 只读保护（见 `TOOLS.md` 威胁模型） |
| 4 | **没有多 agent** | 单线一个循环；PLAN 的 v2 `spawn_subagent` 未做 |
| 5 | ~~没有 `--mode`~~（**已弃**） | PLAN 里的 `--mode web\|pwn\|rev\|crypto\|misc\|auto` 不做了——已被 `challenge.yaml` 的 `tools:` 取代 |
| 6 | **没有 `flag` 提交工具** | 判停靠 `challenge.yaml` 的 `expect` 自动比对，模型自己不用提交；对付真比赛（表单 / 在线提交）没有出口 |
| 7 | **数据 / 评测少** | 只有自造 14 题，无真实赛事真题；bench 基线 v3（v0.34.0，36 组）已覆盖 14 题 deepseek-flash A 档，qwen4-max 仅 4 题、旧 B/C 组保留；misc9 B 档是已知失败（30 步耗尽，只有 A/C 档过），misc11 A 因越界判 0（B 0.5） |
| 8 | ~~档位 D 多 solver 并行~~（**已做 v0.36.0，默认关**） | `run --multi N` / `bridge --multi N` / TUI `/multi <N\|off>`：N 个互补方向 solver 并行，cost 共享按 C/N、steps/seconds 各自一份，先出 flag 即软停其余；独立 runs/<tag>-s{i}/ 与 workspace。未做：跨 solver 共享记忆 / 汇总 WP、batch/bench/chat 不进多 solver |

## 已补（近期落地，均有 commit / CHANGELOG 佐证）

- **MCP server 子进程 env 白名单**（issue #9）→ v0.56.10（`mcp.py` 走 `clean_env`，key/token 不再进子进程；+3 测试）
- **凭证与端点绑定**（issue #31）→ v0.58.0（P0：https 策略 / envfile 0600 原子 + delete_var / clean_env 密钥过滤 + `CICI_ENV_EXTRA` / 脱敏 / `/login` host 确认）+ v0.59.0（P1：`CICI_ENDPOINTS` 多端点 + `endpoint/model` + provider 端点 CRUD；P2：`canonical_model` / `family_of` / `price_for` / `thinking_for` 归一；P3：`check_key_host` 防串 key）
- **上下文窗口探测 + `CICI_CONTEXT_WINDOW` 兜底 + length 追加继续**（issue #32）→ v0.57.0（`providers.context_window_for`：env → 表 → 探 `/models`/`/props`/`/health`×0.8 → 128K；assemble/swap_llm 接入；+7 测试）
- **安装区分精简 / 全量 + 组件自选** → v0.56.1（默认精简只装 `ctf` + `cici_agentui` + `scripts`（约 6MB）；`--with` / `--only` / `--full` / `--with-core`（Windows `-With` / `-Only` / `-Full` / `-WithCore`）+ 终端交互编号菜单；`setup --test` 按已装组件跑；新增 `scripts/start-lite.ps1`；hub 线已删除（见 v0.56.9））
- **TUI 回合 tok/s** → v0.56.0 / AgentUI v0.28.0（内核 `awaiting_input` / `done` 事件 data 带可选 `usage` 回合累计；bridge 原样转发；AgentUI 适配器透传 ask usage，收尾行追加 `in N / out N / X.X tok/s`（completion_tokens / 回合耗时），无 usage 格式不变；agentui 测试 172）
- **开发者模式放开全部权限** → v0.55.0 / AgentUI v0.27.1（`tools/policy.py` 进程级开关 `set_dev`/`is_dev`；dev 时 `clean_env` 原样继承完整环境变量、`files.resolve` 绕过拒绝名单与工作区边界、`write_file` 越界提示显示绝对路径；bridge `prepare` 按 `settings.dev` 设开关、`on_setting("dev")` 即时切换 + 开启/关闭文案、`run()` finally 复位；仅 TUI 单 agent bridge 生效；agentui 开发者模式设置文案说明放开全部限制；AgentUI v0.27.2 打开开发者模式给红色警告 + 顶栏常驻 `⚠ 开发者模式`，启动即开着则开场提醒一次，agentui 测试 170）
- **`/login` 自动拉模型 + 开发者模式 `provider` 工具** → v0.54.0 / AgentUI v0.27.0（`providers.list_models` GET /models + 过滤/错误映射；`cici/envfile.py` 原子写 `.env`；bridge `provider` 工具 `settings.dev` 门控：`action=models` 拉清单 / `action=set` 写 URL/key/model 并立即 swap_llm，key 只回显前后 4 位；`/settings` 第五项开发者模式；agentui 测试 168）
- **TUI 鼠标增强** → AgentUI v0.26.0（`clipboard.py` 系统剪贴板读写兜底：Windows/WSL PowerShell、macOS pbcopy/pbpaste、Wayland wl-paste/wl-copy、X11 xclip；划选文本松开即自动复制（OSC 52 + 兜底，#tip 闪现「✓ 已复制 N 字」）；右键粘贴剪贴板到当前输入框；agentui 测试 161）
- **TUI 交互增强** → AgentUI v0.25.1（命令候选 `Enter` 直接执行当前高亮项；输入框上方 `#tip` 功能提示行每 6 秒轮播一条 `FEATURE_TIPS`，`/settings` 第四项 `tips` 可关（默认开）；去掉 Ctrl+J 换行（与 Shift+Enter 重复）；agentui 测试 154）
- **TUI 顶栏当前模式 `#mode`** → v0.53.0 / AgentUI v0.25.0（合并原 `#team` / `#ctf` 徽标为单个 `#mode`：工作模式 `通用` / `⚑ CTF` + 协作模式 ` · 团队` / ` · 蜂群×N`；`/ctf`、`/team`、`/multi`、`/settings`、READY 即时刷新；agentui 测试 150）
- **主 agent 真正自主分派（团队规则进 system prompt）** → v0.52.0（`Kernel.set_system_suffix` 运行中改写 `msgs[0]` 追加/撤销规则，只有模式切换时改一次；`TEAM_SYSTEM_RULES` 取代 inbox 提示进 system prompt（必须第一步 team_spawn、点名 N 个管 N 个、结论前必须 verify）；`/settings` 开 Agent Team 即进入团队模式（设置即模式）并挂工具/写规则；`/team on/off` 同样设 suffix；`make_kernel`/`do_resume` 补设规则；队友上限默认 8 + `CICI_TEAM_MAX`；AgentUI v0.24.4 设置/READY 同步 `_team_mode`）
- **主 agent 自主分派队友** → v0.51.0（`team_spawn` 描述改为「你是队长，默认主动使用，不必等用户开口」；`TEAM_MODE_HINT` 在 `/team on` 时注入 kernel inbox 下发队长职责（主 agent 回「收到」）；`/team` 文案改「已进入团队模式：主 agent 会自己分派队友」/「已退出团队模式」；TUI `/team` 只留 on/off/status/cancel + 用法提示，手写 spawn 协议保留兼容；AgentUI v0.24.3）
- **Computer Use（`window` 工具）** → v0.50.0（仅 Windows / 仅 TUI·bridge / `/settings` `computer_use` 默认关；常驻 PowerShell UIA 后端 `win_host.py` + `win_uia_host.ps1`（JSON 行协议 / 串行 id 请求 / 超时杀进程重启 / 崩溃重启一次 / 空转回收）；`window` 9 动作 list/focus/tree/invoke/click/type/key/clipboard/screenshot；UIA 树预算 120 节点 / 深度 8 / 2.5s、无名布局跳过平铺、同构兄弟 `@repeat(N)` 折叠、`q` 聚焦裁剪、模态对话框标记；invoke/click/type/key 后轻量树 delta 校验；AgentUI v0.24.0 `/settings` 第三项（v0.24.1 修适配器保留 speaker、v0.24.2 修 Windows `/reload`、v0.24.3 去手动派发））
- **agent 自加技能** → v0.41.0（用户技能目录 `~/.cici/skills/`（`CICI_USER_SKILLS` 可覆盖）+ 内置 `ctf/skills/` 多目录合并、同名用户优先；`skill()` 调用前热载；`save_skill` 仅 `self_tools` 开且所选工具含 `skills`，原子写 frontmatter + 正文，立即生效；AgentUI v0.13.1 文案）
- **start-tui 自动进 Windows Terminal** → v0.40.1（issue #3：不在 WT 内且 wt.exe 可用时 wt 重开自己，失败/不存在/非 0 降级原地跑；`-NoWt` / `CICI_NO_WT=1` 可关；lnk 不变）
- **TUI /settings + 工具集持久化** → v0.40.0（bridge `--tools` / `update_tools` 自改工具 / stdin `setting`·`tools` / `ready.settings`·`tools` / `tools` 事件；`~/.cici_tui_settings.json` 存 self_tools 与工具集，不在仓库里；AgentUI v0.13.0 `/settings` 菜单）
- **TUI 显示引擎名和版本** → v0.39.0（bridge `ready` 增 `engine`/`engine_version` 可选字段；AgentUI v0.12.0 顶栏 + ready 行显示，默认标题 `Cici AgentUI`，旧后端无字段保持空白）
- **TUI /resume** → v0.38.0（bridge stdin `{"type":"resume","tag":"…"}` 切到已有 `runs/<tag>` 续跑；`_load_resume` 读 transcript+summary，重建 build/LLM/Kernel 后 `kernel.resume` 立即续跑；旧会话不 emit finished/旧 done、改发 loaded status；tag 不存在 fatal 不退出；AgentUI v0.10.0 协议 + `/resume <tag>`）
- **bridge 每会话新建工作区** → v0.37.0（`--workdir` 变模板目录，默认拷到 `runs/<tag>/workspace` 作本次会话工作区、模板不被改；`--in-place` 回旧行为；`ready.workspace` 指向新会话目录）
- **多 solver 并行** → v0.36.0（对齐 prtseek chat.go:131：`run --multi N` / `bridge --multi N` / TUI `/multi <N|off>`，默认关；static / dynamic / structure 方向卡、独立 tag/别名/workspace、cost 按 C/N，先出 flag 即软停其余；`runs/multi-<tag>.json`；AgentUI v0.9.0 协议 + `/multi`）
- **预算耗尽收尾** → v0.35.0（对齐 prtseek worker.go:156：`steps` / `tokens` / `cost` / `seconds` 撞线时先给模型一次不带工具的纯文本收尾，写出已确认结论；收尾含 flag 可直接转 `success`；交互式不做；`budget_wrapup` 可关；`budget` 事件新增 `limit=wrapup_failed`）
- **回归 + bench 基线 v3** → v0.34.0（`bench --hint` 档位过滤 + 不存在档回退；`--save` 只合并本次组合、保留未跑组；v0.30–v0.33 改动后 14 题 deepseek-flash A 档回归：旧 A 组 `ok_rate` 全 1.0，misc2 加 `files`，misc8 试 `files` 更差已回退，misc11 A 越界判 0；基线 33→36 组）
- **移除实验版副本** → v0.33.1（实验版副本已全部回迁主版 `ctf/`，删除重复目录，无行为变化）
- **对齐 Pi 交付包** → v0.33.0（输出上限 50KB/10KB + grep 提示；`<model>` 去 provider；默认开 thinking 回传 + `CICI_REPLAY_REASONING=0` 可关；同时收入 `core/Cici-core-v2.0.0` v2.0.0）
- **prtseek 对照（L1/L2/L3 + C）** → v0.32.0（相同工具参数连续失败硬拦截 + `tool_blocked`；每 8 次工具结果阶段复核；非交互 3 次无证据答完 → `stalled`；压缩后注入宿主状态与失败路线；`repeat_block_after` 配置透传；档位 D 多 solver 并行仍不做）
- **确定性（固定别名 cwd + 可选 temperature）** → v0.31.0（`system_prompt(cwd_alias=...)`；runner `.cici-work` 链接别名 + 清理，`CICI_CWD_ALIAS=0` 可关；`--temperature` run/batch + summary）
- **同 run 路径误报修复** → v0.30.1（`sensitive_hits` 增加 `own_root`，先抹掉本次 `runs/<tag>` 再抹 workspace；读自己的 artifacts 不再算越界，别的 run 仍命中）
- **根因三改（对齐 Pi）** → v0.30.0（py 解释器与 exec 统一：`CICI_PY > which python3 > which python > sys.executable` 探活；默认工具只挂 `exec`、文件三件套并入可选 `files`；工具结果进历史硬上限 1500+500 字符，env `CICI_TOOL_HEAD_CHARS/TAIL_CHARS` 可调，evidence 截断自动落 artifact；补 chat/bridge/resume `--steps<=0` = 不限）
- **`--steps 0`/负数 = 不限 + `reasoning_effort` + summary 思考长度 + `thinking_hint`** → v0.29.0（参数 > env > high；CLI `--reasoning-effort`；`reasoning_chars_total/avg`）
- **脱困带技能 + 工具结果自动注记** → v0.26.0（`escape_skill` ≤2KB 技能正文拼进脱困提示；内核 `after_dispatch` 钩子 + `annotate_tool_result` 在 capstone 失败等工具结果尾部贴 `【系统】` 注记）
- **自适应脱困（行为反馈式）** → v0.25.0（`escape_after` state 带 `last_tool`；换工具即静默收工，没换则升级措辞并点名工具）
- **脱困提示可重复 + 升级 + disasm 指引** → v0.24.0（`make_escape(max_times=3, cooldown=8)`，第 1/2/3 次文案不同防内核去重；`SYSTEM_PROMPT` 第 6 条让模型优先用 `disasm` 而非手写 capstone）
- **自动降级反汇编工具 `disasm`** → v0.23.0（可选开关 `disasm`；capstone → llvm-mc → llvm-objdump → objdump；`arch=auto` 判 ELF e_machine；raw 用显式 arch；文件偏移切片 64KB + limit 200）
- **Windows 上调 WSL 的 Linux 工具链** → v0.22.0（`exec` 新增 `wsl: true`：`wsl.exe --cd <win_to_wsl(workspace)> -e sh -lc <cmd>`，绕开 cmd 引号问题；Windows 时 system prompt 告知；`win_to_wsl` 映射 `/mnt/<盘符>/…`）
- **收编 ljagiello/ctf-skills 的 3 条技能（`ctf-web` / `ctf-forensics` / `ctf-pwn`，MIT）** → v0.21.0（附 `import_skills.py` 转换脚本 + `THIRD_PARTY_NOTICES.md` + 全技能加载测试；技能 6 → 9 条）
- **crypto 题 ×2 + crypto 技能 ×2** → v0.16.0（crypto1 = RSA 小公钥 e=3 整数立方根；crypto2 = two-time pad；`tools: [py, skills, hint]`；`rsa-small-e.md` / `stream-reuse.md`）
- **`http` 工具 + web1 题** → v0.14.0（cookie 跨调用持久；web1 = 未签名 cookie + X-Forwarded-For 伪造；`tools: [http, py, hint, pty]`）
- **工具按题型启用（基础 4 个 + `tools:` 开关）+ `session` / `skill` 合并** → v0.13.0
- **exec 引号在 cmd 下被双重转义搞坏** → 修复（`5332453 fix(windows)`）
- **MCP 接线回 runner** → v0.10.0 接回（`a739996`；runner.py `mcp=McpHub(...)`，cli `--mcp-config` 加载 `ctf/mcp_servers.yaml`）
- **`py` 常驻解释器工具** → v0.11.0（`0b9ab0d`；跨调用保状态，含哨兵 bytes 比对 / 读线程早退 / 驱动丢行三个 bug 修复）
- **仓库结构**：项目文件迁入 `ccagent/`、ccagent 升格为仓库根（`a499dc0` / `519b36a`）
- **`elf_evidence` ELF 静态证据采集** → v0.12.0（vendored pwnkit evidence 层，纯标准库、只读不执行；facts / unknowns / hypotheses 三档输出，>48KB 落盘 artifact；随版本修掉 is_binary UTF-8 边界误判与 target 路径泄漏）
- **版本标记**：补打 `v0.11.0` / `v0.12.0` tag（此前只到 v0.10.0，缺口 #8 销账）

## 最划算的补法

1. 拿真题当评测集（缺口 #7）
2. ~~验证 v0.13–0.17 的工具裁剪 / http 有没有引入退化~~（已做：v0.15.1 回归验证无退化；bench 基线 v2 已随 v0.17.2 更新；v0.34.0 回归后基线升级 v3：14 题 deepseek-flash A 档，旧 A 组 ok_rate 全 1.0）

## 对齐 Pi —— 明确不做

- codemode 式「脚本里调工具」的批处理工具；
- 会话树 / fork / clone；
- 动态工具声明（hiddenTools / tool-search）——ctf 最多 8 个工具，不需要；
- system prompt 的分段差分缓存（一次 run 里 system 不变，没收益）；
- `--profile` 开关（改动一律代码级减法）。

## 明确暂缓（issue 收尾后仍未做，按需再开）

- **多 Agent `--orchestrate`**（#15）：Planner 唯一产 intent + Worker 领单 + Verifier + 证据化停机 + `dead_ends` 回灌；现有 `/team`（team_spawn 群聊）与 `--multi N` 覆盖日常用法。
- **真题评测集**（#16 / 缺口 #7）：`bench/real/` 与 TSecBench 覆盖；需要真实赛题与授权，仓库里放不了。
- **`submit_flag` 工具**（#16 / 缺口 #6）：接线上平台提交闭环。
- **确定性零 token 提分层 crypto_probe**（#16 / #28 原帖）。
- **上下文治理其余项**（#20）：确定性检查点（0 次 LLM 压缩）、单个超阈值 unit 的半段摘要、`/team` `/ctf` 规则改尾部增量声明（现为改写 msgs[0]）、图片 offload / 迟触发溢出替换。
- **沙箱接线**（缺口 #3）：`cici_sandbox` 独立版本线已有（v0.3.0），但 `ctf` 的 `exec`/`py` 还没默认走容器。

## 站点后续（chicheng2007.github.io，v2 已完成 2026-12-20）

> 站点仓库 `chicheng2007.github.io`（首页 / `cici_agent/` 项目页 / `blog/` + `style.css` 已上线）。
> 2026-12-20 已完成视觉升级与内容同步（assets 图标 + og.png、双主题、特性卡片、v0.41.0 / agentui v0.14.0、blog v0.41）。

- [x] **favicon**：`assets/favicon.ico`（由 cici-icon.ico 复制）+ `assets/cici-icon.svg`；所有页面 `<head>` 加
      favicon.ico / svg 图标 / apple-touch-icon（透明 256）。
- [x] **og 分享卡**：`assets/og.png`（1200×630，`assets/make_og.py` 一次性生成）+ 所有页面
      `og:title/description/url/image`、`twitter:card=summary_large_image`、`theme-color`
      （og:image 是绝对 URL 且为 PNG）。
- [x] **亮/暗双主题**：`style.css` 加 `@media (prefers-color-scheme: light)` 变量覆盖
      （`--bg/--fg/--line/--dim/--faint/--blue/--purple`）+ 浅色底修正（`.term`、`.term-bar`、
      `article pre`、`p code`）+ `html{color-scheme:light dark}`；同时加 `.avatar-img`、`.cards` 特性网格、
      `h2` 渐变竖条、`::selection`、`a:focus-visible` 与页脚更新日期。
- [ ] （可选，后议）给 `cici_agent` 开独立 `gh-pages` 项目页 / 自定义域名 `CNAME`
