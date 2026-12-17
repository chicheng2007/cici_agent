//! runtime 层：会话编排与并发调度（对应 Python cici/runtime/）
//!   - scheduler ★tokio 并发调度（极限加速核心）
//!   - session   多轮任务会话壳
//!   - policy    停止/预算策略

pub mod scheduler;
pub mod session;
pub mod policy;
