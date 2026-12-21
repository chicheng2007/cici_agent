# 版本与改动记录规范

## 版本号

`MAJOR.MINOR.PATCH`，**1.0.0 起内核接口与 JSONL 格式冻结**：

| 递增 | 触发条件 |
|---|---|
| `MINOR` | 新增能力（新工具、CLI、模式分档），或**向后兼容**的事件字段 / JSONL 字段扩展 |
| `PATCH` | 修 bug、调 prompt、补文档、内部重构（不影响对外契约）。**bugfix 一律走 PATCH，不升 MINOR** |
| `MAJOR` | 破坏已冻结的契约：构造函数 / `dispatch` 契约 / 事件字段 / JSONL 格式 |

> `1.0.0` = `0.5.11` 的接口冻结版（代码零改动）。冻结清单见 `CHANGELOG.md` 的 `[1.0.0]` 条目。

版本号唯一来源：`cici/__init__.py` 里的 `__version__`。其他地方不硬编码。

## 每次改动的固定动作

1. 改代码
2. 改 `cici/__init__.py: __version__`
3. 在 `CHANGELOG.md` 顶部加条目（新增 / 变更 / 修复 / 移除，一句话说清**为什么**）
4. 提交：`git add -A && git commit -m "type(scope): subject"`
   - `type`：`feat` / `fix` / `docs` / `refactor` / `test` / `chore`
   - 例：`feat(tools): 增加 exec 工具与输出截断落盘`
5. 打标签：`git tag v0.x.y`
6. 备份：`bash scripts/backup.sh`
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
| `2.0.0` | Cici-core v2.0.0（自主维护，对齐 Pi 风格；MAJOR）：thinking 回传 / 工具集 `bash`·`read`·`write`·`edit` / 输出 50KB·2000 行 / Pi 分段 prompt（`cici/tools/prompt.py`）/ 审批策略 `exec`→`bash` |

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
| 工作区 | 全部文件 | `D:\piwork\Cici` | 有 |
| git 历史 | 每次提交 | `D:\piwork\Cici\.git` | 与源码同盘，一并丢 |
| bundle 快照 | 全部分支 + tag，单文件可 clone | `/mnt/d/piwork/_backups/Cici` | 不同目录，仍同盘 |
| 文档明文 | `*.md` + `docs/` 的 tar.gz | 同上 | 同上 |
| **内核归档** | 只含 `cici/` + `tests/` + 契约文档，解包即可跑测试 | `/mnt/d/piwork/_backups/Cici/core` | 同上 |
| **版本快照** | HEAD 的完整工作树（可直接浏览、直接跑测试），带 `SNAPSHOT.md` + sha256 清单 | `/mnt/d/piwork/_backups/Cici/snapshots` | 同上 |

同盘的备份只防误删和改坏，不防坏盘。要真防，把 `CICI_BACKUP_DIR` 指到另一块盘、
网络位置、或 `git remote add origin <远端>` + `git push --tags`（文档历史随仓库一起走）。

每次发布（tag 后）跑 `scripts/backup.sh`；重构前、写新模块前手动跑一次。

**内核单独归档**：`bash scripts/backup_core.sh`

- 只导出 `cici/` + `tests/` + `KERNEL.md` / `TOOLS.md` / `CHANGELOG.md` / `VERSIONING.md`，用 `git archive` 取 `HEAD`
- 落 `/mnt/d/piwork/_backups/Cici/core/Cici-core-v<版本>-<时间>.tar.gz`
- **解包后自动跑一遍全量测试，不通过就删掉这份备份**（备份不能只是"有文件"）
- 带 `.sha256`，保留最近 10 份
- 内核有改动、或对外发一版之后跑一次

**当前版本快照**：`bash scripts/snapshot.sh`
- 用 `git archive HEAD` 导出**完整工作树**到一个独立目录：
  `/mnt/d/piwork/_backups/Cici/snapshots/Cici-v<版本>-<时间>/`
- 目录里带 `SNAPSHOT.md`（版本 / commit / 时间 / 跑法），**可直接 `cd` 进去跑测试**
- 导出后自动跑一遍全量测试，不通过就删掉这份快照
- 自动清理 `__pycache__`，并生成逐文件 sha256 清单（`<快照>.sha256`）
- 不含 `.env` / 密钥（`.env` 从未入库）
- 每个发版或阶段性里程碑跑一次
