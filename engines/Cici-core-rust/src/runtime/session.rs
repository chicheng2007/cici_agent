//! 多轮任务会话壳（对应 Python runtime/session.py）：
//! 在多次 Kernel.run 之间维护历史（session 不是对话引擎，只是多轮任务壳）。

use crate::engine::fingerprint::FingerprintCache;
use crate::engine::kernel::Kernel;
use crate::engine::models::{Budget, Message, Result, Task};
use crate::engine::ports::Dispatch;
use crate::providers::llm::AsyncLlm;

pub struct Session<'a> {
    pub llm: &'a dyn AsyncLlm,
    pub dispatch: &'a dyn Dispatch,
    pub tools: Vec<serde_json::Value>,
    pub history: Vec<Message>,
    pub cache: FingerprintCache,
}
impl<'a> Session<'a> {
    pub fn new(llm: &'a dyn AsyncLlm, dispatch: &'a dyn Dispatch, tools: Vec<serde_json::Value>) -> Self {
        Session { llm, dispatch, tools, history: Vec::new(), cache: FingerprintCache::new() }
    }

    /// 执行一轮任务：把当前历史作为上下文，跑完把新消息并入历史
    pub async fn run(&mut self, instruction: impl Into<String>, budget: Budget) -> Result {
        let mut task = Task::new(instruction).with_budget(budget);
        if !self.history.is_empty() { task = task.with_history(self.history.clone()); }
        let mut k = Kernel::new(self.llm, self.dispatch, &self.tools);
        let result = k.run(&task).await;
        // 累积历史（保留 system + user + 全部后续）
        self.history = result.messages.clone();
        result
    }

    pub fn turns(&self) -> usize { self.history.len() }
}
