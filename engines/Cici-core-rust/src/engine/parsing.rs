//! 文本解析兜底：从 assistant 文本中提取伪 tool_call。
//! 主路径走正规 tool_calls；此模块处理模型把调用写在文本里的情况。

use crate::engine::models::{Message, ToolCall};
use serde_json::{json, Value};

/// 从消息中提取所有 tool_call（正规字段优先，文本兜底）
pub fn tool_calls_of(msg: &Message, valid_names: Option<&ahash::AHashSet<String>>) -> Vec<ToolCall> {
    let mut out = Vec::new();
    if let Some(calls) = msg.get("tool_calls").and_then(|v| v.as_array()) {
        for (i, c) in calls.iter().enumerate() {
            let id = c.get("id").and_then(|v| v.as_str()).unwrap_or("").to_string();
            let id = if id.is_empty() { format!("call_{}", i) } else { id };
            let fnobj = c.get("function");
            let name = fnobj.and_then(|f| f.get("name")).and_then(|v| v.as_str()).unwrap_or("").to_string();
            let args_raw = fnobj.and_then(|f| f.get("arguments")).and_then(|v| v.as_str()).unwrap_or("");
            let args = loose_json(args_raw).unwrap_or_else(|| json!({}));
            if name.is_empty() { continue; }
            if let Some(vn) = valid_names { if !vn.contains(&name) { continue; } }
            out.push(ToolCall { id, name, arguments: args });
        }
    }
    if !out.is_empty() { return out; }

    // 文本兜底：扫描形如 {"name": "xxx", "arguments": {...}} 的调用体
    let content = msg.get("content").and_then(|v| v.as_str()).unwrap_or("");
    if content.is_empty() { return out; }
    let mut depth = 0i32;
    let mut start = None;
    let bytes = content.as_bytes();
    for (i, &b) in bytes.iter().enumerate() {
        if b == b'{' {
            if depth == 0 { start = Some(i); }
            depth += 1;
        } else if b == b'}' {
            depth -= 1;
            if depth == 0 && start.is_some() {
                let s = start.take().unwrap();
                if let Some(obj) = loose_json(&content[s..=i]) {
                    let name = obj.get("name").or_else(|| obj.get("tool")).or_else(|| obj.get("tool_name"))
                        .and_then(|v| v.as_str()).unwrap_or("").to_string();
                    if !name.is_empty() {
                        if let Some(vn) = valid_names { if !vn.contains(&name) { continue; } }
                        let inner = obj.get("arguments").or_else(|| obj.get("args")).or_else(|| obj.get("parameters"));
                        let args = match inner {
                            Some(v @ Value::Object(_)) => v.clone(),
                            Some(v) => loose_json(v.as_str().unwrap_or("")).unwrap_or_else(|| json!({})),
                            None => json!({}),
                        };
                        out.push(ToolCall {
                            id: format!("text_{}", out.len()), name, arguments: args,
                        });
                    }
                }
            }
            if depth < 0 { depth = 0; }
        }
    }
    out
}

/// 宽松 JSON 解析：容忍外层包裹文本，提取第一个完整 JSON 值
pub fn loose_json(s: &str) -> Option<Value> {
    let s = s.trim();
    if s.is_empty() { return None; }
    if let Ok(v) = serde_json::from_str(s) { return Some(v); }
    // 提取第一个 { 到最后一个 }
    let start = s.find('{')?;
    let end = s.rfind('}')?;
    if end <= start { return None; }
    serde_json::from_str(&s[start..=end]).ok()
}
