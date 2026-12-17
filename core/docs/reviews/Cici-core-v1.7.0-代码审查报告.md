# Cici-core v1.7.0 代码审查报告

> 审查对象：`Cici-core-v1.7.0`（LLM Agent 内核 + 工具层 + runtime 层，Python）  
> 审查时间：2026-12-10　环境：Python 3.11.1 / Ubuntu 22.04  
> 审查范围：engine / providers / storage / tools / runtime 五层核心源码 + 277 用例 + 9 个脚本 + 配套文档  
> 结论：**工程质量高于同类个人项目，架构扎实；发现 1 个交付缺陷、3 个中等级代码问题、3 个低优先级观察项。无高危安全漏洞或数据丢失缺陷。**

---

## 一、总体评价

| 维度    | 评价    | 说明                                                             |
| ----- | ----- | -------------------------------------------------------------- |
| 架构分层  | ★★★★★ | 五层单向依赖无环，`test_layers` 用 AST 扫描 import 守契约，兼容层 `cici.core` 全转发 |
| 正确性设计 | ★★★★★ | 六条不变量 + 两个视图解绑 + checkpoint + 孤儿自愈，均为 fuzz 驱动的真实 bug 修复        |
| 异常健壮性 | ★★★★☆ | dispatch/工具/判据/观测/recorder 均有兜底；个别边界（分段 content）未归一化           |
| 安全意识  | ★★★★☆ | 威胁模型诚实（明确无沙箱）、环境白名单、路径锁定；审批默认 fail-open 需注意                    |
| 可维护性  | ★★★☆☆ | 文档用例数三处矛盾；`estimate_step_cost` 双实现；部分历史文档未同步                   |
| 交付完整性 | ★★☆☆☆ | **缺 `tests/__init__.py`，README 给出的测试命令在干净环境失败**                |

一句话：**这是一个"被认真打磨过"的内核**，注释里记录了每一处修过的坑和性能账，从 CHANGELOG 到 fuzz 报告形成了完整的证据链。下列问题多为打磨过程中的"缝"，不是结构性缺陷。

---

## 二、运行验证（实测）

| 检查项                     | 命令                                      | 结果                                          |
| ----------------------- | --------------------------------------- | ------------------------------------------- |
| 全部单元测试                  | `python3 -m unittest discover -s tests` | ❌ 277 跑 276 通过，1 error（`tests.core` 导入失败）   |
| 补 `tests/__init__.py` 后 | `discover -s tests -t .`                | ✅ **277 全绿**（15.8s）                         |
| 分层契约                    | `python3 -m unittest tests.test_layers` | ✅ 5 条全过                                     |
| 事件流演示                   | `python3 -m cici.demo`                  | ✅ 4 步走到 `success`，落盘 10 行 JSONL             |
| 模块 fuzz                 | `fuzz_modules.py 300`                   | ✅ 300 轮 ×8 组，失败 0                           |
| 工具 fuzz                 | `fuzz_tools.py 60`                      | ✅ 60 轮 ×20 操作，失败 0                          |
| 核心基准                    | `bench_core.py 3`                       | `Kernel.run` 21 步 15.70ms（沙箱机器，绝对值与文档不同属正常） |

---

## 三、发现的问题

### 🔴 P1 — 交付缺陷：`tests/` 顶层缺 `__init__.py`，README 命令直接失败

**现象**：压缩包内 `tests/` 目录没有 `__init__.py`（`tests/core/`、`tests/tools/` 有）。而 `tests/core/test_fuzz_round3.py:56` 使用绝对导入：

```python
from tests.core.test_http_robustness import serve
```

以 README / 审核报告给出的 `python3 -m unittest discover -s tests` 运行（`-s tests` 会把 `tests` 当作顶层包，模块名变成 `core.test_fuzz_round3`），该行抛 `ModuleNotFoundError: No module named 'tests.core'`。

**实测**：干净解压目录下 277 个用例报 1 error；`touch tests/__init__.py` 后改为 `discover -s tests -t .`，277 全部通过。

**影响**：任何按文档操作的人第一次运行都会看到"测试失败"，与文档声称的"277 全绿"矛盾。属于交付完整性问题，不影响产品代码逻辑。

**建议**：在 `tests/__init__.py` 补一个空文件并把 README / KERNEL.md 的命令统一为 `python3 -m unittest discover -s tests -t .`。注意 `test_fuzz_round3.py` 中还有注释掉的 `import tests` 残留，可一并清理。

