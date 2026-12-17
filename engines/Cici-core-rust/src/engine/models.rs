//! 核心数据模型：与 Python v1.7.1 的 models.py 语义对齐。
//! 用 serde_json::Value 作为消息载体，等价 Python 的 dict。

use serde_json::{json, Value};
use std::collections::BTreeMap;

pub type Message = Value;
pub type Messages = Vec<Message>;

#[derive(Clone, Debug)]
pub struct Usage {
    pub prompt_tokens: i64,
    pub completion_tokens: i64,
    pub cache_hit_tokens: i64,
    pub cache_miss_tokens: i64,
    pub reasoning_tokens: i64,
}
impl Usage {
    pub fn zero() -> Self {
        Usage { prompt_tokens: 0, completion_tokens: 0, cache_hit_tokens: 0,
                cache_miss_tokens: 0, reasoning_tokens: 0 }
    }
    pub fn total_tokens(&self) -> i64 {
        self.prompt_tokens + self.completion_tokens + self.reasoning_tokens
    }
    pub fn add(&mut self, o: &Usage) {
        self.prompt_tokens += o.prompt_tokens;
        self.completion_tokens += o.completion_tokens;
        self.cache_hit_tokens += o.cache_hit_tokens;
        self.cache_miss_tokens += o.cache_miss_tokens;
        self.reasoning_tokens += o.reasoning_tokens;
    }
    pub fn from_value(v: &Value) -> Self {
        let g = |k: &str| -> i64 { v.get(k).and_then(|x| x.as_i64()).unwrap_or(0) };
        Usage { prompt_tokens: g("prompt_tokens"), completion_tokens: g("completion_tokens"),
                cache_hit_tokens: g("cache_hit_tokens"), cache_miss_tokens: g("cache_miss_tokens"),
                reasoning_tokens: g("reasoning_tokens") }
    }
    pub fn to_value(&self) -> Value {
        json!({
            "prompt_tokens": self.prompt_tokens, "completion_tokens": self.completion_tokens,
            "cache_hit_tokens": self.cache_hit_tokens, "cache_miss_tokens": self.cache_miss_tokens,
            "reasoning_tokens": self.reasoning_tokens, "total_tokens": self.total_tokens()
        })
    }
}

#[derive(Clone, Debug)]
pub struct Budget {
    pub steps: usize,
    pub tokens: Option<i64>,
    pub seconds: Option<f64>,
    pub cost: Option<f64>,
    pub price_in: f64,
    pub price_out: f64,
    pub meter_blind_limit: usize,
}
impl Default for Budget {
    fn default() -> Self {
        Budget { steps: 40, tokens: None, seconds: None, cost: None, price_in: 0.0,
                 price_out: 0.0, meter_blind_limit: 3 }
    }
}
impl Budget {
    pub fn charge(&self, u: &Usage) -> f64 {
        let cached_cost = u.cache_hit_tokens as f64 * self.price_in * 0.1;
        let miss_cost = (u.prompt_tokens + u.cache_miss_tokens) as f64 * self.price_in / 1000.0;
        let out_cost = u.completion_tokens as f64 * self.price_out / 1000.0;
        cached_cost + miss_cost + out_cost
    }
}

/// Task：一次 one-shot 执行任务
pub struct Task {
    pub instruction: String,
    pub budget: Budget,
    pub history: Option<Messages>,
    pub system: String,
    pub judge_history: bool,
    /// 成功判据：检查 run_tail（末尾消息）。None 时靠 answer 判定。
    pub success: Option<Box<dyn Fn(&Messages) -> bool + Send + Sync>>,
}
impl Task {
    pub fn new(instruction: impl Into<String>) -> Self {
        Task { instruction: instruction.into(), budget: Budget::default(), history: None,
               system: "You are a helpful assistant.".into(), judge_history: false, success: None }
    }
    pub fn with_budget(mut self, b: Budget) -> Self { self.budget = b; self }
    pub fn with_history(mut self, h: Messages) -> Self { self.history = Some(h); self }
    pub fn with_system(mut self, s: impl Into<String>) -> Self { self.system = s.into(); self }
    pub fn succeed_when<F: Fn(&Messages) -> bool + Send + Sync + 'static>(mut self, f: F) -> Self {
        self.success = Some(Box::new(f)); self
    }
}

#[derive(Clone, Debug)]
pub struct Result {
    pub reason: String,          // answer|success|steps|budget|interrupted|fatal
    pub answer: Option<String>,
    pub steps: usize,
    pub messages: Messages,
    pub usage: Usage,
    pub cost: f64,
    pub error: Option<String>,
}
impl Result {
    pub fn ok(&self) -> bool { self.reason == "answer" || self.reason == "success" }
    pub fn last_text(&self) -> Option<&str> {
        for m in self.messages.iter().rev() {
            if m.get("role").and_then(|v| v.as_str()) == Some("assistant") {
                if let Some(c) = m.get("content").and_then(|v| v.as_str()) { return Some(c); }
            }
        }
        None
    }
}

/// 工具调用描述（解析 LLM 输出用）
#[derive(Clone, Debug, PartialEq)]
pub struct ToolCall {
    pub id: String,
    pub name: String,
    pub arguments: Value,
}

/// 把 Usage 表归一为带 total_tokens 的 BTreeMap（Python extract_usage 对齐）
pub fn normalize_usage(v: &Value) -> BTreeMap<String, Value> {
    let mut m = BTreeMap::new();
    if let Some(obj) = v.as_object() {
        for (k, val) in obj {
            if let Some(n) = val.as_i64() { m.insert(k.clone(), json!(n)); }
        }
    }
    m
}
