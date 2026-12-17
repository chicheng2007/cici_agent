//! 工具分发解析（对应 Python engine/dispatch.py）：从 LLM 消息提取并执行工具调用。

use crate::engine::models::{Message, ToolCall};
use crate::engine::parsing::tool_calls_of;
use crate::engine::ports::Dispatch;
use ahash::AHashSet;
use serde_json::Value;

/// 一次分发的执行结果：assistant 消息 + 每条 tool 结果消息
pub struct DispatchOutcome {
    pub assistant: Message,
    pub tool_results: Vec<Message>,
    pub calls: Vec<ToolCall>,
}

/// 解析消息里的工具调用并执行（内核主循环复用的统一出口）
pub fn dispatch_message(
    msg: &Message,
    valid_names: Option<&AHashSet<String>>,
    dispatcher: &dyn Dispatch,
) -> Option<DispatchOutcome> {
    let calls = tool_calls_of(msg, valid_names);
    if calls.is_empty() { return None; }

    let arr: Vec<Value> = calls.iter().map(|c| serde_json::json!({
        "id": c.id, "type": "function",
        "function": { "name": c.name, "arguments": c.arguments.to_string() }
    })).collect();

    let assistant = serde_json::json!({ "role": "assistant", "content": Value::Null, "tool_calls": arr });
    let tool_results = calls.iter().map(|c| {
        let result = dispatcher.dispatch(&c.name, &c.arguments);
        serde_json::json!({
            "role": "tool", "tool_call_id": c.id, "name": c.name, "content": result
        })
    }).collect();

    Some(DispatchOutcome { assistant, tool_results, calls })
}
