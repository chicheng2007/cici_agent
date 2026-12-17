//! 桌面桥：与 Front-end/src-tauri/src/session.rs 对齐的 JSONL 协议。
//!
//! 启动：`cici-engine bridge --workdir DIR --model M --tag T --task ""`
//!   - cwd / `CICI_ROOT` = 引擎根；runs 写 `<root>/runs/<tag>/`
//!   - `CICI_API_KEY` 由宿主通过环境变量传入
//!
//! stdin：`{"type":"user","text":"..."}`、`{"type":"exit"}`
//! stdout：每行 `{"kind":"...","step":N,"data":{...}}`
//!   事件：user_input / step_start / assistant / tool_start / tool_end /
//!         awaiting_input / done / fatal
//!
//! 落盘：
//!   runs/<tag>/transcript.jsonl  `{seq,kind,step,data}`（前端只读 kind/step/data）
//!   runs/<tag>/summary.json      RunSummary 字段（snake_case，见 engines.rs）

use std::io::{BufRead, Write};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Instant;

use cici_rust::engine::models::{Budget, Messages, Usage};
use cici_rust::engine::parsing::tool_calls_of;
use cici_rust::engine::ports::Dispatch;
use cici_rust::providers::llm::AsyncLlm;
use cici_rust::storage::record::Recorder;
use cici_rust::tools::output::truncate;
use serde_json::{json, Value};

use crate::cli::Args;
use crate::compact;
use crate::provider::OpenAi;
use crate::session;
use crate::tools::Ctx;

/// 可执行文件所在目录（发布形态：exe 与 runs/ workspace/ skills/ 同级）
pub fn exe_dir() -> Option<PathBuf> {
    let exe = std::env::current_exe().ok()?;
    exe.parent().map(Path::to_path_buf)
}

/// 一行事件写到 stdout（宿主逐行读）。
fn emit(kind: &str, step: usize, data: Value) {
    let line = json!({"kind": kind, "step": step, "data": data});
    let mut out = std::io::stdout().lock();
    let _ = writeln!(out, "{line}");
    let _ = out.flush();
}

/// 去掉 Windows canonicalize 的  前缀（写进 summary 的展示路径不能带它）
fn clean_path(p: &Path) -> String {
    let s = p.to_string_lossy().to_string();
    match s.strip_prefix(r"\\?\") {
        Some(rest) => rest.to_string(),
        None => s,
    }
}

fn truncate_chars(text: &str, n: usize) -> String {
    if text.chars().count() <= n {
        return text.to_string();
    }
    text.chars().take(n).collect::<String>() + "…"
}

struct Bridge {
    llm: Box<dyn AsyncLlm>,
    ctx: Ctx,
    rec: Arc<Mutex<Option<Recorder>>>,
    history: Messages,
    task: String,
    model: String,
    system: String,
    workdir: String,
    summary_path: PathBuf,
    steps_limit: usize,
    price_in: f64,
    price_out: f64,
    started: Instant,
    steps_total: usize,
    usage: Usage,
    cost: f64,
}

impl Bridge {
    fn record(&self, kind: &str, step: usize, data: &Value) {
        session::append(&self.rec, kind, step, data);
    }

    fn record_msg(&self, step: usize, msg: Value) {
        self.record("message", step, &msg);
    }

    fn write_summary(&self, reason: &str, answer: Option<String>, error: Option<String>) {
        let ok = reason == "answer" || reason == "success";
        let hit = self.usage.cache_hit_tokens as f64;
        let miss = (self.usage.cache_miss_tokens + self.usage.prompt_tokens) as f64;
        let rate = if hit + miss > 0.0 { hit / (hit + miss) } else { 0.0 };
        let v = json!({
            "task": truncate_chars(&self.task, 200),
            "model": self.model,
            "ok": ok,
            "reason": reason,
            "steps": self.steps_total,
            "elapsed_s": self.started.elapsed().as_secs_f64(),
            "cost": self.cost,
            "cache_hit_rate": rate,
            "usage": self.usage.to_value(),
            "answer": answer,
            "error": error,
            "workdir": self.workdir,
            "engine": "rust",
        });
        if let Err(e) = std::fs::write(&self.summary_path, serde_json::to_string_pretty(&v).unwrap_or_default()) {
            eprintln!("[bridge] 写 summary 失败: {e}");
        }
    }

