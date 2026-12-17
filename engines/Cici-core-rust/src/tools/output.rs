//! 工具输出归一化（对应 Python tools/output.py）：把任意工具返回值收敛为字符串。

use serde_json::Value;

/// 工具结果 → 字符串（对齐 Python 的 str 归一）
pub fn normalize(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        Value::Null => "None".into(),
        Value::Bool(b) => if *b { "True".into() } else { "False".into() },
        Value::Number(n) => n.to_string(),
        _ => v.to_string(),
    }
}

/// 截断过长输出（防止撑爆上下文）
pub fn truncate(s: &str, max_chars: usize) -> String {
    let chars: Vec<char> = s.chars().collect();
    if chars.len() <= max_chars { return s.to_string(); }
    let mut out: String = chars[..max_chars].iter().collect();
    out.push_str("…[truncated]");
    out
}
