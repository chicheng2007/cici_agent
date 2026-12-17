//! 会话存储查询（对应 Python storage/store.py + jsonl.py）：读取 JSONL 会话记录。

use crate::storage::record::RecordError;
use serde_json::Value;
use std::path::Path;

/// 读取一个 JSONL 记录文件的所有记录
pub fn read_all<P: AsRef<Path>>(path: P) -> Result<Vec<Value>, RecordError> {
    let content = std::fs::read_to_string(path)?;
    let mut out = Vec::new();
    for line in content.lines() {
        if line.trim().is_empty() { continue; }
        if let Ok(v) = serde_json::from_str::<Value>(line) { out.push(v); }
    }
    Ok(out)
}

/// 按 kind 过滤记录
pub fn filter_by_kind<'a>(records: &'a [Value], kind: &str) -> Vec<&'a Value> {
    records.iter().filter(|v| v.get("kind").and_then(|x| x.as_str()) == Some(kind)).collect()
}

/// 统计记录条数
pub fn count(records: &[Value]) -> usize { records.len() }