    async fn turn(&mut self, text: &str) {
        if self.task.trim().is_empty() {
            self.task = text.to_string();
        }
        emit("user_input", 0, json!({"text": text}));
        self.record_msg(0, json!({"role": "user", "content": text}));
        self.history.push(json!({"role": "user", "content": text}));

        // 历史压缩（与 CLI 同一套：过内核 check_rewrite）
        let mut mark = None;
        if compact::approx_tokens(&self.history) > 24_000 {
            self.history = compact::compact(&self.history, 8, &mut mark);
            self.record("compaction", 0, &json!({"result": mark}));
        }

        let budget = Budget {
            steps: self.steps_limit,
            price_in: self.price_in,
            price_out: self.price_out,
            ..Budget::default()
        };

        for step in 1..=self.steps_limit {
            emit("step_start", step, json!({}));

            let mut msgs: Messages = Vec::with_capacity(self.history.len() + 1);
            msgs.push(json!({"role": "system", "content": self.system}));
            msgs.extend(self.history.iter().cloned());

            let msg = match self.llm.chat(&msgs, &[]).await {
                Ok(m) => m,
                Err(e) => {
                    emit("fatal", step, json!({"error": e}));
                    self.record("fatal", step, &json!({"error": e}));
                    self.write_summary("fatal", None, Some(e));
                    return;
                }
            };

            let raw = msg.get("_usage").cloned().unwrap_or_else(|| json!({}));
            let u = Usage::from_value(&raw);
            self.usage.add(&u);
            self.cost += budget.charge(&u);
            self.steps_total += 1;

            let calls = tool_calls_of(&msg, None);
            if calls.is_empty() {
                let content = msg.get("content").and_then(|v| v.as_str()).unwrap_or("").to_string();
                emit("assistant", step, json!({"content": content}));
                self.record_msg(step, json!({"role": "assistant", "content": content}));
                self.history.push(json!({"role": "assistant", "content": content}));
                emit("done", step, json!({"reason": "answer"}));
                self.record("done", step, &json!({"reason": "answer"}));
                self.write_summary("answer", Some(content), None);
                return;
            }

            // assistant + tool_calls 落历史
            let call_arr: Vec<Value> = calls
                .iter()
                .map(|c| json!({
                    "id": c.id, "type": "function",
                    "function": {"name": c.name, "arguments": c.arguments.to_string()}
                }))
                .collect();
            let assistant_msg = json!({
                "role": "assistant",
                "content": msg.get("content").cloned().unwrap_or(Value::Null),
                "tool_calls": call_arr,
            });
            emit("assistant", step, json!({"content": Value::Null, "tool_calls": call_arr}));
            self.record_msg(step, assistant_msg.clone());
            self.history.push(assistant_msg);

            for c in &calls {
                emit("tool_start", step, json!({"name": c.name, "args": c.arguments}));
                let out = self.ctx.dispatch(&c.name, &c.arguments);
                emit("tool_end", step, json!({"name": c.name, "result": truncate(&out, 600)}));
                let tool_msg = json!({
                    "role": "tool", "tool_call_id": c.id, "name": c.name, "content": out,
                });
                self.record_msg(step, tool_msg.clone());
                self.history.push(tool_msg);
            }
        }

        // 步数耗尽
        emit("done", self.steps_limit, json!({"reason": "steps"}));
        self.record("done", self.steps_limit, &json!({"reason": "steps"}));
        self.write_summary("steps", None, None);
    }
}

fn read_line() -> Option<String> {
    let mut line = String::new();
    match std::io::stdin().lock().read_line(&mut line) {
        Ok(0) => None,
        Ok(_) => Some(line),
        Err(_) => None,
    }
}

