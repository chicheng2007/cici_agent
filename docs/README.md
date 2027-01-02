# docs — 工程文档

## docs/ctf/ —— CTF 版 Cici 的工程文档（原 ctf 根目录 + ctf/docs，从 ctf/ 拆出）

| 文件 | 内容 |
|---|---|
| `KERNEL.md` | 内核契约（六条不变量） |
| `TOOLS.md` | 工具层契约（工具集 / 输出格式 / 威胁模型） |
| `CLI.md` | CLI 说明 |
| `VERSIONING.md` | 版本约定（怎么定版本号、改动走几步） |
| `CHANGELOG.md` | 每版做了什么、为什么 |
| `THIRD_PARTY_NOTICES.md` | 第三方技能 / 代码署名与许可声明 |
| `PLAN.md` | 计划 |
| `REPORT.md` | 项目报告 |
| `GAPS.md` | CTF agent 缺口清单（还缺什么、最划算的补法） |
| `REPRO.md` | 可复现实测对比（Cici vs Pi 8 次数据 + 复现命令 + 第三方复现记录待填） |
| `observations/` | 16 篇实跑观察（misc1–misc11） |
| `observation-guides/` | 观察口径（challenge 设计 / 数据质量 / 代码卫生） |
| `reports/` | 每轮报告 |
| `reviews/` | 各轮外部审核（24 份） |

内核 `core/` 的文档不在这里：它们跟版本走，在 `core/Cici-core-v1.7.1/`（以及 `core/Cici-core-v2.0.0/`、`core/docs/`、`core/history/*`）。
