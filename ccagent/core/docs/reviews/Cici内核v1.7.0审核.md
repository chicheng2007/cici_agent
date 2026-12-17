# Cici v1.7.0：审批策略 + 模块化性能账

> 对象：`D:\1\Cici-core-v1.6.0`（269 用例）
> 这轮做审批策略，并按「模块化不能降低性能」的要求把账算清楚：跑了跨版本基准，
> 修回两处退化。交付 `Cici-core-v1.7.0`，**277 用例全绿**。

---

## 1. 审批策略

```python
from cici.runtime import ApprovalPolicy

rt = Runtime(llm, policy=ApprovalPolicy(require={"exec", "write_file"}, remember=True))
s.approve(call_id, True, remember=True)   # 本会话后续同类工具不再问
```

两层分开：

- `Tool.requires_approval` 决定「这个工具要不要走审批通道」；
- `ApprovalPolicy.require` 决定「走通道时要不要真的打扰前端」——
  不在名单里的（只读工具）直接放行，连事件都不发。

`remember=True` 时批准一次就把该工具从名单里拿掉；每个 `Session` 拿策略的一份拷贝，
所以「记住」不会串到别的会话（`test_policy_copy_is_per_session`）。

---

## 2. 模块化性能账

### 2.1 `Kernel.run` 相对 1.0.2

| 项 | 1.0.2 | 1.7.0 |
|---|---|---|
| `Kernel.run` 21 步 ×30 | 7.97 ms | **7.96 ms（-0.4%）** |
| `Recorder.append` ×2000 | 18.47 ms | 18.31 ms |
| `check_rewrite` ×200 | 166.5 ms | 163.7 ms |
| `parse_text_calls` ×2000 | 10.91 ms | 10.68 ms |
| `units_of` ×2000 | 127.4 ms | 124.8 ms |
| `dispatch read_file` ×500 | 31.7 ms | 31.9 ms |

（两版交替、随机顺序、5 轮取最小；其余项全在噪声内。）

**中间修掉的一处退化**：`_chat_with_retry` 为了分派流式，每步现造一个闭包 →
`Kernel.run` 从 7.97 涨到 8.30（**+4.1%**）。改成布尔判断后回到 -0.4%。

### 2.2 runtime 层（`scripts/bench_runtime.py`）

| 场景 | 耗时（21 步一轮） |
|---|---|
| `Kernel`（无 recorder） | 0.25 ms |
| `Kernel + Recorder` | 1.09 ms |
| `Session`（异步，默认） | 5.35 ms |
| `Session(sync=True)` | **1.78 ms** |

- **`sync=True` 几乎没有额外开销**（比 Kernel+Recorder 只多 0.69ms：Session 构造 / meta / store）；
- 异步多出的 ~4.3ms 是**跨线程事件分发**的成本（`send` 立刻返回的代价）：子线程跑 CPU 密集的
  循环，主线程每次被队列唤醒都要抢 GIL。真实模型每步 200ms 时 <0.1%；
  脚本 / 批量跑题就用 `sync=True`。
- 顺手把事件队列从 `queue.Queue` 换成 `queue.SimpleQueue`（C 实现，put 不拿锁），
  异步 5.10 → 4.46ms（噪声内但方向是对的）。

### 2.3 结论

- **分层 + 目录拆分本身零成本**：`Kernel.run`、工具 dispatch、render、clean_env 与 1.0.2 持平；
- **新加的 runtime 层**有两条成本，都量过、都有开关：异步事件分发（功能需要）、
  JSONL 记录（1.0.x 既有）；
- 没有为了模块化在热路径上加间接层。

---

## 3. 验证

| 检查 | 结果 |
|---|---|
| 单元测试 | **277 全绿**（内核 161、工具 63、运行时 20、架构 5、存储 10、流式 11、策略 7） |
| 跨版本基准 | `Kernel.run` -0.4%，其余噪声内 |
| runtime 基准 | 异步 5.35ms / 同步 1.78ms（裸内核 0.25ms） |
| `python3 -m cici.demo` | 正常 |

---

## 4. 交付

| 路径 | 说明 |
|---|---|
| `D:\1\Cici-core-v1.7.0\` | `__version__ = 1.7.0`，277 用例全绿 |
| `D:\1\Cici-core-v1.7.0.patch` | `1.6.0 → 1.7.0`（651 行） |
| `D:\1\Cici-core-v1.6.0\` | 上一版，原样保留 |

```bash
cd D:/1/Cici-core-v1.7.0
python3 -m unittest discover -s tests     # 277 OK
python3 scripts/bench_runtime.py 15       # 四组对照
python3 scripts/bench_core.py 3
```
