//! 用量计量（对应 Python engine/usage.py）：token 提取、异常归一、成本估算。

use crate::engine::models::Usage;
use serde_json::Value;

/// 从 provider 返回的原始 usage 提取异常字段并归一（Python: extract_usage）
pub fn extract_usage(raw: &Value) -> Usage {
    Usage::from_value(raw)
}

/// 估算额外 token 用量（Python: estimate_step_cost 的 token 部分）
pub fn estimate_tokens(text_len: usize) -> i64 {
    // 近似：4 字符 ≈ 1 token（与 Python 的启发式一致）
    (text_len as i64 + 3) / 4
}

/// 检测 usage 是否为空（触发 metering_gap）
pub fn is_blank(raw: &Value) -> bool {
    raw.as_object().map_or(true, |o| o.is_empty())
}

/// 合并两个 usage（原地）
pub fn merge(total: &mut Usage, delta: &Usage) { total.add(delta); }
