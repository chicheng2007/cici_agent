//! 会话层：JSONL 记录、历史恢复、system 剥离。

use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

use cici_rust::engine::models::Messages;
use cici_rust::storage::store;
use serde_json::Value;

pub fn now_secs() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

/// 历史里不保留 system（每轮由 Task.with_system 重新注入）
pub fn strip_system(msgs: &Messages) -> Messages {
    msgs.iter()
        .filter(|m| m.get("role").and_then(|v| v.as_str()) != Some("system"))
        .cloned()
        .collect()
}

/// 从 JSONL 取最后一条 `messages` 记录的完整消息序列，剥掉 system。
pub fn load_history(path: &Path) -> Option<Messages> {
    let recs = store::read_all(path).ok()?;
    for v in recs.iter().rev() {
        if v.get("kind").and_then(|k| k.as_str()) == Some("messages") {
            let msgs = v.get("data")?.get("messages")?.as_array()?;
            return Some(strip_system(&msgs.iter().cloned().collect()));
        }
    }
    None
}

/// 决定本次运行载入哪份历史：--resume > --session 已有记录
pub fn initial_history(
    resume: &Option<String>,
    out_dir: &Path,
    session: Option<&str>,
    rec_path: &Path,
) -> (Messages, Option<PathBuf>) {
    let source = match resume {
        Some(p) if p == "last" => crate::config::latest_record(out_dir),
        Some(p) if !p.is_empty() => Some(PathBuf::from(p)),
        _ => {
            if session.is_some() && rec_path.exists() {
                Some(rec_path.to_path_buf())
            } else {
                None
            }
        }
    };
    let msgs = source.as_ref().and_then(|p| load_history(p)).unwrap_or_default();
    (msgs, source)
}

/// 写一条记录（忽略错误：记录失败不应中断任务）
pub fn append(rec: &std::sync::Arc<std::sync::Mutex<Option<cici_rust::storage::record::Recorder>>>,
              kind: &str, step: usize, data: &Value) {
    if let Ok(mut g) = rec.lock() {
        if let Some(r) = g.as_mut() {
            let _ = r.append(kind, step, data);
        }
    }
}
