//! 命令执行工具 + 风险分级。

use std::io::Read;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

use serde_json::Value;

use super::{Ctx, Risk};

const DANGER_WORDS: &[&str] = &[
    "rm -rf", "rm -fr", "rm -r ", "rd /s", "del /s", "del /f", "del /q", "format ",
    "mkfs", "dd if=", "shutdown", "reboot", "reg delete", "reg add", "net user",
    "net localgroup", "takeown", "icacls", "diskpart", "bcdedit", "cipher /w",
    "chmod 777", "chown -r", "curl | sh", "curl|sh", "wget | sh", "wget|sh",
    "| sh", "| bash", "powershell -enc", "invoke-expression", "> /dev/sda",
    ":(){", "kill -9 -1", "taskkill /f /im",
];

const READONLY_WORDS: &[&str] = &[
    "ls", "dir", "cat", "type", "head", "tail", "find", "grep", "git", "pwd",
    "echo", "whoami", "where", "tree", "du", "df", "ps", "stat", "file",
    "wc", "md5sum", "sha256sum", "certutil -hashfile", "netstat", "ipconfig",
];

pub(crate) fn classify(cmd: &str) -> Risk {
    let l = cmd.to_lowercase();
    if DANGER_WORDS.iter().any(|w| l.contains(w)) {
        return Risk::Danger;
    }
    let first = l.trim_start().split_whitespace().next().unwrap_or("");
    if READONLY_WORDS.contains(&first) && !l.contains('>') {
        Risk::ReadOnly
    } else {
        Risk::Normal
    }
}

impl Ctx {
    pub(crate) fn exec(&self, args: &Value) -> std::result::Result<String, String> {
        let cmd = args.get("command").and_then(|v| v.as_str()).unwrap_or("");
        if cmd.trim().is_empty() {
            return Err("command 为空".into());
        }
        let risk = classify(cmd);
        if self.read_only && risk != Risk::ReadOnly {
            return Err("只读模式，只允许只读命令".into());
        }
        if !self.approve(risk, &format!("exec: {cmd}")) {
            return Ok("已拒绝执行：该命令需要审批（用 --yes 放行，或交互确认）".into());
        }

        let mut c = if cfg!(windows) {
            let mut c = Command::new("cmd");
            c.args(["/C", cmd]);
            c
        } else {
            let mut c = Command::new("sh");
            c.args(["-c", cmd]);
            c
        };
        let mut child = c
            .current_dir(&self.root)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .map_err(|e| format!("启动命令失败: {e}"))?;
        let mut so = child.stdout.take().ok_or("拿不到 stdout")?;
        let mut se = child.stderr.take().ok_or("拿不到 stderr")?;
        let h1 = std::thread::spawn(move || {
            let mut b = Vec::new();
            let _ = so.read_to_end(&mut b);
            b
        });
        let h2 = std::thread::spawn(move || {
            let mut b = Vec::new();
            let _ = se.read_to_end(&mut b);
            b
        });
        let start = Instant::now();
        let status = loop {
            match child.try_wait() {
                Ok(Some(s)) => break s,
                Ok(None) => {
                    if start.elapsed() > Duration::from_secs(self.exec_timeout) {
                        let _ = child.kill();
                        let _ = child.wait();
                        return Err(format!("命令超时（{}s），已终止: {cmd}", self.exec_timeout));
                    }
                    std::thread::sleep(Duration::from_millis(20));
                }
                Err(e) => return Err(format!("等待命令失败: {e}")),
            }
        };
        let out = String::from_utf8_lossy(&h1.join().unwrap_or_default()).to_string();
        let err = String::from_utf8_lossy(&h2.join().unwrap_or_default()).to_string();
        let mut s = format!("exit={}\n--- stdout ---\n{}", status.code().unwrap_or(-1), out);
        if !err.trim().is_empty() {
            s.push_str(&format!("\n--- stderr ---\n{err}"));
        }
        Ok(s)
    }
}
