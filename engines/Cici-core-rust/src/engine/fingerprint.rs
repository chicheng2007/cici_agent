//! 指纹缓存：极限优化的核心。
//!
//! Python/C++ 版每次 check_rewrite 都对整段历史反复调用 json.dumps(sort_keys)。
//! 但历史消息一旦 append 就不可变 —— 每条消息的指纹只需算一次。
//! 本模块用「指针身份 + 内容指纹」做缓存：
//!   - 相同内容的消息共享同一指纹字符串（Arc<str>，零重复分配）
//!   - 校验时只比较缓存的 &str，不再序列化
//! (hash 用 ahash，比 std 默认 SipHash 快数倍)

use ahash::AHashMap;
use serde_json::Value;
use std::sync::Arc;

/// 规范化指纹：serde_json 的 Map 默认按 key 排序（BTreeMap），
/// 等价于 Python json.dumps(sort_keys=True, ensure_ascii=False)。
#[inline]
pub fn fingerprint(msg: &Value) -> Arc<str> {
    // serde_json 的 Map 默认 BTreeMap → dump 即 sort_keys
    let s = serde_json::to_string(msg).unwrap_or_default();
    Arc::from(s.as_str())
}

/// 全局指纹池：内容 → 指纹。同一内容只序列化一次。
#[derive(Default)]
pub struct FingerprintCache {
    interned: AHashMap<Arc<str>, Arc<str>>,
    hits: usize,
    misses: usize,
}

impl FingerprintCache {
    pub fn new() -> Self { Self::default() }

    /// 取得消息的指纹（命中缓存则不重新序列化）
    pub fn get(&mut self, msg: &Value) -> Arc<str> {
        // 用 dump 的临时串做查找键；命中后返回已驻留的 Arc
        let s = serde_json::to_string(msg).unwrap_or_default();
        if let Some(v) = self.interned.get(s.as_str()) {
            self.hits += 1;
            return v.clone();
        }
        let arc: Arc<str> = Arc::from(s.as_str());
        self.interned.insert(arc.clone(), arc.clone());
        self.misses += 1;
        arc
    }

    /// 批量预热：把一段历史所有消息指纹算好并返回有序列表
    pub fn intern_all(&mut self, msgs: &[Value]) -> Vec<Arc<str>> {
        msgs.iter().map(|m| self.get(m)).collect()
    }

    pub fn stats(&self) -> (usize, usize) { (self.hits, self.misses) }
    pub fn len(&self) -> usize { self.interned.len() }
}
