//! cici-cli —— Cici-core Rust 内核的完整上层入口。
//!
//! 分层（与内核 engine/providers/storage/tools/runtime 对齐）：
//!   cli       参数与帮助
//!   config    配置文件 / .env / config 子命令
//!   provider  真实 LLM（实现 AsyncLlm）
//!   tools     工作区工具 + 审批（实现 Dispatch）
//!   compact   历史压缩（走内核 check_rewrite）
//!   session   JSONL 记录与历史恢复
//!   runner    run / chat 编排

mod bridge;
mod cli;
mod compact;
mod config;
mod provider;
mod runner;
mod session;
mod skills;
mod tools;

use std::sync::{Arc, Mutex};

use cici_rust::storage::record::Recorder;
use serde_json::json;

use cli::Mode;
use tools::Ctx;

#[tokio::main]
async fn main() {
    let mut a = cli::parse_args();

    if a.mode == Mode::Config {
        std::process::exit(config::run(&a));
    }
    // 技能注入 system prompt（引擎根下的 skills/*.md）——bridge 也要带上
    let engine_root = skills::engine_root(&a);
    a.system = skills::augment(&a.system, &engine_root);

    if a.mode == Mode::Bridge {
        std::process::exit(bridge::run(&a).await);
    }

    // 工作区
    let root = match std::fs::canonicalize(&a.workdir) {
        Ok(p) => p,
        Err(e) => {
            eprintln!("工作区不可用 {}: {e}", a.workdir.display());
            std::process::exit(2);
        }
    };
    if std::fs::create_dir_all(&a.out).is_err() {
        eprintln!("记录目录不可写: {}", a.out.display());
        std::process::exit(2);
    }

    // 记录文件：--session 固定名（自动续 seq），否则按时间戳
    let rec_path = config::record_path(&a.out, a.session.as_deref());
    let rec = Arc::new(Mutex::new(Recorder::open(&rec_path).ok()));

    // 历史：--resume > --session 已有记录
    let (history, history_src) =
        session::initial_history(&a.resume, &a.out, a.session.as_deref(), &rec_path);

    // 工具注册表
    let specs = tools::specs();
    let tools_json: Vec<serde_json::Value> = specs.iter().map(|s| s.to_openai()).collect();
    let ctx = Ctx::new(
        root.clone(),
        a.read_only,
        a.yes,
        a.quiet,
        a.exec_timeout,
        rec.clone(),
    );

    // 启动记录
    session::append(&rec, "run_start", 0, &json!({
        "instruction": a.instruction,
        "workdir": root.display().to_string(),
        "model": if a.mock { "mock" } else { &a.model },
        "mode": config::mode_name(a.mode),
        "read_only": a.read_only,
        "resume": history_src.as_ref().map(|p| p.display().to_string()),
        "history_msgs": history.len(),
        "tools": specs.iter().map(|s| s.name.clone()).collect::<Vec<_>>(),
    }));

    let need_key = !a.mock
        && a.api_key.is_empty()
        && !a.base_url.contains("localhost")
        && !a.base_url.contains("127.0.0.1");
    if need_key {
        eprintln!(
            "未设置 API Key。三种入口任选：\n\
             1) cici-cli config            （交互式写入 .cici/config.json）\n\
             2) cici-cli config set api_key sk-xxx\n\
             3) 环境变量 CICI_API_KEY / 当前目录 .env，或 --api-key\n\
             离线试跑：cici-cli --mock \"...\""
        );
        std::process::exit(2);
    }

    match a.mode {
        Mode::Run => {
            runner::run(&a, &ctx, &tools_json, history, &rec, &rec_path).await;
        }
        Mode::Chat => {
            runner::chat(&a, &ctx, &tools_json, history, &rec, &rec_path, &root).await;
        }
        Mode::Config | Mode::Bridge => unreachable!(),
    }
}
