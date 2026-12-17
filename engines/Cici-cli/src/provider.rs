//! Provider 层：实现内核的 `AsyncLlm`，接 OpenAI 兼容 /chat/completions。

use std::time::Duration;

use async_trait::async_trait;
use cici_rust::engine::models::{Message, Messages};
use cici_rust::providers::llm::AsyncLlm;
use cici_rust::tools::output::truncate;
use serde_json::{json, Value};

pub struct OpenAi {
    client: reqwest::Client,
    base: String,
    key: String,
    model: String,
    tools: Vec<Value>,
}

impl OpenAi {
    pub fn new(base: &str, key: &str, model: &str, tools: Vec<Value>) -> Self {
        OpenAi {
            client: reqwest::Client::builder()
                .timeout(Duration::from_secs(180))
                .build()
                .unwrap_or_default(),
            base: base.trim_end_matches('/').to_string(),
            key: key.to_string(),
            model: model.to_string(),
            tools,
        }
    }
}

#[async_trait]
impl AsyncLlm for OpenAi {
    async fn chat(&self, messages: &Messages, tools: &[Value]) -> std::result::Result<Message, String> {
        let mut body = json!({
            "model": self.model,
            "messages": messages,
            "temperature": 0.3,
        });
        let tool_list: &[Value] = if tools.is_empty() { &self.tools } else { tools };
        if !tool_list.is_empty() {
            body["tools"] = json!(tool_list);
            body["tool_choice"] = json!("auto");
        }
        let url = format!("{}/chat/completions", self.base);
        let mut req = self.client.post(&url).json(&body);
        if !self.key.is_empty() {
            req = req.bearer_auth(&self.key);
        }
        let resp = req.send().await.map_err(|e| format!("请求失败 {url}: {e}"))?;
        let status = resp.status();
        let text = resp.text().await.map_err(|e| e.to_string())?;
        if !status.is_success() {
            return Err(format!("HTTP {status}: {}", truncate(&text, 600)));
        }
        let v: Value = serde_json::from_str(&text)
            .map_err(|e| format!("响应不是 JSON: {e}: {}", truncate(&text, 300)))?;
        let mut msg = v["choices"][0]["message"].clone();
        if msg.is_null() {
            return Err(format!("响应缺少 choices[0].message: {}", truncate(&text, 400)));
        }
        if let Some(u) = v.get("usage") {
            msg["_usage"] = u.clone();
        }
        Ok(msg)
    }

    fn model(&self) -> &str {
        &self.model
    }
}
