# Cici 内核 v0.5.8 审核：清尾 + 拆分

> 对象：`D:\1\Cici-core-v0.5.8`（189 用例全绿）
> 这一轮两件事：把上一轮报告里剩下的四条**真**问题修掉，然后把 800 行的 `kernel.py` 按职责拆开。
> 交付 `Cici-core-v0.5.9`，**200 用例全绿**，五套 fuzz 全 0。

---

## 1. 拆：内核分三个文件

| 文件 | 行数 | 内容 |
|---|---|---|
| `cici/core/models.py` | 98 | `Budget` / `Task` / `Result` —— 不依赖任何内核模块，driver / CLI 可以直接 import |
| `cici/core/invariants.py` | 228 | `heal_orphan_tool_calls` / `verify_pairing` / `units_of` / `check_rewrite` 及配套纯函数 |
| `cici/core/kernel.py` | 601 | `Kernel`：循环 + 压缩钩子 + 重试 + 分派 + 收尾 |
| （原） | 800+ | 三块混在一起 |

**兼容性**：`kernel.py` 保留全部旧名字的 re-export，所以

```python
from cici.core.kernel import check_rewrite, units_of, Budget   # 老写法照常可用
```

成立（`scripts/fuzz_cici.py` 里的 `from cici.core.kernel import _is_subsequence` 也没断）。
`cici/core/__init__.py` 改为从各自模块直接导入，`cici/__init__.py` 与所有公开名字不变。

**为什么不拆得更多**：`Kernel` 的其余方法都吃 `self` 的循环状态（`msgs` / `run_tail` /
`_pending_usage` / `_stop`），拆成 mixin 只会让调用链跳来跳去。纯函数搬走、数据类搬走，
剩下的就是一个类该有的样子。

---

## 2. 修：四条真问题

### N5 压缩器追加的消息不校验形状（P1）

```python
def bad(msgs):
    return msgs + [{"content": "摘要"}]      # 缺 role
```

`check_rewrite` 只比内容指纹（这条是"新"的）和 tool_call id，于是**放行**。
进去之后模型视图最后一条没有 `role`，真 provider 直接 400 —— 而且这 400 会被内核当
`LLMError` 重试 4 次，每步都白跑。

同类：`role=tool` 缺 `tool_call_id`；`assistant` 既无 `content` 也无 `tool_calls`。

修法：追加单元逐条校验（`_unit_shape_error`）：

```python
role 必须在 {system, user, assistant, tool}
role == "tool"  → 必须有 tool_call_id
role == "assistant" → tool_calls 要么是 list，要么 content 非空
```

合法摘要 `{"role": "system", "content": "[摘要]"}` 仍然过（`prune+append`）。

### N6 坏历史 `tool_calls` 不是 list 时崩（P1）

手工改过、旧版本写的、或外部工具生成的 JSONL 里可能出现 `"tool_calls": {}`。
`heal_orphan_tool_calls` / `verify_pairing` / `_unit_ids` / `units_of` 都会 `for c in ...`
遍历 dict 的 key，然后 `c.get(...)` 炸 `AttributeError` —— resume 直接失败，连 `Result` 都没有。

修法：四处 + `sanitize` / `tool_calls_of` 全部 `isinstance(..., list)` 防御；
`verify_pairing` 明确报 `第 N 条 assistant 的 tool_calls 不是 list`（比静默忽略好，
它本来就是检查损坏的）。

### N1 多进程写同一 JSONL 时 `seq` 撞号（P2）

0.5.8 只做了"写前比对文件大小"，两个进程**真同时**写仍可能拿到同一水位。
现在加跨进程锁：

```python
POSIX   → fcntl.flock(fd, LOCK_EX)
Windows → msvcrt.locking(fd, LK_LOCK, 1)
锁文件   → <日志>.lock（拿不到就退化为无锁，不因环境差异把记录写死）
```

`append` 全程持锁：`_sync_from_file` → 组装 → 写 → flush → 解锁。
实测 **3 个进程并行各写 15 条 → `seq = 1..45` 唯一**（测试用 `subprocess` 起三个解释器，
Windows/Linux 都能跑）。

### N3 判据视图不落盘（P2）

