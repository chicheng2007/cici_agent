//! 工具层：Ctx（工作区 + 审批 + 记录）、工具注册表、Dispatch 实现。
//! 具体工具按类别拆到 fs / shell 子模块。

pub mod fs;
pub mod shell;

use std::io::IsTerminal;
use std::path::{Component, Path, PathBuf};
use std::sync::{Arc, Mutex};

use cici_rust::engine::ports::Dispatch;
use cici_rust::storage::record::Recorder;
use cici_rust::tools::output::truncate;
use cici_rust::tools::tool::ToolSpec;
use serde_json::{json, Value};

/// 敏感路径：写入一律拒绝
pub(crate) const DENY_PATH_PARTS: &[&str] = &[
    ".git/", ".git\\", ".env", ".ssh/", ".ssh\\", "id_rsa", ".aws/", ".aws\\",
];

#[derive(PartialEq, Clone, Copy, Debug)]
pub enum Risk {
    ReadOnly,
    Normal,
    Danger,
}

pub struct Ctx {
    pub(crate) root: PathBuf,
    pub(crate) read_only: bool,
    pub(crate) yes: bool,
    pub(crate) quiet: bool,
    pub(crate) exec_timeout: u64,
    pub(crate) rec: Arc<Mutex<Option<Recorder>>>,
}

impl Ctx {
    pub fn new(
        root: PathBuf,
        read_only: bool,
        yes: bool,
        quiet: bool,
        exec_timeout: u64,
        rec: Arc<Mutex<Option<Recorder>>>,
    ) -> Self {
        Ctx { root, read_only, yes, quiet, exec_timeout, rec }
    }

    pub(crate) fn resolve(&self, p: &str) -> std::result::Result<PathBuf, String> {
        let raw = Path::new(if p.trim().is_empty() { "." } else { p });
        if raw.is_absolute() {
            return Err(format!("不允许绝对路径: {p}"));
        }
        let joined = normalize_path(&self.root.join(raw));
        if !joined.starts_with(&self.root) {
            return Err(format!("路径越界（不能离开工作区）: {p}"));
        }
        Ok(joined)
    }

    pub(crate) fn deny_path(&self, p: &str) -> bool {
        let l = p.to_lowercase();
        DENY_PATH_PARTS.iter().any(|d| l.contains(d))
    }

    pub(crate) fn record(&self, kind: &str, step: usize, data: &Value) {
        if let Ok(mut g) = self.rec.lock() {
            if let Some(r) = g.as_mut() {
                let _ = r.append(kind, step, data);
            }
        }
    }

    /// 审批：危险操作在非交互环境下默认拒绝。
    pub fn approve(&self, risk: Risk, desc: &str) -> bool {
        let allowed = match risk {
            Risk::ReadOnly => true,
            Risk::Normal => !self.read_only,
            Risk::Danger => {
                if self.yes {
                    true
                } else if self.read_only || !std::io::stdin().is_terminal() {
                    false
                } else {
                    print!("\n⚠ 需要审批 [{risk:?}] {desc}\n执行？[y/N] ");
                    let _ = std::io::Write::flush(&mut std::io::stdout());
                    let mut line = String::new();
                    if std::io::stdin().read_line(&mut line).unwrap_or(0) == 0 {
                        false
                    } else {
                        matches!(line.trim().to_lowercase().as_str(), "y" | "yes")
                    }
                }
            }
        };
        self.record(
            "approval",
            0,
            &json!({"risk": format!("{risk:?}"), "action": desc, "allowed": allowed}),
        );
        if !allowed {
            println!("  ✗ 已拒绝: {desc}（{risk:?}）");
        }
        allowed
    }

    fn show_call(&self, name: &str, args: &Value) {
        if self.quiet {
            return;
        }
        println!("  → {name} {}", truncate(&args.to_string(), 160));
    }

    fn show_result(&self, out: &str) {
        if self.quiet {
            return;
        }
        let first = out.lines().find(|l| !l.trim().is_empty()).unwrap_or("");
        println!("  ← {}", truncate(first, 160));
    }

    fn run_tool(&self, name: &str, args: &Value) -> String {
        self.show_call(name, args);
        let out = match name {
            "list_dir" => self.list_dir(args),
            "read_file" => self.read_file(args),
            "write_file" => self.write_file(args),
            "search" => self.search(args),
            "exec" => self.exec(args),
            other => Err(format!("未知工具: {other}")),
        };
        let s = match out {
            Ok(s) => truncate(&s, 12_000),
            Err(e) => format!("工具执行失败: {e}"),
        };
        self.show_result(&s);
        self.record("tool", 0, &json!({"name": name, "args": args, "result": truncate(&s, 2000)}));
        s
    }
}

impl Dispatch for Ctx {
    fn dispatch(&self, name: &str, args: &Value) -> String {
        self.run_tool(name, args)
    }
}

pub(crate) fn normalize_path(p: &Path) -> PathBuf {
    let mut out = PathBuf::new();
    for c in p.components() {
        match c {
            Component::ParentDir => {
                out.pop();
            }
            Component::CurDir => {}
            other => out.push(other.as_os_str()),
        }
    }
    out
}

pub fn specs() -> Vec<ToolSpec> {
    vec![
        ToolSpec::new(
            "list_dir",
            "列出工作区内某个目录的文件和子目录",
            json!({"type":"object","properties":{"path":{"type":"string","description":"相对工作区路径，默认 ."}},"required":[]}),
        ),
        ToolSpec::new(
            "read_file",
            "读取工作区内的文本文件（带行号分页，二进制返回十六进制）",
            json!({"type":"object","properties":{
                "path":{"type":"string","description":"相对路径"},
                "offset":{"type":"integer","description":"起始行号（从 0 开始），默认 0"},
                "limit":{"type":"integer","description":"最多返回多少行，默认 400"}
            },"required":["path"]}),
        ),
        ToolSpec::new(
            "write_file",
            "把文本写入工作区内文件（覆盖写，自动建父目录）",
            json!({"type":"object","properties":{
                "path":{"type":"string","description":"相对路径"},
                "content":{"type":"string","description":"完整文件内容"}
            },"required":["path","content"]}),
        ),
        ToolSpec::new(
            "search",
            "在工作区内按子串搜索文件内容，返回 路径:行号: 内容",
            json!({"type":"object","properties":{
                "pattern":{"type":"string","description":"要搜索的子串"},
                "path":{"type":"string","description":"搜索起点目录，默认 ."},
                "max_results":{"type":"integer","description":"最多返回条数，默认 80"}
            },"required":["pattern"]}),
        ),
        ToolSpec::new(
            "exec",
            "在工作区目录下执行命令（Windows: cmd /C；Linux/macOS: sh -c），返回退出码和 stdout/stderr；危险命令需审批",
            json!({"type":"object","properties":{
                "command":{"type":"string","description":"要执行的命令"}
            },"required":["command"]}),
        ),
    ]
}
