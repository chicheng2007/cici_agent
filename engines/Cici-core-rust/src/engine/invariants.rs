//! 不变量校验：与 Python v1.7.1 invariants.py 精确等价。
//! 关键优化：_unit_sig 走指纹缓存（相同单元只序列化一次），
//! units_of 用零拷贝区间索引（UnitRange{start,end}）避免 Vec<Vec> 深拷贝。

use crate::engine::fingerprint::FingerprintCache;
use crate::engine::models::{Message, Messages};
use ahash::AHashSet;
use serde_json::Value;

/// 零拷贝单元视图：[start, end) 区间
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct UnitRange { pub start: usize, pub end: usize }
impl UnitRange {
    #[inline] pub fn len(&self) -> usize { self.end - self.start }
}

/// units_of：把历史切成 assistant turn + 其后所有 tool 消息（零拷贝区间）
pub fn units_ranges(msgs: &Messages) -> Vec<UnitRange> {
    let mut units = Vec::new();
    let mut i = 0;
    while i < msgs.len() {
        let m = &msgs[i];
        let is_call = m.get("role").and_then(|v| v.as_str()) == Some("assistant")
            && m.get("tool_calls").and_then(|v| v.as_array()).map_or(false, |a| !a.is_empty());
        if is_call {
            let mut j = i + 1;
            while j < msgs.len() && msgs[j].get("role").and_then(|v| v.as_str()) == Some("tool") {
                j += 1;
            }
            units.push(UnitRange { start: i, end: j });
            i = j;
        } else {
            units.push(UnitRange { start: i, end: i + 1 });
            i += 1;
        }
    }
    units
}

/// 兼容 API：返回深拷贝的单元列表（等价 Python units_of）
pub fn units_of(msgs: &Messages) -> Vec<Messages> {
    units_ranges(msgs).into_iter()
        .map(|u| msgs[u.start..u.end].to_vec())
        .collect()
}

#[inline]
fn jstr<'a>(m: &'a Message, k: &str) -> &'a str {
    m.get(k).and_then(|v| v.as_str()).unwrap_or("")
}

/// _unit_ids：收集单元内所有 tool_call id 与 tool_call_id
fn unit_ids_of(msgs: &Messages, u: UnitRange, out: &mut AHashSet<String>) {
    for m in &msgs[u.start..u.end] {
        if let Some(id) = m.get("tool_call_id").and_then(|v| v.as_str()) {
            if !id.is_empty() { out.insert(id.to_string()); }
        }
        if let Some(calls) = m.get("tool_calls").and_then(|v| v.as_array()) {
            for c in calls {
                if let Some(id) = c.get("id").and_then(|v| v.as_str()) {
                    if !id.is_empty() { out.insert(id.to_string()); }
                }
            }
        }
    }
}

/// 单元指纹：用缓存（hit 则不重新序列化）
fn unit_sig_cached(msg_slice: &[Message], cache: &mut FingerprintCache) -> String {
    // 单元是多消息数组，指纹 = 该数组的 dump
    let v = Value::Array(msg_slice.to_vec());
    cache.get(&v).to_string()
}

/// verify_pairing：tool_call 与 tool 消息自洽检查
pub fn verify_pairing(msgs: &Messages) -> Option<String> {
    let mut open: Vec<String> = Vec::new();
    for (i, m) in msgs.iter().enumerate() {
        let role = jstr(m, "role");
        if role == "assistant" {
            if let Some(calls) = m.get("tool_calls").and_then(|v| v.as_array()) {
                for c in calls {
                    if let Some(id) = c.get("id").and_then(|v| v.as_str()) {
                        open.push(id.to_string());
                    }
                }
            }
        } else if role == "tool" {
            let id = jstr(m, "tool_call_id");
            match open.iter().position(|x| x == id) {
                Some(p) => { open.remove(p); }
                None => return Some(format!("第 {} 条 tool 消息没有对应 tool_call: {}", i, id)),
            }
        }
    }
    if open.is_empty() { None }
    else { Some(format!("未配对的 tool_call: {}", open.join(", "))) }
}

/// heal_orphan_tool_calls：为孤儿 tool_call 补一个空 tool 结果消息
pub fn heal_orphan_tool_calls(msgs: &Messages) -> Messages {
    let mut open: Vec<String> = Vec::new();
    let mut last_role = "";
    for m in msgs {
        let role = jstr(m, "role");
        if role == "assistant" {
            if let Some(calls) = m.get("tool_calls").and_then(|v| v.as_array()) {
                for c in calls {
                    if let Some(id) = c.get("id").and_then(|v| v.as_str()) {
                        open.push(id.to_string());
                    }
                }
            }
        } else if role == "tool" {
            let id = jstr(m, "tool_call_id");
            if let Some(p) = open.iter().position(|x| x == id) { open.remove(p); }
        }
        last_role = role;
    }
    let _ = last_role;
    open.into_iter().map(|id| serde_json::json!({
        "role": "tool", "tool_call_id": id, "content": "[orphaned tool call: no result produced]"
    })).collect()
}