0.5.8 的 `judge_history` 用"当前历史"当种子，但压缩会把早期证据从 `msgs` 里 prune 掉——
续跑时那部分就没了。现在开了 `judge_history` 时，压缩把 `run_tail` 一起写进 checkpoint：

```python
recorder.checkpoint(new_msgs, step, run_tail=self._run_tail)
load_state(path)["run_tail"]          # 续跑时优先用它
```

默认（`judge_history=False`）不写，避免 JSONL 体积翻倍。测试覆盖：checkpoint 里有
`run_tail`、续跑判据以快照为准（`reason=success`）、默认不写。

### N7 记录失败会带走整个 run（P2）

`Kernel.close()` 之后再跑、磁盘满、只读挂载 → `Recorder.append` 抛
`ValueError`/`OSError`，原来直接穿透 `run()`。现在 `_record` 捕获并发
`record_error` 事件（新 kind），run 照常收尾。顺带补了 `Recorder.__del__` 关锁文件
（`-W error::ResourceWarning` 下不再报 `unclosed run.jsonl.lock`）。

---

## 3. 结论不修：N2 深分页

上一轮报告把"从 20 MB 文件第 N 行读要扫过前 N 行"列为已知问题。这轮实测：

| start_line | 15 MB / 18 万行文件 |
|---|---|
| 1 | 0.6 ms |
| 10,000 | 0.6 ms |
| 90,000 | 4.0 ms |
| 179,000 | 7.9 ms |
| 180,001（越界） | 17.4 ms |

`read_file` 的上限本来就是 20 MB，最坏 8 ms。**不构成问题**——建行索引只会引入缓存失效的
复杂度。这条从"已知问题"降级为"已测量"，`_iter_lines` 保持 `islice` 的无索引实现。

---

## 4. 验证

| 检查 | v0.5.8 | v0.5.9 |
|---|---|---|
| 单元测试 | 189 | **200**（新增 `tests/core/test_round6.py` 11 条） |
| `-W error::ResourceWarning` | 有 1 条锁文件告警 | **无** |
| 深 fuzz（六维） | 500 → 0 | **500 → 0** |
| 常规 fuzz | 200 → 0 | **200 → 0** |
| HTTP fuzz | 200 → 0 | **200 → 0** |
| 集成 fuzz | 100 → 0 | **100 → 0** |
| 工具层 fuzz | 100 轮 → 0 | **100 轮 → 0** |
| `python3 -m cici.demo` | 正常 | 正常 |

拆分后再跑一遍全部 fuzz，确认没有因为 `import` 路径变化引入回归。

---

## 5. 还剩什么

| 项 | 说明 |
|---|---|
| 深分页 | 已测量，8 ms 上限，不修 |
| 判据视图体积 | `judge_history=True` 时 checkpoint 会存两份（`msgs` + `run_tail`），大历史下 JSONL 翻倍；可以改成"只存被 prune 掉的那段"，等真有超长题再说 |
| 多进程锁的粒度 | 锁是"整个 append"粒度的，不是事务；如果两个进程同时 resume 同一文件，历史语义仍是"两人都在写同一个 run"，锁只保证 `seq` 不撞、行不交错 |
| `KERNEL.md` 的模块图 | 文档里"对应代码"一行现在应该列三个文件，已改；§ 里的内部函数清单仍按旧结构组织，读起来还算顺 |

---

## 6. 交付

| 路径 | 说明 |
|---|---|
| `D:\1\Cici-core-v0.5.9\` | 最终版（`__version__ = 0.5.9`），**200 用例全绿**，`cici/core/{models,invariants,kernel}.py` |
| `D:\1\Cici-core-v0.5.9.patch` | `0.5.8 → 0.5.9` 全量补丁（1212 行，含拆分） |
| `D:\1\Cici-core-v0.5.8\` | 上一轮交付版，原样保留（189 用例） |

```bash
cd D:/1/Cici-core-v0.5.9
python3 -W error::ResourceWarning -m unittest discover -s tests   # 200 OK
python3 scripts/fuzz_cici_deep.py 500
python3 scripts/fuzz_cici.py 200
python3 scripts/fuzz_http.py 200
python3 scripts/fuzz_integration.py 100
python3 scripts/fuzz_tools.py 100
```
