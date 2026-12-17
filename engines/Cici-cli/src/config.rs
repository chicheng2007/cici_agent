//! 配置层：配置文件读写 + `config` 子命令。
//! 不碰业务，只负责“key/base_url/model 存在哪里、怎么取”。

use std::io::Write as IoWrite;
use std::path::{Path, PathBuf};

use serde_json::{json, Value};

use crate::cli::{Args, Mode};

pub fn load(path: &Path) -> Value {
    match std::fs::read_to_string(path) {
        Ok(s) => serde_json::from_str(&s).unwrap_or_else(|e| {
            eprintln!("配置文件解析失败 {}: {e}", path.display());
            Value::Null
        }),
        Err(_) => Value::Null,
    }
}

pub fn read_path(explicit: &Option<PathBuf>) -> PathBuf {
    if let Some(p) = explicit {
        return p.clone();
    }
    let local = PathBuf::from(".cici/config.json");
    if local.exists() {
        return local;
    }
    // 发布形态：exe 同级的 .cici/config.json（整个目录可搬迁）
    if let Some(dir) = crate::bridge::exe_dir() {
        let p = dir.join(".cici/config.json");
        if p.exists() {
            return p;
        }
    }
    if let Ok(home) = std::env::var("HOME").or_else(|_| std::env::var("USERPROFILE")) {
        let p = PathBuf::from(home).join(".cici/config.json");
        if p.exists() {
            return p;
        }
    }
    local
}

fn write_path(explicit: &Option<PathBuf>) -> PathBuf {
    if let Some(p) = explicit {
        return p.clone();
    }
    let local = PathBuf::from(".cici/config.json");
    if local.exists() {
        return local;
    }
    // 发布形态：exe 同级的 .cici/config.json（整个目录可搬迁）
    if let Some(dir) = crate::bridge::exe_dir() {
        let p = dir.join(".cici/config.json");
        if p.exists() {
            return p;
        }
    }
    if let Ok(home) = std::env::var("HOME").or_else(|_| std::env::var("USERPROFILE")) {
        let p = PathBuf::from(home).join(".cici/config.json");
        if p.exists() {
            return p;
        }
    }
    local
}

fn save(path: &Path, cfg: &Value) -> std::io::Result<()> {
    if let Some(parent) = path.parent() {
        if !parent.as_os_str().is_empty() {
            std::fs::create_dir_all(parent)?;
        }
    }
    std::fs::write(path, serde_json::to_string_pretty(cfg).unwrap_or_else(|_| "{}".into()))
}

pub fn mask_key(k: &str) -> String {
    let n = k.chars().count();
    if n == 0 {
        "(未设置)".to_string()
    } else if n <= 8 {
        format!("{}****", k.chars().take(2).collect::<String>())
    } else {
        let head: String = k.chars().take(6).collect();
        let tail: String = k.chars().skip(n - 4).collect();
        format!("{head}****{tail}")
    }
}

fn prompt(label: &str, default: &str) -> String {
    if default.is_empty() {
        print!("{label}: ");
    } else {
        print!("{label} [{default}]: ");
    }
    let _ = std::io::stdout().flush();
    let mut line = String::new();
    if std::io::stdin().read_line(&mut line).unwrap_or(0) == 0 {
        return default.to_string();
    }
    let t = line.trim();
    if t.is_empty() {
        default.to_string()
    } else {
        t.to_string()
    }
}

fn cur(cfg: &Value, key: &str, env: &str, default: &str) -> String {
    cfg.get(key)
        .and_then(|v| v.as_str())
        .map(|s| s.to_string())
        .or_else(|| std::env::var(env).ok())
        .unwrap_or_else(|| default.to_string())
}