---

### 🟠 P2 — 重复实现：`estimate_step_cost` 有两份，且 import 进来的那份是死代码

**现象**：同一逻辑存在两份完全相同的实现：

- `cici/engine/models.py:104` 公开函数 `estimate_step_cost(budget, cost_so_far, step, last_step_cost, msgs)`
- `cici/engine/kernel.py:564` 私有方法 `Kernel._estimate_step_cost(budget, cost_so_far, step, msgs)`

`kernel.py:34` 导入了 `estimate_step_cost` 并放入 `__all__` 导出，但运行时第 272 行调用的是 `self._estimate_step_cost`。即：**模块内 import 的公开版本从未被使用**，只是通过 `__all__` 暴露给外部。

**影响**：预算缺 usage 时的估算是"防超支"的核心逻辑，两处实现一旦只改一处（如调整估算系数），`Result` 对外导出的函数与实际计费行为会悄悄分叉。这是典型的"未来 bug 温床"。

**建议**：`Kernel._estimate_step_cost` 直接委托给 `models.estimate_step_cost(budget, cost, step, self._last_step_cost, msgs)`，保留单一实现；或删除公开版本，只留私有方法。

---

### 🟠 P2 — 分段 content（list）破坏 `Result.answer: str` 类型契约

**现象**：`parsing.sanitize()` 对 `content` 原样保留：

```python
content = msg.get("content")
clean["content"] = content if content is not None else (None if calls else "")
```

|                                                                                                                                             |         |
| ------------------------------------------------------------------------------------------------------------------------------------------- | ------- |
| 当 provider 返回多模态分段内容（如 `content=[{"type":"text","text":"flag{...}"}]`）时，list 被直接存入历史。`Result.last_text` 和 `answer` 出口因此返回 list，而类型标注是 \`str | None\`。 |

**实测**：

```python
s = sanitize({'role':'assistant','content':[{'type':'text','text':'hello'}]})
# s['content'] -> list
Result(reason='answer', answer=None, messages=[s]).last_text  # -> list，非 str
```

作者显然知道分段 content 的存在——`_is_pure_call` 明确写"provider 返回分段 content（list）时不能当文本处理"——但在 answer 出口没有归一化。

**影响**：调用方若对 `answer` 做 `re.search(...)`、`.startswith(...)` 或在 JSON 序列化后当字符串处理，会在多模态 provider 下抛 `TypeError`。`KERNEL.md` §10 实测记录的多家国模返回的都是字符串 content，所以当前不触发，但契约本身是漏的。

|                                                                                                                        |         |
| ---------------------------------------------------------------------------------------------------------------------- | ------- |
| **建议**：在 `sanitize` 中把 list 类型的 content 归并为一个字符串（拼接各 `text` 段），或至少在 `Result.last_text` / `answer` 出口做归一化，保证对外始终是 \`str | None\`。 |

---

### 🟠 P2 — 文档用例数三处互相矛盾，且均与实际不符

**现象**：

| 位置                          | 声称                            |
| --------------------------- | ----------------------------- |
| `README.md` 顶部 / 工作区 README | 277 用例                        |
| `README.md:335`             | 211 用例                        |
| `KERNEL.md:8`               | 161 内核 + 63 工具 + 10 运行时（=234） |
| `KERNEL.md:537` 标题          | 「测试覆盖（139 用例）」                |
| 实际 `grep -c "def test_"`    | 273 个方法（unittest 实测 277 条）    |

**影响**：文档可信度受损。读者无法判断哪个数字是当前值。KERNEL.md 第 537 行那一节还是 v0.4.x 时代的清单（连 `test_layers` 都没列进去）。

**建议**：统一为 277，并在版本号变更时同步更新；最好在 CI 里加一步从 `unittest` 输出自动填充用例数，避免手工维护。

---

### 🟡 P3 — 审批机制默认 fail-open（有意设计，但需显式提示）

**现象**：`Registry.dispatch`（tools/tool.py:106）：

```python
if tool.requires_approval and self.approval is not None:
    allowed = bool(self.approval(tool, args))
    ...
