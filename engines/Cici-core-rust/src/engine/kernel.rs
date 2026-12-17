//! Kernel：one-shot 执行主循环，与 Python v1.7.1 kernel.py 语义对齐。
//! 异步：LLM 调用 await，多个 Kernel 可并发运行（见 scheduler.rs）。

use crate::engine::dispatch::dispatch_message;
use crate::engine::fingerprint::FingerprintCache;
use crate::engine::invariants::heal_orphan_tool_calls;
use crate::engine::models::{Budget, Messages, Result, Task, Usage};
use crate::engine::ports::Dispatch;
use crate::providers::llm::AsyncLlm;
use ahash::AHashSet;
use serde_json::{json, Value};

pub struct Kernel<'a> {
    pub llm: &'a dyn AsyncLlm,
    pub dispatch: &'a dyn Dispatch,
    pub tool_names: AHashSet<String>,
    /// 每次 run 复用的指纹缓存（跨 step 命中）
    pub cache: FingerprintCache,
}

impl<'a> Kernel<'a> {
    pub fn new(llm: &'a dyn AsyncLlm, dispatch: &'a dyn Dispatch, tools: &[Value]) -> Self {
        let mut names = AHashSet::new();
        for t in tools {
            if let Some(n) = t.get("function").and_then(|f| f.get("name")).and_then(|v| v.as_str()) {
                names.insert(n.to_string());
            } else if let Some(n) = t.get("name").and_then(|v| v.as_str()) {
                names.insert(n.to_string());
            }
        }
        Kernel { llm, dispatch, tool_names: names, cache: FingerprintCache::new() }
    }

    fn initial_messages(&self, task: &Task) -> Messages {
        let mut msgs = vec![json!({"role":"system","content":task.system})];
        if let Some(h) = &task.history {
            msgs.extend(h.clone());
        } else {
            msgs.push(json!({"role":"user","content":task.instruction}));
        }
        msgs
    }

    /// 单次 one-shot 执行
    pub async fn run(&mut self, task: &Task) -> Result {
        let budget: &Budget = &task.budget;
        let mut msgs = self.initial_messages(task);

        // 孤儿自愈（step 0）
        let healed = heal_orphan_tool_calls(&msgs);
        for h in healed { msgs.push(h); }

        let mut usage_total = Usage::zero();
        let mut cost = 0.0;
        let mut step = 0usize;
        let total = budget.steps;
        let mut run_tail: Messages; // 成功判据视图，进入循环后按分支赋值

        while step < total {
            step += 1;

            // LLM 调用（await：并发时可被 tokio 调度重叠 I/O）
            let msg = match self.llm.chat(&msgs, &[]).await {
                Ok(m) => m,
                Err(e) => return Result {
                    reason: "fatal".into(), answer: None, steps: step - 1,
                    messages: msgs, usage: usage_total, cost, error: Some(e),
                },
            };

            // usage 累计
            let raw_usage = msg.get("_usage").cloned().unwrap_or_else(|| json!({}));
            let u = Usage::from_value(&raw_usage);
            usage_total.add(&u);
            cost += budget.charge(&u);

            // 成本/步数预算
            if let Some(limit) = budget.cost { if cost > limit {
                return Result { reason: "budget".into(), answer: None, steps: step - 1,
                    messages: msgs, usage: usage_total, cost,
                    error: Some("cost exceeded".into()) };
            }}

            // 提取并执行工具调用（经 dispatch 层统一出口；tool_names 空时不过滤）
            let name_filter = if self.tool_names.is_empty() { None } else { Some(&self.tool_names) };
            if let Some(outcome) = dispatch_message(&msg, name_filter, self.dispatch) {
                msgs.push(outcome.assistant);
                for r in outcome.tool_results { msgs.push(r); }
                // 成功判据：检查 run_tail
                run_tail = msgs.clone();
                if let Some(f) = &task.success {
                    if f(&run_tail) {
                        return Result { reason: "success".into(), answer: None, steps: step,
                            messages: msgs, usage: usage_total, cost, error: None };
                    }
                }
            } else {
                // 无工具调用：文本即答案
                let content = msg.get("content").and_then(|v| v.as_str()).unwrap_or("").to_string();
                msgs.push(json!({"role":"assistant","content":content}));
                run_tail = msgs.clone();
                let success = task.success.as_ref().map_or(false, |f| f(&run_tail));
                let reason = if success { "success" } else { "answer" };
                return Result { reason: reason.into(), answer: Some(content), steps: step,
                    messages: msgs, usage: usage_total, cost, error: None };
            }
        }

        // 步数耗尽：孤儿自愈后收尾
        let added = heal_orphan_tool_calls(&msgs);
        for h in added { msgs.push(h); }
        Result { reason: "steps".into(), answer: None, steps: step, messages: msgs,
                 usage: usage_total, cost, error: None }
    }
}
