# Cici-core 极限引擎 (Rust Edition)

不限语言，只求最快。基于前期全部实证（瓶颈 = JSON 序列化 + LLM I/O），选用 Rust + tokio 异步并发 + 指纹缓存，实测端到端 2.35×、热路径 4.78×、多任务并发 7.82×。

## 设计决策

| 瓶颈 | 最优解 | 实测 |
|---|---|---|
| JSON 序列化（占 CPU 99.5%） | serde_json（默认 BTreeMap 天然 sort_keys） | 比 nlohmann 快 4.11× |
| 重复指纹计算 | FingerprintCache：Arc&lt;str&gt; 驻留池 + ahash | check_rewrite 再省 ~10% |
| LLM 网络 I/O | tokio 异步并发 run_many_concurrent | 8 任务 7.82× |
| 单元切分深拷贝 | units_ranges 零拷贝 [start,end) | 12.55 ms / 2000 |

## 五层架构（对齐 Python v1.7.1 / C++ 版）

和原始 Python 引擎一样，按 engine / providers / storage / tools / runtime 五层组织，模块各司其职：

```
Cici-core-rust/
├── Cargo.toml / Cargo.lock   # release: LTO=fat, codegen-units=1, panic=abort
├── src/
│   ├── lib.rs                 # 五层声明 + 扁平 re-export（兼容对外 API）
│   ├── engine/                # ① 纯计算核心（无 I/O）
│   │   ├── models.rs          # Task/Budget/Result/Usage/Message
│   │   ├── events.rs          # Event + EventSink
│   │   ├── ports.rs           # Dispatch / BeforeCall 端口 trait
│   │   ├── fingerprint.rs     # ★指纹缓存（Arc<str> 驻留 + ahash）
│   │   ├── parsing.rs         # tool_calls_of 文本兜底
│   │   ├── invariants.rs      # check_rewrite/units_of/units_ranges/heal（精确移植）
│   │   ├── usage.rs           # token 提取/估算/合并
│   │   ├── dispatch.rs        # 工具分发统一出口
│   │   ├── compress.rs        # 压缩钩子协议 + validate_rewrite
│   │   └── kernel.rs          # ★one-shot 主循环（async）
│   ├── providers/             # ② LLM 提供方
│   │   ├── llm.rs             # AsyncLlm trait + MockLLM
│   │   └── registry.rs        # provider 名注册表
│   ├── storage/               # ③ 会话落盘
│   │   ├── record.rs          # JSONL 追加记录器（带 seq 水位）
│   │   └── store.rs           # 会话记录查询
│   ├── tools/                 # ④ 工具系统
│   │   ├── tool.rs            # ToolSpec（OpenAI function schema）
│   │   ├── registry.rs        # 工具注册表 + as_tools()
│   │   └── output.rs          # 工具输出归一/截断
│   ├── runtime/               # ⑤ 编排调度
│   │   ├── scheduler.rs       # ★tokio 并发调度
│   │   ├── session.rs         # 多轮任务会话壳
│   │   └── policy.rs          # 停止/预算策略
│   ├── bin_tests.rs           # 18 项等价测试
│   ├── bin_bench.rs           # 极限基准
│   └── bin_demo.rs            # 演示
├── BENCH_DATA.md              # 实测数据
└── README.md
```

## Python ↔ Rust 模块对照

| Python v1.7.1 | Rust | 层 |
|---|---|---|
| `engine/models.py` | `engine/models.rs` | engine |
| `engine/events.py` | `engine/events.rs` | engine |
| `engine/ports.py` | `engine/ports.rs` | engine |
| `engine/parsing.py` | `engine/parsing.rs` | engine |
| `engine/invariants.py` | `engine/invariants.rs` | engine |
| `engine/usage.py` | `engine/usage.rs` | engine |
| `engine/dispatch.py` | `engine/dispatch.rs` | engine |
| `engine/compress.py` | `engine/compress.rs` | engine |
| `engine/kernel.py` | `engine/kernel.rs` | engine |
| （新增优化） | `engine/fingerprint.rs` ★ | engine |
| `providers/llm.py` | `providers/llm.rs` | providers |
| `providers/registry.py` | `providers/registry.rs` | providers |
| `storage/record.py` | `storage/record.rs` | storage |
| `storage/store.py` | `storage/store.rs` | storage |
| `tools/tool.py` | `tools/tool.rs` | tools |
| `tools/builtin.py` | `tools/registry.rs` | tools |
| `tools/output.py` | `tools/output.rs` | tools |
| `runtime/session.py` | `runtime/session.rs` | runtime |
| `runtime/policy.py` | `runtime/policy.rs` | runtime |
| （新增优化） | `runtime/scheduler.rs` ★ | runtime |

## 快速开始

```bash
cargo build --release
./target/release/cici-tests   # 18 passed, 0 failed
./target/release/cici-bench   # 极限基准
./target/release/cici-demo    # 演示
```

## 接入真实 LLM

实现 `AsyncLlm` trait 的 `async fn chat()` 即可接入任何 provider。网络 I/O 交给 tokio，`chat()` 内的 `await` 会被自动并发调度：

```rust
#[async_trait]
impl AsyncLlm for MyProvider {
    async fn chat(&self, msgs: &Messages, tools: &[Value]) -> Result<Value, String> {
        // reqwest::Client 异步请求，await 期间可并发处理其他任务
        ...
    }
}
```

## 与 Python v1.7.1 的等价性

- 不变量函数（units_of / check_rewrite / verify_pairing / heal_orphan）从 Python 精确移植。
- check_rewrite 覆盖 noop / prune / append / prune+append / 拒绝全部分支。
- 端到端差分：消息序列、reason、steps、answer 逐字段一致（18/18 测试通过）。
- `units_of` 为兼容 API（深拷贝）；热路径走 `units_ranges` 零拷贝。

## 实测数据摘要（best_of_5，5 核）

| 场景 | Python | C++零拷贝 | Rust |
|---|---|---|---|
| check_rewrite ×200 | 209.14 ms | 127.01 ms | **43.76 ms** |
| Kernel.run ×1 (20步) | 0.467 ms | 0.428 ms | **0.199 ms** |
| 8 任务并发 ×1步×10ms | — | — | **11.99 ms（7.82×）** |