/// 执行 `cici-cli config ...`，返回退出码。
pub fn run(a: &Args) -> i32 {
    let words: Vec<&str> = a.instruction.split_whitespace().collect();
    let read = read_path(&a.config_path);
    let write = write_path(&a.config_path);
    let mut cfg = load(&read);
    if !cfg.is_object() {
        cfg = json!({});
    }

    match words.first().copied().unwrap_or("") {
        "" => {
            println!("交互式配置（回车保留默认值，写入 {}）", write.display());
            let base = prompt("base_url", &cur(&cfg, "base_url", "CICI_BASE_URL", "https://api.deepseek.com"));
            let model = prompt("model", &cur(&cfg, "model", "CICI_MODEL", "deepseek-chat"));
            let key = prompt("api_key（明文保存在配置文件）", "");
            let steps = prompt("steps", &cur(&cfg, "steps", "CICI_STEPS", "24"));
            cfg["base_url"] = json!(base);
            cfg["model"] = json!(model);
            if !key.trim().is_empty() {
                cfg["api_key"] = json!(key.trim());
            }
            if let Ok(n) = steps.trim().parse::<u64>() {
                cfg["steps"] = json!(n);
            }
            match save(&write, &cfg) {
                Ok(()) => {
                    println!("已写入 {}", write.display());
                    0
                }
                Err(e) => {
                    eprintln!("写入失败: {e}");
                    2
                }
            }
        }
        "path" => {
            println!("{}", write.display());
            0
        }
        "show" => {
            let s = |k: &str| cfg.get(k).and_then(|v| v.as_str()).unwrap_or("").to_string();
            let key = std::env::var("CICI_API_KEY")
                .ok()
                .filter(|v| !v.is_empty())
                .unwrap_or_else(|| s("api_key"));
            println!("配置文件 : {} ({})", read.display(), if read.exists() { "存在" } else { "不存在" });
            println!("base_url : {}", s("base_url"));
            println!("model    : {}", s("model"));
            println!("api_key  : {}", mask_key(&key));
            println!("steps    : {}", cfg.get("steps").map(|v| v.to_string()).unwrap_or_default());
            println!("out      : {}", s("out"));
            println!("read_only: {}", cfg.get("read_only").map(|v| v.to_string()).unwrap_or_default());
            0
        }
        "set" => {
            let key = words.get(1).copied().unwrap_or("");
            let val = words.get(2).copied().unwrap_or("");
            if key.is_empty() || val.is_empty() {
                eprintln!("用法: cici-cli config set <base_url|model|api_key|steps|out|yes|read_only> <值>");
                return 2;
            }
            let field = match key {
                "key" | "apikey" | "api-key" => "api_key",
                other => other,
            };
            let v = match field {
                "steps" | "exec_timeout" | "keep_units" | "max_tokens" => match val.parse::<i64>() {
                    Ok(n) => json!(n),
                    Err(_) => {
                        eprintln!("{field} 需要数字");
                        return 2;
                    }
                },
                "yes" | "read_only" => json!(matches!(val, "1" | "true" | "yes" | "on")),
                "price_in" | "price_out" => match val.parse::<f64>() {
                    Ok(n) => json!(n),
                    Err(_) => {
                        eprintln!("{field} 需要小数");
                        return 2;
                    }
                },
                _ => json!(val),
            };
            cfg[field] = v;
            match save(&write, &cfg) {
                Ok(()) => {
                    println!("已设置 {field} → {}", write.display());
                    0
                }
                Err(e) => {
                    eprintln!("写入失败: {e}");
                    2
                }
            }
        }
        "unset" => {
            let key = words.get(1).copied().unwrap_or("");
            let field = match key {
                "key" | "apikey" | "api-key" => "api_key",
                other => other,
            };
            if let Some(o) = cfg.as_object_mut() {
                o.remove(field);
            }
            match save(&write, &cfg) {
                Ok(()) => {
                    println!("已移除 {field}");
                    0
                }
                Err(e) => {
                    eprintln!("写入失败: {e}");
                    2
                }
            }
        }
        other => {
            eprintln!("未知 config 子命令: {other}（可用：show / path / set / unset / 无参数交互式）");
            2
        }
    }
}

/// 给 `--session` 用：记录文件路径
pub fn record_path(out: &Path, session: Option<&str>) -> PathBuf {
    match session {
        Some(name) => out.join(format!("{name}.jsonl")),
        None => out.join(format!("run-{}.jsonl", crate::session::now_secs())),
    }
}

/// `--resume last` 用：out 目录里最新的 jsonl
pub fn latest_record(dir: &Path) -> Option<PathBuf> {
    let mut best: Option<(u64, PathBuf)> = None;
    for e in std::fs::read_dir(dir).ok()?.filter_map(|e| e.ok()) {
        let p = e.path();
        if p.extension().and_then(|s| s.to_str()) != Some("jsonl") {
            continue;
        }
        let t = e
            .metadata()
            .ok()
            .and_then(|m| m.modified().ok())
            .and_then(|m| m.duration_since(std::time::UNIX_EPOCH).ok())
            .map(|d| d.as_secs())
            .unwrap_or(0);
        if best.as_ref().map_or(true, |(bt, _)| t > *bt) {
            best = Some((t, p));
        }
    }
    best.map(|(_, p)| p)
}

pub fn mode_name(m: Mode) -> &'static str {
    match m {
        Mode::Run => "run",
        Mode::Chat => "chat",
        Mode::Config => "config",
        Mode::Bridge => "bridge",
    }
}
