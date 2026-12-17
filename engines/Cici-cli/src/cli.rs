//! CLI 层：参数解析、默认值、帮助文本。
//! 只负责“把命令行变成 Args”，不做任何业务。

use std::path::{Path, PathBuf};

use serde_json::Value;

pub const DEFAULT_SYSTEM: &str = "\
你是 Cici，一个在本地工作区里干活的 agent。一次只做一件事：先看清楚，再动手。
可用工具：list_dir / read_file / write_file / search / exec，路径一律相对工作区根目录。
规则：
1. 需要看文件或跑命令时，直接发工具调用，不要只描述；
2. 每次只调用一个工具，拿到结果再决定下一步；
3. 任务完成后直接输出最终答案文本，不要再调用工具；
4. 不要执行破坏性命令（删除、格式化、改系统配置）；写文件前先读一遍。
5. 历史里出现 [历史压缩] 的 system 消息是中间过程被折叠，不要因此重复之前的动作。";

#[derive(PartialEq, Clone, Copy, Debug)]
pub enum Mode {
    Run,
    Chat,
    Config,
    /// 桌面端桥：stdin/stdout 每行一个 JSON（与 Front-end/src-tauri/src/session.rs 对齐）
    Bridge,
}

#[derive(Clone)]
pub struct Args {
    pub mode: Mode,
    pub instruction: String,
    pub workdir: PathBuf,
    pub steps: usize,
    pub system: String,
    pub model: String,
    pub base_url: String,
    pub api_key: String,
    pub out: PathBuf,
    pub json: bool,
    pub mock: bool,
    pub yes: bool,
    pub read_only: bool,
    pub quiet: bool,
    pub exec_timeout: u64,
    pub session: Option<String>,
    pub resume: Option<String>,
    pub keep_units: usize,
    pub max_tokens: i64,
    pub price_in: f64,
    pub price_out: f64,
    pub config_path: Option<PathBuf>,
    /// bridge：运行记录根（默认  或当前目录）
    pub root: Option<PathBuf>,
    /// bridge：run 目录名（默认 desktop-<时间戳>）
    pub tag: Option<String>,
    /// bridge：开场白（空则等第一条 stdin 消息）
    pub task: Option<String>,
}

fn env_or(key: &str, default: &str) -> String {
    std::env::var(key).unwrap_or_else(|_| default.to_string())
}

pub fn scan(argv: &[String], flag: &str) -> Option<String> {
    let mut i = 0;
    while i < argv.len() {
        if argv[i] == flag {
            return argv.get(i + 1).cloned();
        }
        i += 1;
    }
    None
}

/// 读取当前目录 .env（不覆盖已存在的环境变量）
pub fn load_dotenv(dir: &Path) {
    let s = match std::fs::read_to_string(dir.join(".env")) {
        Ok(s) => s,
        Err(_) => return,
    };
    for line in s.lines() {
        let line = line.trim();
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        if let Some((k, v)) = line.split_once('=') {
            let k = k.trim().trim_start_matches("export ").trim().to_string();
            let v = v.trim().trim_matches(|c| c == '\'' || c == '"').to_string();
            if !k.is_empty() && std::env::var(&k).is_err() {
                std::env::set_var(&k, v);
            }
        }
    }
}

fn cfg_get<'a>(cfg: &'a Value, key: &str) -> Option<&'a Value> {
    cfg.get(key)
}

fn cfg_str(cfg: &Value, key: &str, default: &str) -> String {
    cfg_get(cfg, key)
        .and_then(|v| v.as_str())
        .map(|s| s.to_string())
        .unwrap_or_else(|| default.to_string())
}

