# Cici

本地运行的 Agent（Python）。**全部项目文件在 [`ccagent/`](ccagent/README.md) 子目录下**，仓库根只保留 `.git`、`.gitignore` 和本入口。

| 是什么 | 在哪 | 版本 |
|---|---|---|
| Cici-core：Python 内核 | `ccagent/core/` | v1.7.1 |
| CTF 版 Cici：完整解题 agent | `ccagent/ctf/` | v0.10.0 |
| 取证版工程包（美亚杯 / 数证杯） | `ccagent/forensics-kit/` | — |
| ctf 的测试工具（627 用例） | `ccagent/tests/` | — |
| 工程文档（KERNEL / TOOLS / CHANGELOG / 观察 / 报告） | `ccagent/docs/` | — |

版本索引（每个版本一句话说明）：[`ccagent/CHANGELOG.md`](ccagent/CHANGELOG.md)。

## 快速上手

```bash
cd ccagent/ctf
pip install -r requirements.txt
cp .env.example .env                      # 填 CICI_API_KEY
python -m cici run challenges/misc5 --hint A
```

跑测试：

```bash
cd ccagent/ctf
python -m unittest discover -s ../tests/ctf/unit   # 627 用例
python -m pytest ../tests/ctf/legacy -q            # 373 用例（pytest）
```

## 结构重组说明（2026-12-17）

原有 `core/`、`ctf/`、`docs/`、`forensics-kit/`、`tests/` 已整体迁入 `ccagent/`。
目录间的相对层级不变（`ctf` 与 `tests` 仍是兄弟），脚本里按 `parents[3]` 定位的路径无需改动。
