//! 可插拔端口（对应 Python engine/ports.py）：解耦内核与 I/O。
//!
//! kernel 依赖的是端口 trait 而非具体实现，方便替换 LLM、工具分发、事件接收。

use crate::engine::models::Messages;
use serde_json::Value;

/// 工具分发端口（Python: dispatch callable）
pub trait Dispatch: Send + Sync {
    fn dispatch(&self, name: &str, args: &Value) -> String;
}
impl<F: Fn(&str, &Value) -> String + Send + Sync> Dispatch for F {
    fn dispatch(&self, name: &str, args: &Value) -> String { self(name, args) }
}

/// 调用前钩子端口（Python: BeforeCallFn，用于压缩）
pub trait BeforeCall: Send + Sync {
    fn before_call(&self, msgs: &Messages, step: usize) -> Messages;
}
impl<F: Fn(&Messages, usize) -> Messages + Send + Sync> BeforeCall for F {
    fn before_call(&self, msgs: &Messages, step: usize) -> Messages { self(msgs, step) }
}