```

`exec` 工具在 `builtin.py` 标记为 `requires_approval=True`，但如果没有注入 approval 回调，**直接放行执行**。文档明确写了"没有回调 = 放行"，所以这是有意设计；但 `Kernel` 层本身是盲调 dispatch、不认识审批，`Tool.requires_approval` 只是标记位。

**影响**：从 `Session` 走会注入 `_ask_approval`，安全；但直接用 `Registry + Kernel` 的用户若以为"标了 requires_approval 就会被拦截"，会得到一个假的安全感。考虑到 `exec` 能 `rm -rf $HOME`，这个默认值值得强调。

**建议**：至少在 README 的"快速开始"和 `TOOLS.md` 安全边界处加一句醒目提示："审批需要上层注入回调；裸 Kernel/Registry 不执行审批"。若面向更保守场景，可提供 `fail_closed=True` 选项。

---

### 🟡 P3 — `ApprovalChannel.decide` 与超时分支的并发竞态

**现象**：`ask()` 在等待超时后写 `self._decisions[cid] = False`（approval.py:47），`decide()` 写 `self._decisions[call_id] = bool(allowed)` 并 `evt.set()`（第 59-60 行），两处对 `_decisions` / `_pending` 的访问都未加锁（`ask` 对 `_pending` 的读写加了锁，但 `_decisions` 没加）。

**影响**：在"用户点击批准"与"600s 超时"同时发生的极窄窗口，`ask` 的 `pop(cid, False)` 可能取到与用户意图相反的结果，或 `decide` 对一个已被 `ask` 清理的 call_id 写入孤立记录。GIL 下 dict 单步操作原子，实际后果有限。

**建议**：把 `_decisions` 的写入与读取也纳入 `self._lock`，并在 `decide` 里先判 `cid in self._pending` 再写，保证与 `ask` 的清理顺序一致。

---

### ⚪ 观察项 — `_track_repeat` 使用进程内随机化的 `hash()`

`kernel.py:559` 用 `hash(json.dumps(...))` 作为打转观测的 key。Python 3 的字符串 hash 带进程级盐（`PYTHONHASHSEED`），跨进程不稳定。但 `_recent` 是 Kernel 实例内的 deque，单次 run 内一致，**不影响功能**，仅说明该值不可跨进程比较/持久化。无需修改。

---

## 四、值得肯定的设计（不是问题，供参考）

1. **两个视图解绑 + checkpoint**：`msgs`（可压缩）与 `run_tail`（判据只增）在**对象层面**深拷贝隔离，压缩器原地改也污染不到判据；checkpoint 让"压缩后 resume"不会重建出双份历史。这是整个项目最精巧的一处。
2. **fuzz 驱动的 bug 修复链**：CHANGELOG 与 KERNEL.md 记录了 24 条真实 bug（合成 id 跨进程撞名、伪调用不回填导致孤儿 tool_call、envelope 被当参数等），每条都配有回归测试。不是臆造的防御。
3. **计费盲区不记 0**：缺 usage 时用历史均值/上一步成本估算，并设"连续 N 步"与"累计占比"两条止损线，明确写出"缺 usage 只会低估真实成本，可能超预算，不要说成不会超支"——这种诚实很难得。
4. **工具层威胁模型前置**：TOOLS.md §5.0 明说"没 chroot、没 namespace、能读整个文件系统、能 rm -rf $HOME"并给出"要公网运行请套 nsjail/容器"，避免用户误以为有沙箱。
5. **性能账做得细**：用 `functools.partial` 而非 lambda 捕获 self 避免引用环（实测 +12.7% → +0.3%），`SimpleQueue` 替代 `Queue`，`trigger_msgs` 跳过短历史的 deepcopy。每个优化都有数字。

---

## 五、修复优先级建议

| 顺序 | 事项                             | 工作量   | 收益                  |
| -- | ------------------------------ | ----- | ------------------- |
| 1  | 补 `tests/__init__.py` + 统一测试命令 | 5 分钟  | 消除"文档说全绿、实跑失败"的信任问题 |
| 2  | 合并 `estimate_step_cost` 双实现    | 10 分钟 | 消除预算逻辑分叉隐患          |
| 3  | answer 出口归一化分段 content         | 20 分钟 | 补齐 `str` 类型契约       |
| 4  | 统一文档用例数为 277                   | 10 分钟 | 文档可信度               |
| 5  | 审批 fail-open 提示 / decide 加锁    | 30 分钟 | 安全默认值与并发健壮性         |

> 说明：审查在解压副本上进行，未修改原始压缩包。上述 P1 修复（补 `tests/__init__.py`）已在副本验证有效，277 用例确实全绿——问题在交付物本身，而非代码逻辑。
