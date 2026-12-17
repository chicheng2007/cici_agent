# Cici 内核 v0.5.10 审核：模块化到什么程度，以及性能账

> 对象：`D:\1\Cici-core-v0.5.10`
> 问题：**现在是不是「完全模块化」？** 答案：**结构上到了，工程上还差两步（且有一步有代价）**。
> 这轮把能零成本清的边界问题清干净，并立一条硬规矩：**模块化不许降低热路径性能**。
> 交付 `Cici-core-v0.5.11`，200 用例全绿，基准与 0.5.10 持平（±1%）。

---

## 1. 用工具量，而不是感觉

写了个 AST 体检脚本扫 `cici/`，看四件事：扇入扇出、跨模块私有符号、概念重复、内核是否直接依赖具体实现。

结果（v0.5.10，本轮修之前）：

| 问题 | 数量 | 例子 |
|---|---|---|
| 跨模块引用私有符号 | **7 处** | `kernel → invariants._unit_sig`、`record → journal._check_version` |
| 同名类/协议 | **1 组** | `LLM` Protocol 在 `kernel.py` 与 `llm.py` 各一份 |
| 缺 `__all__` 的模块 | **9 个** | 公共面靠"没下划线就算公开"猜 |
| 内核直接 `new` 具体实现 | 1 处 | `resume` 里 `Recorder(path, ...)` |
| 示例混在内核包里 | 1 个 | `cici/core/demo.py` |

---

## 2. 清掉的样子（v0.5.11）

| 项 | 处理 | 成本 |
|---|---|---|
| 重复 `LLM` Protocol | 内核直接用 `llm.LLM` | 0（纯类型） |
| 私有符号跨模块 | `_deadline` 搬回 `kernel`；`journal._meta_of/_check_version` 转公开名；`kernel` 不再 re-export 四个内部函数 | 0（导入期一次） |
| `__all__` | 9 个模块全部显式声明 | 0 |
| `demo` 位置 | 移到 `cici/demo.py`，`python3 -m cici.demo` 不变 | 0 |
| 存储端口 | `Kernel(..., recorder_factory=...)`，默认 JSONL | 只在 `resume` 调一次 |

体检复跑：**跨模块私有符号 0 处**，同名类只剩测试/脚本里的 mock（`ChaosLLM`、`TestHealOrder`），
`cici/core` 11 个文件全部有 `__all__`，`demo` 已出 core。

---

## 3. 性能账（这轮的重点）

### 3.1 方法

`scripts/bench_core.py`：五个热路径各跑多轮取最小值；跨版本用「两版交替、随机顺序、10 轮」，
避免 CPU 降频/缓存漂移造成的假差异。

| 热路径 | 0.5.10 | 0.5.11 | 变化 |
|---|---|---|---|
| `Kernel.run` 21 步 ×30 | 7.61 ms | 7.63 ms | **+0.3%** |
| `Recorder.append` ×2000（含锁+stat） | 18.26 ms | 18.23 ms | -0.2% |
| `check_rewrite` ×200（200 单元历史） | 159.44 ms | 160.00 ms | +0.4% |
| `parse_text_calls` ×2000 | 10.29 ms | 10.40 ms | +1.1% |
| `units_of` ×2000（200 单元） | 118.05 ms | 117.46 ms | -0.5% |

结论：**零退化**（±1% 在噪声内）。

### 3.2 但这轮真的踩到一个 12.7% 的坑

注入点第一版写得很自然：

```python
self.recorder_factory = recorder_factory or (
    lambda p: Recorder(p, model=getattr(self.llm, "model", None)))
```

lambda 捕获了 `self` → `Kernel ↔ 闭包` 互相引用 → 引用计数清不掉，只能等 GC。
基准里 `Kernel.run` 从 **7.61 ms 涨到 8.53 ms（+12.7%）**，交替 10 轮复现，不是噪声。

改成不捕获 `self`：

```python
self.recorder_factory = recorder_factory or partial(Recorder, model=getattr(self.llm, "model", None))
```

回到 +0.3%。这是整轮最值钱的一条经验：**注入可以，别在构造期造引用环**。

### 3.3 立规矩

模块化只允许切在两类位置：

1. **非热路径**：CLI、驱动、记录重建、示例、类型与 `__all__`；
2. **一次性开销**：构造 / `resume` / 进程启动。

禁止在「每步 / 每次工具调用 / 每个 token」路径上新增间接层、数据转换、校验或闭包。
`run_tail` 深拷贝、`check_rewrite` 的内容指纹、`Recorder` 的 `flock` + `stat` 都是有意的
**正确性**成本（各轮 fuzz 换来的），不在"模块化预算"里，也不再往上叠。

---

## 4. 那到底算不算「完全模块化」

按 DDD/六边形的标准逐条对：

| 标准 | 现状 |
|---|---|
| 单一职责 | ✅ 11 个文件，每个一句话 |
| 依赖单向无环 | ✅ 内核 → 8 个协作方；`record → journal`；`llm → parsing + usage` |
| 公共 API 显式 | ✅ 全部 `__all__`，外部不再 import 私有符号 |
| 概念不重复 | ✅ 只剩测试 mock 重名 |
| 可替换后端（LLM） | ✅ `LLM` Protocol + `MockLLM`/`OpenAILLM` |
| 可替换存储 | ⚠️ 可注入 `recorder_factory`，但内核仍直接 `load_state()` 读自己的格式——换存储得同时换读端 |
| 策略与机制分离 | ⚠️ `Kernel` 本身编排压缩钩子与判据回调；这是设计选择（内核就是"一次 run 的编排器"），不是缺陷 |
| 无隐式全局 | ⚠️ `parsing._SYNTH_SEQ` 是进程级计数器（线程安全，但跨 run 共享） |

**结论**：作为"一个内核库"，模块化已经到位；剩下两条 `⚠️` 是**有意的取舍**，
要消掉它们得引入读端口抽象（`state_reader`）与把判据/压缩再外提一层——
按 §3.3 的规矩，这些都会落进热路径或构造期，**收益是纯度，成本是复杂度**，暂时不做。

---

## 5. 验证

| 检查 | 结果 |
|---|---|
| 单元测试 | **200 全绿**（`tests/` 一行未改） |
| `python3 -m cici.demo` | 正常（实现已移到 `cici/demo.py`） |
| 深 fuzz | 200 → 0 |
| 常规 fuzz | 100 → 0 |
| HTTP fuzz | 60 → 0 逃逸 |
| 集成 fuzz | 40 → 0 |
| 工具层 fuzz | 40 轮 → 0 |
| 跨模块私有符号 | 0 |
| 重复定义/协议 | 0 |

---

## 6. 交付

| 路径 | 说明 |
|---|---|
| `D:\1\Cici-core-v0.5.11\` | 最终版（`__version__ = 0.5.11`），200 用例全绿 |
| `D:\1\Cici-core-v0.5.11\scripts\bench_core.py` | 热路径基准（可复跑） |
| `D:\1\Cici-core-v0.5.11.patch` | `0.5.10 → 0.5.11` 全量补丁（见文件） |
| `D:\1\Cici-core-v0.5.10\` | 上一轮交付版，原样保留 |

```bash
cd D:/1/Cici-core-v0.5.11
python3 -m unittest discover -s tests      # 200 OK
python3 scripts/bench_core.py 3            # 五项热路径
python3 -m cici.demo
```
