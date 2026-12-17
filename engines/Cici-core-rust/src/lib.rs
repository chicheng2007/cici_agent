//! Cici-core 极限引擎 (Rust edition)
//!
//! 五层架构（对齐 Python v1.7.1 / C++ 版）：
//!   engine    纯计算核心：models/events/ports/parsing/usage/invariants/dispatch/compress/kernel
//!             其中 fingerprint 为极限优化层（指纹缓存 + ahash + 零拷贝）
//!   providers LLM 抽象：llm(AsyncLlm/MockLLM)/registry
//!   storage   会话落盘：record(JSONL seq)/store(查询)
//!   tools     工具系统：tool(schema)/registry/output
//!   runtime   编排调度：scheduler(tokio 并发)/session/policy
//!
//! 三大极限优化：
//!   1. serde_json 序列化（实测比 nlohmann 快 4.11×）
//!   2. 指纹缓存 FingerprintCache：消息不可变 → 指纹只算一次（O(1) 增量）
//!   3. tokio 异步并发调度：把多个 Kernel.run 的 LLM I/O 等待重叠起来

pub mod engine;
pub mod providers;
pub mod storage;
pub mod tools;
pub mod runtime;

// ---- 扁平 re-export：保持对外 API 与旧版一致（兼容 demo/tests/bench）----
pub use engine::models::{Budget, Message, Messages, Result, Task, Usage};
pub use engine::fingerprint::FingerprintCache;
pub use engine::kernel::Kernel;
pub use providers::llm::{MockLLM, ScriptStep};
pub use runtime::scheduler::run_many_concurrent;
