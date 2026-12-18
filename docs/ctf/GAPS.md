# CTF agent 缺口清单

> 记录：2026-12-18 · 对照 `ctf/`（v0.12.0）现状盘点；测试 646 passed / 8 skipped
> 现有：多步循环（预算 / 停滞 / 脱困 / 压缩 / 交互）+ 工具（`exec`、`read_file`、`write_file`、`list_dir`、4 个 PTY 会话工具、`py` 常驻解释器、`elf_evidence` ELF 静态证据采集、MCP 工具、`get_hint`、`list_skills` / `use_skill`）+ 11 道题（flag 判据自动判）+ writeup / compare / bench / resume / probe。

## 缺口（按重要度）

| # | 缺什么 | 现状 / 依据 |
|---|---|---|
| 1 | **只有 misc 一类题** | 11 道全是 misc（misc10 = reverse-lite，misc11 = 一道 ret2win）。没有 web 题、没有 crypto 题库 |
| 2 | **web / pwn 工具没做** | PLAN 列的 `http`（web 打点、保 cookie）、ROPgadget / one_gadget 封装没实现；静态证据采集已由 `elf_evidence` 补上（保护检测 / PLT / GOT / libc 推断，v0.12.0），动态利用仍靠 `exec` 裸跑或 `py` + pwntools |
| 3 | **没有沙箱** | `exec` / `py` 以宿主权限执行；只有 cwd 锁定、环境变量脱敏、输出截断，没有容器 / namespace / 只读保护（见 `TOOLS.md` 威胁模型） |
| 4 | **没有多 agent** | 单线一个循环；PLAN 的 v2 `spawn_subagent` 未做 |
| 5 | **没有 `--mode`** | PLAN 的入口设计 `--mode web\|pwn\|rev\|crypto\|misc\|auto` 没落地，现在全靠 `challenge.yaml` 字段 |
| 6 | **没有 `flag` 提交工具** | 判停靠 `challenge.yaml` 的 `expect` 自动比对，模型自己不用提交；对付真比赛（表单 / 在线提交）没有出口 |
| 7 | **数据 / 评测少** | 只有自造 11 题，无真实赛事真题；bench 基线只覆盖部分组，misc9 的 A/B 档是已知失败（30 步耗尽，只有 C 档过） |

## 已补（近期落地，均有 commit / CHANGELOG 佐证）

- **exec 引号在 cmd 下被双重转义搞坏** → 修复（`5332453 fix(windows)`）
- **MCP 接线回 runner** → v0.10.0 接回（`a739996`；runner.py `mcp=McpHub(...)`，cli `--mcp-config` 加载 `ctf/mcp_servers.yaml`）
- **`py` 常驻解释器工具** → v0.11.0（`0b9ab0d`；跨调用保状态，含哨兵 bytes 比对 / 读线程早退 / 驱动丢行三个 bug 修复）
- **仓库结构**：项目文件迁入 `ccagent/`、ccagent 升格为仓库根（`a499dc0` / `519b36a`）
- **`elf_evidence` ELF 静态证据采集** → v0.12.0（vendored pwnkit evidence 层，纯标准库、只读不执行；facts / unknowns / hypotheses 三档输出，>48KB 落盘 artifact；随版本修掉 is_binary UTF-8 边界误判与 target 路径泄漏）
- **版本标记**：补打 `v0.11.0` / `v0.12.0` tag（此前只到 v0.10.0，缺口 #8 销账）

## 最划算的补法

1. 加 web 题 + `http` 工具（缺口 #1 #2，配套做）
2. 拿真题当评测集（缺口 #7）
