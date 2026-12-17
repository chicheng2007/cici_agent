//! LLM Provider：MockLLM（用于验证/基准）+ trait 抽象。
//! 真实 provider 实现 AsyncLlm trait 即可接入。

use crate::engine::models::{Message, Messages};
use async_trait::async_trait;
use serde_json::{json, Value};

/// 异步 LLM 接口。&self 共享引用 → 天然可并发调用。
#[async_trait]
pub trait AsyncLlm: Send + Sync {
    async fn chat(&self, messages: &Messages, tools: &[Value]) -> Result<Message, String>;
    fn model(&self) -> &str { "mock" }
}

/// 单个脚本步骤：assistant 消息（可含 tool_calls / content）
pub type ScriptStep = Value;

/// 构造一个 assistant 文本步骤
pub fn answer(text: impl Into<String>) -> ScriptStep {
    let t: String = text.into();
    json!({"role": "assistant", "content": t})
}
/// 构造一个 tool_call 步骤
pub fn call(name: impl Into<String>, args: Value, id: impl Into<String>) -> ScriptStep {
    let n: String = name.into();
    let i: String = id.into();
    json!({
        "role": "assistant", "content": null,
        "tool_calls": [{
            "id": i, "type": "function",
            "function": {"name": n, "arguments": args.to_string()}
        }]
    })
}

/// MockLLM：按脚本顺序返回消息（线程安全，用原子计数）。
/// 每个响应带 usage，模拟真实 token 计量。
pub struct MockLLM {
    script: Vec<ScriptStep>,
    idx: std::sync::atomic::AtomicUsize,
    /// 模拟网络延迟（毫秒）。用于测 I/O 主导场景下并发调度的收益。
    pub latency_ms: u64,
    usage: Value,
}

impl MockLLM {
    pub fn new(script: Vec<ScriptStep>) -> Self {
        MockLLM {
            script, idx: std::sync::atomic::AtomicUsize::new(0), latency_ms: 0,
            usage: json!({"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20}),
        }
    }
    pub fn with_latency(mut self, ms: u64) -> Self { self.latency_ms = ms; self }
}

#[async_trait]
impl AsyncLlm for MockLLM {
    async fn chat(&self, _messages: &Messages, _tools: &[Value]) -> Result<Message, String> {
        if self.latency_ms > 0 {
            tokio::time::sleep(std::time::Duration::from_millis(self.latency_ms)).await;
        }
        let i = self.idx.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
        if i >= self.script.len() {
            // 超出脚本：返回终止 answer，让 loop 靠 answer 收尾
            return Ok(json!({"role":"assistant","content":"done","_usage":self.usage}));
        }
        let mut m = self.script[i].clone();
        if let Some(obj) = m.as_object_mut() { obj.insert("_usage".into(), self.usage.clone()); }
        Ok(m)
    }
    fn model(&self) -> &str { "mock" }
}