/// _match_positions：kept 按序逐字节落在 old 的哪些下标；非子序列返回 None
fn match_positions(kept: &[UnitRange], old: &[UnitRange], msgs_new: &Messages, msgs_old: &Messages) -> Option<Vec<usize>> {
    let mut pos = 0;
    let mut out = Vec::new();
    for &u in kept {
        let target = &msgs_new[u.start..u.end];
        let mut found = false;
        while pos < old.len() {
            let cand = &msgs_old[old[pos].start..old[pos].end];
            if cand == target { out.push(pos); pos += 1; found = true; break; }
            pos += 1;
        }
        if !found { return None; }
    }
    Some(out)
}

/// _unit_shape_error
fn unit_shape_error(units: &[UnitRange], msgs: &Messages) -> Option<String> {
    for &u in units {
        for m in &msgs[u.start..u.end] {
            let role = jstr(m, "role");
            if !matches!(role, "system" | "user" | "assistant" | "tool") {
                return Some(format!("追加的消息 role 非法: '{}'", role));
            }
            if role == "tool" && m.get("tool_call_id").and_then(|v| v.as_str()).unwrap_or("").is_empty() {
                return Some("追加的 tool 消息缺 tool_call_id".into());
            }
        }
    }
    None
}

/// check_rewrite：压缩钩子合法性检查，返回 (是否接受, how)
pub fn check_rewrite(old: &Messages, new: &Messages, keep_last_units: usize, cache: &mut FingerprintCache) -> (bool, String) {
    if old == new { return (true, "noop".into()); }

    let old_units = units_ranges(old);
    let new_units = units_ranges(new);
    if new_units.is_empty() { return (false, "新历史为空".into()); }

    let head_len = old_units.len().min(2);
    for i in 0..head_len {
        if i >= new_units.len()
            || &old[old_units[i].start..old_units[i].end] != &new[new_units[i].start..new_units[i].end] {
            return (false, "头部单元（system / 首条 user）不可删除或修改".into());
        }
    }

    let mut old_ids: AHashSet<String> = AHashSet::new();
    for &u in &old_units { unit_ids_of(old, u, &mut old_ids); }
    let mut old_sigs: AHashSet<String> = AHashSet::new();
    for &u in &old_units { old_sigs.insert(unit_sig_cached(&old[u.start..u.end], cache)); }

    let mut reasons: Vec<String> = Vec::new();
    for split in (0..=new_units.len()).rev() {
        let kept = &new_units[..split];
        let added = &new_units[split..];

        let mut reused = false;
        for &u in added {
            let mut ids = AHashSet::new();
            unit_ids_of(new, u, &mut ids);
            if ids.iter().any(|id| old_ids.contains(id)) { reused = true; break; }
        }
        if reused { reasons.push("追加单元复用了旧的 tool_call id".into()); continue; }

        let mut dup = false;
        for &u in added {
            let sig = unit_sig_cached(&new[u.start..u.end], cache);
            if old_sigs.contains(&sig) { dup = true; break; }
        }
        if dup { reasons.push("追加单元是旧单元的副本（重排或重复）".into()); continue; }

        if let Some(e) = unit_shape_error(added, new) { reasons.push(e); continue; }

        let positions = match match_positions(kept, &old_units, new, old) {
            Some(p) => p,
            None => { reasons.push("保留部分不是旧单元的按序子集（可能原地改了字节）".into()); continue; }
        };

        if keep_last_units > 0 {
            let k = keep_last_units.min(old_units.len());
            let want: Vec<usize> = (old_units.len() - k..old_units.len()).collect();
            if positions.len() < k || positions[positions.len() - k..] != want[..] {
                reasons.push(format!("最近 {} 个旧单元必须原样保留", keep_last_units));
                continue;
            }
        }

        if added.is_empty() { return (true, "prune".into()); }
        // kept == old_units 语义：区间列表相等
        if kept == &old_units[..] { return (true, "append".into()); }
        return (true, "prune+append".into());
    }

    let mut uniq = Vec::new();
    for r in reasons { if !uniq.contains(&r) { uniq.push(r); } }
    (false, if uniq.is_empty() { "既不是删除整单元，也不是合法的末尾追加".into() } else { uniq.join("；") })
}

/// 兼容 API：无缓存版本
pub fn check_rewrite_plain(old: &Messages, new: &Messages, keep_last_units: usize) -> (bool, String) {
    let mut c = FingerprintCache::new();
    check_rewrite(old, new, keep_last_units, &mut c)
}
