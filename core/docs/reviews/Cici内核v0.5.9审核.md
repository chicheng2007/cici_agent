# Cici 内核 v0.5.9 审核：模块化程度

> 对象：`D:\1\Cici-core-v0.5.9`（200 用例全绿，`cici/core` 已有 models / invariants / kernel 三层）
> 问题：**核心模块化了吗？** 答案分两半：**结构上是的，功能上还不够** —— 这轮把剩下三块混装的也拆开，
> 并顺带揪出一个从 0.5.6 起就埋着的重复定义。交付 `Cici-core-v0.5.10`，**200 用例全绿**，五套 fuzz 全 0。

---

## 1. 体检结果（拆分前）

用 AST 扫 `cici/core` 的 import 边，算出依赖图与每个文件的"职责数"：

| 模块 | 行数 | 里面装了几件事 |
|---|---|---|
| `kernel.py` | 601 | 循环 / 压缩钩子 / 重试 / 分派 / 收尾 |
| `llm.py` | 445 | 宽松解析 + usage 解析 + HTTP 客户端 + Mock + 测试工厂 |
| `record.py` | 310 | 写入器 + 读取/重建 + 格式版本 |
| `invariants.py` | 228 | 配对 / 单元切分 / 压缩校验（单一） |
| `models.py` | 98 | 数据类（单一） |

**依赖无环**（DFS 验证），但 `llm.py` 和 `record.py` 各混了 4 件事，`kernel.py` 里还有
三个纯函数被写成方法（`_as_tool_call` / `_safe_dispatch` / `_sentinel`）。

---

## 2. 拆完的样子

```
叶子    events.py    38   事件对象与 kind 表
        models.py   116   Budget / Task / Result + estimate_step_cost（纯函数）
        usage.py     73   extract_usage + 各家字段候选
        parsing.py  229   loose_json / parse_text_calls / tool_calls_of / sanitize
        invariants.py 228 配对 / 单元切分 / 压缩改写校验
        dispatch.py  48   as_tool_call / sentinel / dispatch_tool
        journal.py  120   读取与重建（坏行跳过、run_id 过滤、checkpoint 起算）
中间    record.py   214   只追加的 Recorder（seq 同步 + 跨进程锁）
        llm.py      166   OpenAILLM / MockLLM / LLMError / call / answer
        kernel.py   575   Kernel：循环 + 钩子 + 重试 + 收尾
```

依赖（全部单向，无环）：

```
kernel → dispatch, invariants, models, parsing, usage, record, llm, events
llm    → parsing, usage
record → journal
dispatch → invariants
```

`llm.py` / `record.py` / `kernel.py` 都保留旧名字的 re-export，所以

```python
from cici.core.kernel import check_rewrite, units_of, Budget        # ✓
from cici.core.llm import sanitize, tool_calls_of, extract_usage    # ✓
from cici.core.record import load_state, FormatError                # ✓
```

全部照常工作。`cici/core/__init__.py` 改成从"真正的家"导入，不再借道 `kernel`/`llm`。

**为什么 `kernel.py` 还是 575 行**：剩下的是一个类，30 个方法全是"同一个循环的不同阶段"，
都吃 `self` 的 `msgs` / `run_tail` / `_pending_usage` / `_stop`。再拆只能上 mixin，
只会让读代码的人从 `kernel.py` 跳到 3 个文件才能拼出一次 run 的完整流程——那是反模块化。
575 行 = 一个类该有的体量。

---

## 3. 拆分时揪出的真 bug：`_FAKE_CALL` 重复定义

按名字搬代码时 `_FAKE_CALL` 被搬成了**旧的那份**。查下去发现 `0.5.6` 修嵌套参数时留下了两份：

```python
# 第 40 行（旧，死代码）
_FAKE_CALL = re.compile(r'\{\s*"name"...\s*:\s*(\{.*?\})\s*\}', re.S)
# 第 47 行（新，生效）
_FAKE_CALL = re.compile(r'\{\s*"name"...\s*:\s*(?=\{)', re.S)
```

后者覆盖前者，所以线上一直是对的——**但任何"按名字抽取"的重构都会静默拿到死代码**。
本轮就中了：拆完 `parse_text_calls` 拿到旧 pattern，`m.end()` 落在 `}` 之后，
`_scan_object` 返回 `None`，`{"name":"x","arguments":{"a":{"b":1}}}` 的 arguments 变空
（工具不执行、模型死循环）—— 5 个测试立刻红。

修法：删死定义，只留 lookahead + `_scan_object`。并把"同模块同名定义"写进 CHANGELOG，
因为下一步若还有人做代码搬迁，还会踩。

---

## 4. 验证

| 检查 | 拆分前 | 拆分后 |
|---|---|---|
| 单元测试 | 200 | **200**（一个没改，全部通过） |
| 深 fuzz（六维） | 500 → 0 | **300 → 0** |
| 常规 fuzz | 200 → 0 | **100 → 0** |
| HTTP fuzz | 200 → 0 | **60 → 0** |
| 集成 fuzz | 100 → 0 | **40 → 0** |
| 工具层 fuzz | 100 轮 → 0 | **40 轮 → 0** |
| `python3 -m cici.demo` | 正常 | 正常 |

`tests/` 一行未改 —— 这是"重构没动契约"的硬证据。

---

## 5. 还算不算"模块化"？逐条对照

| 标准 | 现状 |
|---|---|
| 单一职责 | 9 个模块，每个一句话能说清（见 §2 表） |
| 依赖单向 | 是，DFS 验证无环 |
| 接口稳定 | 旧导入路径全部可用；`cici` / `cici.core` 的 `__all__` 未变 |
| 可测试性 | 纯函数（parsing/invariants/usage/dispatch/models）无状态，可单测；`Kernel` 仍靠 mock LLM |
| 可替换性 | `OpenAILLM` 与 `MockLLM` 同接口；`Recorder` 与内核解耦（内核只调 append/checkpoint） |
| 无隐式全局 | `_SYNTH_SEQ` 在 parsing（进程内单调，线程安全）；其余无共享可变状态 |

还不算"完全模块化"的地方：

- `Kernel` 内部直接 `new Recorder`（`resume` 时），没有注入点；想换存储（SQLite / 远端）
  得改内核。可以用 `task` 或构造参数注入 `recorder_factory`，但目前只有一个实现，不必。
- `Build` 的 dispatch 与 `tools/__init__.py` 的 `SPECS` 混在一起（180 行），要换工具集得改这个文件。
- `demo.py` 依赖 `cici.core` 的公开面，没问题，但它属于示例而非内核。

---

## 6. 交付

| 路径 | 说明 |
|---|---|
| `D:\1\Cici-core-v0.5.10\` | 最终版（`__version__ = 0.5.10`），`cici/core` 11 个文件、**200 用例全绿** |
| `D:\1\Cici-core-v0.5.10.patch` | `0.5.9 → 0.5.10` 全量补丁（1190 行） |
| `D:\1\Cici-core-v0.5.9\` | 上一轮交付版，原样保留 |

```bash
cd D:/1/Cici-core-v0.5.10
python3 -m unittest discover -s tests        # 200 tests OK
python3 -m cici.demo
python3 scripts/fuzz_cici_deep.py 300
python3 scripts/fuzz_cici.py 100
python3 scripts/fuzz_http.py 60
python3 scripts/fuzz_integration.py 40
python3 scripts/fuzz_tools.py 40
```
