//! 编排层：把 provider / tools / 压缩 / 记录 组装成 run 与 chat 两种执行流。

use std::path::Path;
use std::sync::{Arc, Mutex};

use cici_rust::engine::models::{Budget, Messages, Result as RunResult, Task};
use cici_rust::providers::llm::{answer, call, AsyncLlm, MockLLM};
use cici_rust::storage::record::Recorder;
use cici_rust::Kernel;
use serde_json::{json, Value};

use crate::cli::Args;
use crate::config;
use crate::session;
use crate::tools::Ctx;

pub fn build_task(a: &Args, instruction: &str, history: Option<Messages>) -> Task {
    let budget = Budget {
        steps: a.steps,
        price_in: a.price_in,
        price_out: a.price_out,
        ..Budget::default()
    };
    let mut t = Task::new(instruction)
        .with_budget(budget)
        .with_system(a.system.clone());
    if let Some(h) = history {
        if !h.is_empty() {
            t = t.with_history(h);
        }
    }
    t
}

pub fn print_result(r: &RunResult, json_mode: bool, rec: Option<&Path>) {
    if json_mode {
        println!(
            "{}",
            json!({
                "reason": r.reason,
                "answer": r.answer,
                "steps": r.steps,
                "usage": r.usage.to_value(),
                "cost": r.cost,
                "error": r.error,
                "run_record": rec.map(|p| p.display().to_string()),
            })
        );
        return;
    }
    println!("\n──────────");
    println!("reason : {}", r.reason);
    println!("steps  : {}", r.steps);
    if let Some(a) = &r.answer {
        println!("answer : {a}");
    }
    println!(
        "tokens : {}  (in {}, out {})",
        r.usage.total_tokens(),
        r.usage.prompt_tokens,
        r.usage.completion_tokens
    );
    if r.cost > 0.0 {
        println!("cost   : {:.6}", r.cost);
    }
    if let Some(e) = &r.error {
        println!("error  : {e}");
    }
    if let Some(p) = rec {
        println!("record : {}", p.display());
    }
}

fn mock_script() -> Vec<Value> {
    let exec_cmd = std::env::var("CICI_MOCK_EXEC").unwrap_or_else(|_| "echo probe-ok".to_string());
    vec![
        call("list_dir", json!({"path": "."}), "c1"),
        call("search", json!({"pattern": "cici"}), "c2"),
        call("write_file", json!({"path": "_mock_probe.txt", "content": "hello from cici-cli"}), "c3"),
        call("read_file", json!({"path": "_mock_probe.txt"}), "c4"),
        call("exec", json!({"command": exec_cmd}), "c5"),
        answer("演示结束：内核循环、五个工具、审批与记录都正常"),
    ]
}

fn make_llm(a: &Args, tools_json: &[Value]) -> Box<dyn AsyncLlm> {
    if a.mock {
        Box::new(MockLLM::new(mock_script()))
    } else {
        Box::new(crate::provider::OpenAi::new(
            &a.base_url,
            &a.api_key,
            &a.model,
            tools_json.to_vec(),
        ))
    }
}

fn log_run_end(
    rec: &Arc<Mutex<Option<Recorder>>>,
    r: &RunResult,
    mark: &Option<String>,
) {
    session::append(rec, "run_end", r.steps, &json!({
        "reason": r.reason, "answer": r.answer, "steps": r.steps,
        "usage": r.usage.to_value(), "cost": r.cost, "error": r.error,
        "compaction": mark,
    }));
    session::append(rec, "messages", r.steps, &json!({"messages": r.messages}));
}

pub async fn run(
    a: &Args,
    ctx: &Ctx,
    tools_json: &[Value],
    mut history: Messages,
    rec: &Arc<Mutex<Option<Recorder>>>,
    rec_path: &Path,
) {
    let mut mark = None;
    if crate::compact::approx_tokens(&history) > a.max_tokens {
        history = crate::compact::compact(&history, a.keep_units, &mut mark);
    }
    let llm = make_llm(a, tools_json);
    let mut k = Kernel::new(llm.as_ref(), ctx, tools_json);
    let r = k.run(&build_task(a, &a.instruction, Some(history))).await;
    log_run_end(rec, &r, &mark);
    print_result(&r, a.json, Some(rec_path));
}

pub async fn chat(
    a: &Args,
    ctx: &Ctx,
    tools_json: &[Value],
    mut history: Messages,
    rec: &Arc<Mutex<Option<Recorder>>>,
    rec_path: &Path,
    root: &Path,
) {
    let llm = make_llm(a, tools_json);
    let mut k = Kernel::new(llm.as_ref(), ctx, tools_json);
    println!("cici-cli chat（空行退出）。工作区：{}", root.display());
    if !history.is_empty() {
        println!("已载入历史：{} 条消息", history.len());
    }
    loop {
        print!("\n你> ");
        let _ = std::io::Write::flush(&mut std::io::stdout());
        let mut line = String::new();
        if std::io::stdin().read_line(&mut line).unwrap_or(0) == 0 {
            break;
        }
        let line = line.trim().to_string();
        if line.is_empty() {
            break;
        }

        let mut mark = None;
        if crate::compact::approx_tokens(&history) > a.max_tokens {
            history = crate::compact::compact(&history, a.keep_units, &mut mark);
        }
        session::append(
            rec,
            "turn_start",
            0,
            &json!({"instruction": line, "compaction": mark}),
        );

        let r = k.run(&build_task(a, &line, Some(history.clone()))).await;
        if let Some(err) = &r.error {
            eprintln!("错误: {err}");
        }
        match &r.answer {
            Some(ans) => println!("cici> {ans}"),
            None => println!("cici> ({} 步后结束，无文本答案)", r.steps),
        }
        history = session::strip_system(&r.messages);
        session::append(rec, "turn", r.steps, &json!({
            "instruction": line, "reason": r.reason, "answer": r.answer,
            "steps": r.steps, "usage": r.usage.to_value(),
        }));
        session::append(rec, "messages", r.steps, &json!({"messages": r.messages}));
    }
    session::append(rec, "run_end", 0, &json!({"reason": "chat_closed"}));
    println!("\nrecord : {}", rec_path.display());
    let _ = config::mode_name(a.mode);
}
