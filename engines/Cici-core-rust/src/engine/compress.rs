//! 压缩钩子协议（对应 Python engine/compress.py）：
//! 定义压缩器接口与 check_rewrite 校验的接线约定。
//! 本引擎聚焦核心循环，压缩器由外部实现并通过 BeforeCall 端口注入 kernel。

use crate::engine::invariants::check_rewrite;
use crate::engine::fingerprint::FingerprintCache;
use crate::engine::models::Messages;

/// 压缩结果：是否接受 + 说明（等价 Python check_rewrite 的返回）
pub type CompactionVerdict = (bool, String);

/// 校验一次压缩改写是否合法（复用指纹缓存，零重复序列化）
pub fn validate_rewrite(
    old: &Messages,
    new: &Messages,
    keep_last_units: usize,
    cache: &mut FingerprintCache,
) -> CompactionVerdict {
    check_rewrite(old, new, keep_last_units, cache)
}

/// 压缩器端口：把一段历史压缩成更短的历史
pub trait Compressor: Send + Sync {
    fn compress(&self, msgs: &Messages) -> Messages;
}
