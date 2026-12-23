# Cici 工作区

> **当前原版：v1.7.1** —— 在 `Cici-core-v1.7.1/`（不动）
> **Cici-core v2.0.0（自主维护，对齐 Pi 风格）** —— 在 `Cici-core-v2.0.0/`（对齐 Pi 1.10.0 的工具 / 输出 / prompt 思路）

---

## 目录结构

```
core\
├── Cici-core-v1.7.1\      原版稳定内核（源码 / 测试 / fuzz / 基准脚本）
├── Cici-core-v2.0.0\      Cici-core v2.0.0（自主维护，对齐 Pi 风格）；原版 v1.7.1 不动
├── history\               历史版本，每个目录都能直接跑
│   ├── Cici-core-v0.5.3\  …  Cici-core-v1.7.0\（20 个）
├── patches\               每个版本相对上一版的全量补丁（20 个）
└── docs\
    ├── Cici后端方案.md     后端设计说明：架构 / 时序 / 分层 / 性能 / 接入 / 运维
    └── reviews\           各轮审核报告 + 第三方代码审查报告（19 份）
```

- **源码**：`Cici-core-v1.7.1/cici/`（engine / providers / storage / tools / runtime + 兼容层 core）
- **测试**：`Cici-core-v1.7.1/tests/`（277 用例，含分层契约与存储契约）
- **脚本**：`Cici-core-v1.7.1/scripts/`（3 个基准 + 6 个 fuzz）

---

## 快速开始

```bash
cd core/Cici-core-v1.7.1

python3 -m unittest discover -s tests        # 277 用例
python3 -m unittest tests.test_layers        # 分层契约（AST 扫 import）
python3 -m cici.demo                         # 事件流演示

python3 scripts/bench_core.py 3              # 引擎热路径
python3 scripts/bench_tools.py 3             # 工具热路径
python3 scripts/bench_runtime.py 15          # Session 开销（四组对照）

python3 scripts/fuzz_modules.py 1000         # 模块级 8 组
python3 scripts/fuzz_cici.py 200             # 端到端
python3 scripts/fuzz_cici_deep.py 500        # 配置 / 生命周期 / 磁盘
python3 scripts/fuzz_http.py 200             # 网关畸形响应
python3 scripts/fuzz_integration.py 100      # 真工具 × 真内核
python3 scripts/fuzz_tools.py 100            # 工具层
```

---

## 先读什么

| 想了解 | 读 |
|---|---|
| 后端整体方案、为什么这么分层 | `docs/Cici后端方案.md` |
| 内核契约（循环 / 两个视图 / 事件 / JSONL / 压缩护栏） | `Cici-core-v1.7.1/KERNEL.md` |
| 工具层设计（四工具 / 输出格式 / 威胁模型） | `Cici-core-v1.7.1/TOOLS.md` |
| 怎么用（安装 / 示例 / 扩展点 / 边界） | `Cici-core-v1.7.1/README.md` |
| 每轮改了什么、为什么 | `Cici-core-v1.7.1/CHANGELOG.md` |
| 版本规则（1.0.0 起接口冻结） | `Cici-core-v1.7.1/VERSIONING.md` |
| 历次审核的结论与复现 | `docs/reviews/` |

---

## 当前版本要点（v1.7.1）

| 层 | 文件 | 行数 |
|---|---|---|
| `cici/engine/` | kernel / models / invariants / parsing / usage / dispatch / events / ports / compress | 1686 |
| `cici/providers/` | llm（OpenAI 兼容 + Mock + 流式）/ registry | 316 |
| `cici/storage/` | store 协议 / jsonl / sqlite / sqlite_recorder / record / journal | 635 |
| `cici/tools/` | tool 协议 / registry / builtin / specs / files / shell / env / output / artifacts | 912 |
| `cici/runtime/` | session / runtime / meta / replay / approval / policy | 553 |
| `cici/core/` | 兼容层（老导入路径全部转发） | 109 |

- **277 用例全绿**；六套 fuzz 与三个基准都可复跑；
- 分层契约有测试守着（`runtime` 不许直接碰 `storage`）；
- `Kernel.run` 相对 1.0.2 **-0.4%**；`Session(sync=True)` 一轮 1.78ms（裸内核 0.25ms）；
- 接口 1.0.0 起冻结，破坏 6 类契约才升 MAJOR。

---

## 版本索引

| 版本 | 主要内容 |
|---|---|
| 0.5.3 → 0.5.10 | 六轮审核 + fuzz（24 条真 bug），拆出 models / invariants |
| 1.0.0 | 接口冻结 |
| 1.1.0 / 1.1.1 | 内置压缩策略；目录按层拆分（engine / providers / storage + 兼容层） |
| 1.2.0 | `Tool` 协议 + `Registry` |
| 1.3.1 | `runtime`（Session / Runtime）+ 分层契约测试 |
| 1.4.0 | 会话元数据 + 事件回放；runtime 内部拆分 |
| 1.5.0 | `SessionStore` 协议 + SQLite 实现 |
| 1.6.0 | 流式输出 + `ProviderRegistry` |
| 1.7.0 | 审批策略 + 性能账（`sync` 选项、闭包/队列优化） |
| **1.7.1** | **代码审查修复：tests 包、估算单实现、分段 content 归一、审批提示、decisons 加锁** |

每个版本在 `history/` 里有完整目录，在 `patches/` 里有 `上一版 → 该版` 的补丁。

---

## 约定

- 版本号唯一来源：`cici/__init__.py` 的 `__version__`；
- 改代码的固定动作：改代码 → bump 版本 → CHANGELOG 顶部加条目 → 跑测试与 fuzz；
- 补丁命名：`Cici-core-v<目标版本>.patch`（内容是上一版到该版的 diff）；
- 审核报告命名：`Cici内核v<被审版本>审核.md`。

License: MIT，见仓库根 [LICENSE](../LICENSE)。