pub fn parse_args() -> Args {
    if let Ok(cwd) = std::env::current_dir() {
        load_dotenv(&cwd);
    }
    let argv: Vec<String> = std::env::args().skip(1).collect();

    // 配置文件：--config > ./.cici/config.json > $HOME/.cici/config.json
    let config_path = scan(&argv, "--config").map(PathBuf::from);
    let cfg_file = crate::config::read_path(&config_path);
    let cfg = if cfg_file.exists() { crate::config::load(&cfg_file) } else { Value::Null };

    let mut a = Args {
        mode: Mode::Run,
        instruction: String::new(),
        workdir: std::env::current_dir().unwrap_or_else(|_| PathBuf::from(".")),
        steps: cfg_get(&cfg, "steps").and_then(|v| v.as_u64()).unwrap_or(24) as usize,
        system: cfg_str(&cfg, "system", DEFAULT_SYSTEM),
        model: cfg_str(&cfg, "model", &env_or("CICI_MODEL", "deepseek-chat")),
        base_url: cfg_str(&cfg, "base_url", &env_or("CICI_BASE_URL", "https://api.deepseek.com")),
        api_key: cfg_str(&cfg, "api_key", &env_or("CICI_API_KEY", "")),
        out: PathBuf::from(cfg_str(&cfg, "out", "runs")),
        json: false,
        mock: false,
        yes: cfg_get(&cfg, "yes").and_then(|v| v.as_bool()).unwrap_or(false),
        read_only: cfg_get(&cfg, "read_only").and_then(|v| v.as_bool()).unwrap_or(false),
        quiet: false,
        exec_timeout: cfg_get(&cfg, "exec_timeout").and_then(|v| v.as_u64()).unwrap_or(120),
        session: None,
        resume: None,
        keep_units: cfg_get(&cfg, "keep_units").and_then(|v| v.as_u64()).unwrap_or(8) as usize,
        max_tokens: cfg_get(&cfg, "max_tokens").and_then(|v| v.as_i64()).unwrap_or(24_000),
        price_in: cfg_get(&cfg, "price_in").and_then(|v| v.as_f64())
            .or_else(|| std::env::var("CICI_PRICE_IN").ok().and_then(|s| s.parse().ok()))
            .unwrap_or(0.0),
        price_out: cfg_get(&cfg, "price_out").and_then(|v| v.as_f64())
            .or_else(|| std::env::var("CICI_PRICE_OUT").ok().and_then(|s| s.parse().ok()))
            .unwrap_or(0.0),
        config_path,
        root: None,
        tag: None,
        task: None,
    };

    let mut words: Vec<String> = Vec::new();
    let mut i = 0;
    while i < argv.len() {
        match argv[i].as_str() {
            "chat" if i == 0 => a.mode = Mode::Chat,
            "config" if i == 0 => a.mode = Mode::Config,
            "bridge" if i == 0 => a.mode = Mode::Bridge,
            "--mock" => a.mock = true,
            "--json" => a.json = true,
            "--yes" | "-y" => a.yes = true,
            "--read-only" => a.read_only = true,
            "--quiet" | "-q" => a.quiet = true,
            "-h" | "--help" => {
                print_help();
                std::process::exit(0);
            }
            "--config" => i += 1,
            "--workdir" => {
                i += 1;
                a.workdir = PathBuf::from(argv.get(i).cloned().unwrap_or_default());
            }
            "--steps" => {
                i += 1;
                a.steps = argv.get(i).and_then(|s| s.parse().ok()).unwrap_or(a.steps);
            }
            "--system" => {
                i += 1;
                a.system = argv.get(i).cloned().unwrap_or_default();
            }
            "--model" => {
                i += 1;
                a.model = argv.get(i).cloned().unwrap_or_default();
            }
            "--base-url" => {
                i += 1;
                a.base_url = argv.get(i).cloned().unwrap_or_default();
            }
            "--api-key" => {
                i += 1;
                a.api_key = argv.get(i).cloned().unwrap_or_default();
            }
            "--out" => {
                i += 1;
                a.out = PathBuf::from(argv.get(i).cloned().unwrap_or_default());
            }
            "--exec-timeout" => {
                i += 1;
                a.exec_timeout = argv.get(i).and_then(|s| s.parse().ok()).unwrap_or(a.exec_timeout);
            }
            "--keep-units" => {
                i += 1;
                a.keep_units = argv.get(i).and_then(|s| s.parse().ok()).unwrap_or(a.keep_units);
            }
            "--max-tokens" => {
                i += 1;
                a.max_tokens = argv.get(i).and_then(|s| s.parse().ok()).unwrap_or(a.max_tokens);
            }
            "--session" => {
                i += 1;
                a.session = argv.get(i).cloned();
            }
            "--resume" => {
                i += 1;
                a.resume = argv.get(i).cloned();
            }
            "--root" => {
                i += 1;
                a.root = argv.get(i).cloned().map(PathBuf::from);
            }
            "--tag" => {
                i += 1;
                a.tag = argv.get(i).cloned();
            }
            "--task" => {
                i += 1;
                a.task = argv.get(i).cloned();
            }
            other if other.starts_with('-') => {
                eprintln!("未知参数: {other}（--help 看用法）");
                std::process::exit(2);
            }
            other => words.push(other.to_string()),
        }
        i += 1;
    }
    a.instruction = words.join(" ").trim().to_string();
    if a.mode == Mode::Run && a.instruction.is_empty() && !a.mock {
        eprintln!("缺少任务指令。例：cici-cli --workdir <工作区> \"把工作区看一遍\"");
        std::process::exit(2);
    }
    a
}

pub fn print_help() {
    println!(
        "cici-cli 0.2 — Cici-core Rust 内核的完整上层 CLI\n\
         \n\
         用法:\n\
           cici-cli [选项] <任务指令...>\n\
           cici-cli chat [选项]                    多轮对话（空行退出）\n\
           cici-cli config [show|path|set|unset]   查看/写入配置（API Key 等）\n\
         \n\
         选项:\n\
           --workdir DIR       工作区根目录（默认当前目录），工具路径锁在这里\n\
           --steps N           最大步数（默认 24）\n\
           --system TEXT       覆盖 system prompt\n\
           --model NAME        模型名（默认 $CICI_MODEL 或 deepseek-chat）\n\
           --base-url URL      OpenAI 兼容接口（默认 $CICI_BASE_URL）\n\
           --api-key KEY       API Key（默认 $CICI_API_KEY / 配置文件）\n\
           --out DIR           运行记录目录（默认 runs/）\n\
           --session NAME      会话名：记录固定为 <out>/<NAME>.jsonl，自动续接历史\n\
           --resume PATH|last  从已有 JSONL 恢复历史（last = out/ 里最新的）\n\
           --yes               自动批准所有审批（危险命令不再询问）\n\
           --read-only         只读模式：只允许只读命令与读文件，禁止写/执行\n\
           --exec-timeout SEC  命令超时秒数（默认 120）\n\
           --keep-units N      压缩时保留最近 N 个单元（默认 8）\n\
           --max-tokens N      历史超过该 token 估算就压缩（默认 24000）\n\
           --quiet             不打印每步工具调用\n\
           --mock              不联网，用 MockLLM 跑内置脚本\n\
           --json              输出结构化 JSON\n\
           --config PATH       配置文件（默认 .cici/config.json）\n\
           -h, --help          帮助\n\
         \n\
         配置入口（三选一，优先级从高到低）:\n\
           1) 命令行 --api-key / --base-url / --model\n\
           2) 环境变量 CICI_API_KEY / CICI_BASE_URL / CICI_MODEL，或当前目录 .env\n\
           3) 配置文件：cici-cli config            （交互式写入）\n\
                        cici-cli config set api_key sk-xxx\n\
                        cici-cli config show\n"
    );
}
