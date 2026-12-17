//! 停止策略（对应 Python runtime/policy.py）：统一的终止判定。

use crate::engine::models::Budget;

/// 停止原因
#[derive(Clone, Debug, PartialEq)]
pub enum StopReason {
    None,
    Steps,
    Cost,
    Seconds,
    Interrupted,
}

/// 给定当前步数与成本，判断是否应停止
pub fn should_stop(budget: &Budget, step: usize, cost: f64, interrupted: bool) -> StopReason {
    if interrupted { return StopReason::Interrupted; }
    if step >= budget.steps { return StopReason::Steps; }
    if let Some(limit) = budget.cost { if cost > limit { return StopReason::Cost; } }
    if let Some(limit) = budget.seconds {
        // 秒级预算由调用方注入 elapsed 判断，此处仅提供接口占位
        let _ = limit;
    }
    StopReason::None
}
