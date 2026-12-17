//! 引擎抽象：cc（Cici CTF 版）/ ncc（Normal Cici 通用版）。
//!
//! 两个引擎共用内核，所以 transcript.jsonl 格式一致；
//! 只有 summary.json 的字段与「标题」来源不同，在这里吸收。

use serde::{Deserialize, Serialize};
use serde_json::Value;

/// 引擎标识。前端传 "cc" / "ncc"。
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Engine {
    /// Cici：CTF 解题 agent
    Cc,
    /// Normal Cici：通用任务 agent
    Ncc,
}

impl Engine {
    pub fn parse(s: &str) -> Result<Self, String> {
        match s {
            "cc" => Ok(Engine::Cc),
            "ncc" => Ok(Engine::Ncc),
            other => Err(format!("未知引擎：{other}（可选 cc / ncc）")),
        }
    }

    /// 引擎默认根目录。用户可在界面上覆盖。
    pub fn default_root(self) -> &'static str {
        match self {
            Engine::Cc => "D:/piwork/agent",
            Engine::Ncc => "D:/piwork/Normal Cici",
        }
    }
}

/// 归一化后的一次运行（前端 `RunSummary` 的镜像）。
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct RunSummary {
    pub id: String,
    pub model: String,
    pub ok: bool,
    pub reason: String,
    pub steps: u32,
    pub elapsed_s: f64,
    pub cost: f64,
    pub cache_hit_rate: f64,
    pub title: String,
    pub subtitle: String,
    pub suspicious: bool,
    pub answer: Option<String>,
    pub error: Option<String>,
    /// 工作区路径：桌面端按它给会话分组；老 run 没有这个字段
    pub workdir: Option<String>,
    pub raw: Value,
}

fn s(v: &Value, key: &str) -> String {
    v.get(key).and_then(Value::as_str).unwrap_or("").to_string()
}

fn f(v: &Value, key: &str) -> f64 {
    v.get(key).and_then(Value::as_f64).unwrap_or(0.0)
}

fn u(v: &Value, key: &str) -> u32 {
    v.get(key).and_then(Value::as_u64).unwrap_or(0) as u32
}

fn b(v: &Value, key: &str) -> bool {
    v.get(key).and_then(Value::as_bool).unwrap_or(false)
}

fn opt_string(v: &Value, key: &str) -> Option<String> {
    v.get(key).and_then(Value::as_str).map(str::to_string)
}

/// 截断到 n 个字符（按 char 边界，不切坏 UTF-8）。
fn truncate_chars(text: &str, n: usize) -> String {
    if text.chars().count() <= n {
        return text.to_string();
    }
    let mut out: String = text.chars().take(n).collect();
    out.push('…');
    out
}

impl Engine {
    /// 把一条 summary.json 归一化成 RunSummary。
    pub fn normalize(self, run_id: &str, raw: Value) -> RunSummary {
        let model = s(&raw, "model");
        let reason = s(&raw, "reason");

        let (title, subtitle, suspicious, ok) = match self {
            Engine::Cc => {
                let hint = {
                    let h = s(&raw, "hint_name");
                    if h.is_empty() { s(&raw, "hint") } else { h }
                };
                (
                    {
                        let t = s(&raw, "challenge");
                        if t.is_empty() { run_id.to_string() } else { t }
                    },
                    format!("档位 {} · {}", if hint.is_empty() { "A" } else { &hint }, model),
                    b(&raw, "suspicious"),
                    b(&raw, "ok"),
                )
            }
            Engine::Ncc => {
                let task = s(&raw, "task").split_whitespace().collect::<Vec<_>>().join(" ");
                let check = s(&raw, "check_cmd");
                (
                    if task.is_empty() { run_id.to_string() } else { truncate_chars(&task, 60) },
                    if check.is_empty() {
                        model.clone()
                    } else {
                        format!("检查：{}", truncate_chars(&check, 50))
                    },
                    b(&raw, "suspicious"),
                    // 通用版可能只有 reason，没有 ok 字段
                    b(&raw, "ok") || reason == "success",
                )
            }
        };

        RunSummary {
            id: run_id.to_string(),
            model,
            ok,
            reason,
            steps: u(&raw, "steps"),
            elapsed_s: f(&raw, "elapsed_s"),
            cost: f(&raw, "cost"),
            cache_hit_rate: f(&raw, "cache_hit_rate"),
            title,
            subtitle,
            suspicious,
            answer: opt_string(&raw, "answer"),
            error: opt_string(&raw, "error"),
            workdir: opt_string(&raw, "workdir"),
            raw,
        }
    }
}
