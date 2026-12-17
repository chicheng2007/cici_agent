# CTF agent 缺口清单

> 记录：2026-12-17 · 对照 `ctf/`（v0.9.1）现状盘点的缺口
> 现有：多步循环（预算 / 停滞 / 脱困 / 压缩 / 交互）+ 工具（`exec`、`read_file`、`write_file`、`list_dir`、4 个 PTY 会话工具、`get_hint`、`list_skills` / `use_skill`）+ 11 道题（flag 判据自动判）+ writeup / compare / bench / resume / probe。

## 缺口（按重要度）

| # | 缺什么 | 现状 / 依据 |
|---|---|---|
| 1 | **只有 misc 一类题** | 11 道全是 misc（misc10 = reverse-lite，misc11 = 一道 ret2win）。没有 web 题、没有 crypto 题库 |
| 2 | **web / pwn 工具没做** | PLAN 列的 `http`（web 打点、保 cookie）、`py`（常驻 Python 解释器，pwntools / z3）、pwn 封装（checksec / ROPgadget / one_gadget）都没实现，现在只能 `exec` 裸跑 |
| 3 | **MCP 没接线** | `cici/mcp.py`、`cici/tools/mcp_tool.py` 和 14 个测试都在，但 v0.9.1 起 runner / chat / bridge 不初始化 hub（CHANGELOG 写明「暂时移除」），运行时用不到 MCP 工具 |
| 4 | **没有沙箱** | `exec` 以宿主权限执行；只有 cwd 锁定、环境变量脱敏、输出截断，没有容器 / namespace / 只读保护（见 `TOOLS.md` 威胁模型） |
| 5 | **没有多 agent** | 单线一个循环；PLAN 的 v2 `spawn_subagent` 未做 |
| 6 | **没有 `--mode`** | PLAN 的入口设计 `--mode web\|pwn\|rev\|crypto\|misc\|auto` 没落地，现在全靠 `challenge.yaml` 字段 |
| 7 | **没有 `flag` 提交工具** | 判停靠 `challenge.yaml` 的 `expect` 自动比对，模型自己不用提交；对付真比赛（表单 / 在线提交）没有出口 |
| 8 | **数据 / 评测少** | 只有自造 11 题，无真实赛事真题；bench 基线只覆盖部分组，misc9 的 A/B 档是已知失败（30 步耗尽，只有 C 档过） |
| 9 | 杂项 | git tag 没打（`tests/ctf/scripts/check_version.py` 会提示）；`mcp_servers.yaml` 在 `tests/ctf/` 而非 `ctf/` 根 |

## 最划算的补法

1. 把 MCP 接回 `runner`（几行）
2. 加 `py` 常驻解释器工具
3. 加 web 题 + `http` 工具
4. 拿真题当评测集
