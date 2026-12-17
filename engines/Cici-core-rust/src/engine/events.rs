//! 事件结构（对应 Python engine/events.py）：内核执行过程的可观测事件。

use serde_json::{json, Value};

#[derive(Clone, Debug)]
pub struct Event {
    pub kind: String,
    pub step: usize,
    pub data: Value,
}
impl Event {
    pub fn new(kind: impl Into<String>, step: usize) -> Self {
        Event { kind: kind.into(), step, data: json!({}) }
    }
    pub fn with_data(kind: impl Into<String>, step: usize, data: Value) -> Self {
        Event { kind: kind.into(), step, data }
    }
    pub fn str(&self) -> String {
        if self.data.as_object().map_or(true, |o| o.is_empty()) {
            format!("{}@{}", self.kind, self.step)
        } else {
            format!("{}@{} {}", self.kind, self.step, self.data)
        }
    }
}

/// 事件接收器：可插拔（内核可选 emit）
pub trait EventSink: Send {
    fn emit(&mut self, ev: &Event);
}
impl<F: FnMut(&Event) + Send> EventSink for F {
    fn emit(&mut self, ev: &Event) { self(ev); }
}
