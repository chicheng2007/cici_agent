# Cici 内核 v1.1.0：内置压缩策略

> 对象：`D:\1\Cici-core-v1.0.2`（200 用例）
> 为什么做这个：压缩的**钩子、护栏、checkpoint、`keep_last_units`、`judge_history` 全都在**，
> 但仓库里没有一个能直接用的 `before_call`——每个 driver 都要自己写一遍，长题跑两步就爆上下文。
> 这是「所有零件都在、只差组装」的缺口。交付 `Cici-core-v1.1.0`，**211 用例全绿**。

---

## 1. 设计

```
保留  system + 首条 user        题面与锚点，永不删
保留  最近 keep_last_units 个单元  近期线索 + 前缀缓存红利
中段  喂给摘要模型压成一段 system 摘要，追加在末尾
```

```python
from cici import Compressor
Compressor(summary_llm, keep_last_units=4, trigger_units=12).attach(kernel)
```

输出一定是 `check_rewrite` 能接受的最小改写：**只删整单元 + 末尾追加一条全新 system**。
摘要失败 / 空内容 → 退化成「只删不追加」（`how=prune`），仍然合法——宁可丢细节，不能把 run 弄崩。

摘要用量走 `report_external_usage("compress", usage)`，计入预算（压缩自己也要花钱）。

---

## 2. 做的过程中撞到的两个坑

### 坑一：摘要头部必须带轮次

第一次压缩追加 `[前情摘要] …`，第二次压缩时旧摘要还在 tail 里（`keep_last_units` 要求位置对齐），
新摘要内容若与它**逐字节相同**，`check_rewrite` 会判成「追加单元是旧单元的副本」而**整次回滚**。
于是历史再也压不下去——而 MockLLM/确定性摘要模型每次给的文本就是一样的。

修法：摘要头部带压缩次数 `[前情摘要 N] `。同一实例内 N 单调，天然唯一。

这条不是理论问题：测试 `test_repeated_calls_stay_legal` 一开始就红在这里。

### 坑二：每步的快照 deepcopy 让 noop 路径慢 274%

内核 `_apply_before_call` 每步都 `copy.deepcopy(msgs)`（0.5.4 的正确性护栏：策略原地改也能回滚）。
接上 Compressor 后，即使它判断「不用压」直接返回，这份快照照付：

| 场景 | MockLLM 基准（30 次 run × 21 步） |
|---|---|
| 无 `before_call` | 7.92 ms |
| `before_call = lambda m: m`（永远 noop） | 29.67 ms（**+274%**） |

绝对值是 **34µs/步**。真实模型每步 200ms 时可忽略，但没必要付：

- 策略可以声明 `trigger_msgs`（消息数不超过它时「一定不需要处理」）；
- `Kernel.set_before_call(fn)` 把它缓存成字段；
- 热路径上先看这个字段，命中就**连快照带调用一起跳过**（O(1)）。

| 场景（排除构造成本） | 时间 | 差 |
|---|---|---|
| 无钩子 | 7.01 ms | — |
| 接 `Compressor`（noop） | 7.04 ms | **+0.4%** |

触发压缩时才付：一次摘要请求 + 一次 `deepcopy`。相比「上下文涨到爆、每次重发整段历史」，是净赚。

> 备注：`kernel.before_call = fn` 直接赋值不会更新 `trigger_msgs` 缓存（保持保守：不跳过）。
> 想享受跳过，用 `set_before_call` / `Compressor.attach()`。

---

## 3. 验收（`tests/test_compress.py`，11 条）

| 断言 | 结果 |
|---|---|
| 短历史原样返回（`is` 同一对象，noop） | ✅ |
| 触发后 = 头 2 + 尾 K + 1 条摘要，保留的正是最近 K 个 | ✅ |
| `check_rewrite` 通过，`how=prune+append`，`keep_last_units` 位置对齐 | ✅ |
| `verify_pairing` 为 None | ✅ |
| 摘要抛 `LLMError` → 退化为 `prune`，仍合法 | ✅ |
| 摘要空内容 → 同上 | ✅ |
| 摘要用量回报（`compress` / 900 prompt tokens） | ✅ |
| 超长摘要按 `max_summary_chars` 截断 | ✅ |
| 真内核跑 30 步：压缩触发、摘要留在历史、`cost > 0`、JSONL 重建 == 内存 | ✅ |
| 连续两次压缩合法（轮次头） | ✅ |
| 5KB×10 的大工具输出不会把摘要请求撑爆 | ✅ |

---

## 4. 验证

| 检查 | 结果 |
|---|---|
| 单元测试 | **211 全绿**（内核 161、工具 50） |
| `python3 -m cici.demo` | 正常 |
| 深 fuzz（六维） | 150 → 0 |
| 常规 fuzz | 100 → 0 |
| 模块级 fuzz | 200 轮 × 8 组 → 0 |
| 性能 | `Kernel.run` 接压缩 noop 路径 **+0.4%** |

---

## 5. 交付

| 路径 | 说明 |
|---|---|
| `D:\1\Cici-core-v1.1.0\` | `__version__ = 1.1.0`，`cici/compress.py`，211 用例全绿 |
| `D:\1\Cici-core-v1.1.0\cici\compress.py` | `Compressor`（默认压缩策略） |
| `D:\1\Cici-core-v1.1.0\tests\test_compress.py` | 11 条 |
| `D:\1\Cici-core-v1.1.0.patch` | `1.0.2 → 1.1.0`（457 行） |
| `D:\1\Cici-core-v1.0.2\` | 上一版，原样保留 |

```bash
cd D:/1/Cici-core-v1.1.0
python3 -m unittest discover -s tests     # 211 OK
python3 -m cici.demo
```

下一步（按之前的排序）：第 5 个工具 PTY（pwn 题必需）→ `http` 工具（web 题）→ `scripts/probe.py`（实测五家 usage 字段）→ `cici/drivers/`（CTF 判据 + writeup）。