pub async fn run(a: &Args) -> i32 {
    // runs 根：--root > $CICI_ROOT > 当前目录
    let root = a
        .root
        .clone()
        .or_else(|| std::env::var("CICI_ROOT").ok().map(PathBuf::from))
        .unwrap_or_else(|| std::env::current_dir().unwrap_or_else(|_| PathBuf::from(".")));

    let workdir = match std::fs::canonicalize(&a.workdir) {
        Ok(p) => p,
        Err(e) => {
            emit("fatal", 0, json!({"error": format!("工作区不可用 {}: {e}", a.workdir.display())}));
            return 2;
        }
    };

    let tag = a
        .tag
        .clone()
        .filter(|t| !t.trim().is_empty())
        .unwrap_or_else(|| format!("desktop-{}", session::now_secs()));
    let run_dir = root.join("runs").join(&tag);
    if let Err(e) = std::fs::create_dir_all(&run_dir) {
        emit("fatal", 0, json!({"error": format!("建不了 run 目录 {}: {e}", run_dir.display())}));
        return 2;
    }

    let _ = std::fs::create_dir_all(root.join("workspace"));

    // 技能：与桌面端同一约定（skills/*.md），已拼进 a.system，这里只记一笔方便排查
    let skill_names: Vec<String> = crate::skills::load(&root).into_iter().map(|s| s.name).collect();
    let rec = Arc::new(Mutex::new(Recorder::open(run_dir.join("transcript.jsonl")).ok()));

    if !skill_names.is_empty() {
        session::append(&rec, "skills", 0, &json!({
            "count": skill_names.len(),
            "names": skill_names,
            "system_chars": a.system.chars().count(),
            "injected": a.system.contains("# 技能库"),
        }));
    }

    let ctx = Ctx::new(
        workdir.clone(),
        a.read_only,
        false, // 桥没有审批 UI：危险命令按「非交互」处理 → 默认拒绝
        true,  // quiet：stdout 是协议通道，不能打印工具日志
        a.exec_timeout,
        rec.clone(),
    );

    // 工具 schema 要随请求发给模型（Kernel 传空 tools 时 provider 用自己这份兜底）
    let tools_json: Vec<Value> = crate::tools::specs()
        .iter()
        .map(|s| s.to_openai())
        .collect();
    let llm: Box<dyn AsyncLlm> = if a.mock {
        Box::new(cici_rust::MockLLM::new(vec![]))
    } else {
        Box::new(OpenAi::new(&a.base_url, &a.api_key, &a.model, tools_json))
    };

    let mut b = Bridge {
        llm,
        ctx,
        rec: rec.clone(),
        history: Vec::new(),
        task: String::new(),
        model: a.model.clone(),
        system: a.system.clone(),
        workdir: clean_path(&workdir),
        summary_path: run_dir.join("summary.json"),
        steps_limit: a.steps,
        price_in: a.price_in,
        price_out: a.price_out,
        started: Instant::now(),
        steps_total: 0,
        usage: Usage::zero(),
        cost: 0.0,
    };

    // 开场白（session.rs 传空串时等下一条 stdin）
    if let Some(t) = a.task.clone().filter(|t| !t.trim().is_empty()) {
        b.task = t.clone();
        b.turn(&t).await;
    }

    emit("awaiting_input", 0, json!({}));

    loop {
        let raw = match read_line() {
            Some(l) => l,
            None => break,
        };
        let raw = raw.trim();
        if raw.is_empty() {
            continue;
        }
        let v: Value = match serde_json::from_str(raw) {
            Ok(v) => v,
            Err(_) => continue,
        };
        match v.get("type").and_then(|t| t.as_str()).unwrap_or("") {
            "user" => {
                let text = v.get("text").and_then(|t| t.as_str()).unwrap_or("").to_string();
                if text.trim().is_empty() {
                    continue;
                }
                b.turn(&text).await;
                emit("awaiting_input", 0, json!({}));
            }
            "exit" => break,
            other => {
                emit("stderr", 0, json!({"error": format!("未知消息类型: {other}")}));
            }
        }
    }

    let _ = Path::new(&b.summary_path);
    0
}
