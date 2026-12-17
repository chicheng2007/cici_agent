//! 历史压缩：保留 head 2 单元 + 最近 keep 单元，中间折叠成一条 system 摘要。
//! 改写必须通过内核 `check_rewrite` 的不变量校验，否则原样返回。

use cici_rust::engine::invariants::{check_rewrite, units_ranges};
use cici_rust::engine::models::Messages;
use cici_rust::engine::usage::estimate_tokens;
use serde_json::json;

pub fn approx_tokens(msgs: &Messages) -> i64 {
    msgs.iter()
        .map(|m| {
            let s = m.get("content").and_then(|v| v.as_str()).unwrap_or("").len()
                + m.get("tool_calls").map(|v| v.to_string().len()).unwrap_or(0);
            estimate_tokens(s)
        })
        .sum()
}

/// 返回压缩后的历史；`mark` 记录校验结果（ok/rejected），供 JSONL 审计。
pub fn compact(history: &Messages, keep: usize, mark: &mut Option<String>) -> Messages {
    let units = units_ranges(history);
    if units.len() <= keep + 3 {
        return history.clone();
    }
    let head = 2usize.min(units.len());
    let split = units.len() - keep;
    if split <= head {
        return history.clone();
    }

    let mut out: Messages = Vec::new();
    for u in &units[..head] {
        out.extend_from_slice(&history[u.start..u.end]);
    }
    let dropped = split - head;
    // 摘要必须追加在末尾：内核 check_rewrite 只接受「删整单元 + 末尾追加」的改写，
    // 插在中间会被判为非法改写而整体拒绝。
    for u in &units[split..] {
        out.extend_from_slice(&history[u.start..u.end]);
    }
    out.push(json!({
        "role": "system",
        "content": format!(
            "[历史压缩] 中间 {dropped} 个单元（{} 条消息）已折叠成这条摘要，不是新指令。之前的工具调用与结果不再展开，需要时重新读取。",
            units[split].start - units[head].start
        )
    }));

    let mut cache = cici_rust::FingerprintCache::new();
    let (ok, how) = check_rewrite(history, &out, keep, &mut cache);
    *mark = Some(if ok { format!("ok({how})") } else { format!("rejected:{how}") });
    if ok {
        out
    } else {
        history.clone()
    }
}
