//! 并发调度器：端到端极限加速的核心。
//!
//! 引擎瓶颈是 LLM 网络 I/O（每步一次）。串行执行 N 个任务 = N × 总延迟；
//! 用 tokio 把 N 个 Kernel.run 并发，I/O 等待互相重叠 → 墙钟时间接近单个任务。
//! 这是任何"语言级微优化"都无法企及的数量级加速。

use crate::engine::kernel::Kernel;
use crate::engine::models::{Result, Task};
use crate::engine::ports::Dispatch;
use crate::providers::llm::AsyncLlm;
use futures::future::join_all;

/// 并发运行多个任务（每个任务用同一套 LLM/工具）。
/// 返回顺序与输入 tasks 一致。
pub async fn run_many_concurrent(
    llm: &dyn AsyncLlm,
    dispatch: &dyn Dispatch,
    tools: &[serde_json::Value],
    tasks: Vec<Task>,
) -> Vec<Result> {
    let futures = tasks.into_iter().map(|task| async move {
        let mut k = Kernel::new(llm, dispatch, tools);
        k.run(&task).await
    });
    join_all(futures).await
}
