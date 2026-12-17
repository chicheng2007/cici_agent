//! 文件类工具：list_dir / read_file / write_file / search。

use cici_rust::tools::output::truncate;
use serde_json::Value;

use super::Ctx;

impl Ctx {
    pub(crate) fn list_dir(&self, args: &Value) -> std::result::Result<String, String> {
        let p = args.get("path").and_then(|v| v.as_str()).unwrap_or(".");
        let dir = self.resolve(p)?;
        let mut entries: Vec<_> = std::fs::read_dir(&dir)
            .map_err(|e| format!("{dir:?}: {e}"))?
            .filter_map(|e| e.ok())
            .collect();
        entries.sort_by_key(|e| e.file_name());
        let mut lines = Vec::new();
        for e in entries {
            let md = match e.metadata() {
                Ok(m) => m,
                Err(_) => continue,
            };
            let name = e.file_name().to_string_lossy().to_string();
            if md.is_dir() {
                lines.push(format!("d  {name}/"));
            } else {
                lines.push(format!("f  {name} ({} B)", md.len()));
            }
        }
        if lines.is_empty() {
            return Ok("(空目录)".into());
        }
        Ok(format!("{} 项:\n{}", lines.len(), lines.join("\n")))
    }

    pub(crate) fn read_file(&self, args: &Value) -> std::result::Result<String, String> {
        let p = args.get("path").and_then(|v| v.as_str()).unwrap_or("");
        let path = self.resolve(p)?;
        let md = std::fs::metadata(&path).map_err(|e| format!("{path:?}: {e}"))?;
        if md.len() > 4 * 1024 * 1024 {
            return Err(format!(
                "文件过大（{} MB），请用 exec + head 分段读",
                md.len() / 1024 / 1024
            ));
        }
        let bytes = std::fs::read(&path).map_err(|e| format!("{path:?}: {e}"))?;
        let offset = args.get("offset").and_then(|v| v.as_u64()).unwrap_or(0) as usize;
        let limit = args.get("limit").and_then(|v| v.as_u64()).unwrap_or(400) as usize;
        match String::from_utf8(bytes.clone()) {
            Ok(text) => {
                let all: Vec<&str> = text.lines().collect();
                let total = all.len();
                let slice: Vec<&str> = all.iter().skip(offset).take(limit).cloned().collect();
                Ok(format!(
                    "{total} 行，显示 {}–{}:\n{}",
                    offset + 1,
                    offset + slice.len(),
                    slice.join("\n")
                ))
            }
            Err(_) => {
                let head = &bytes[..bytes.len().min(256)];
                let hex: Vec<String> = head.iter().map(|b| format!("{b:02x}")).collect();
                Ok(format!(
                    "二进制文件 {} 字节，前 {} 字节:\n{}",
                    bytes.len(),
                    hex.len(),
                    hex.join(" ")
                ))
            }
        }
    }

    pub(crate) fn write_file(&self, args: &Value) -> std::result::Result<String, String> {
        if self.read_only {
            return Err("只读模式，禁止写文件".into());
        }
        let p = args.get("path").and_then(|v| v.as_str()).unwrap_or("");
        let content = args.get("content").and_then(|v| v.as_str()).unwrap_or("");
        if self.deny_path(p) {
            return Err(format!("敏感路径，拒绝写入: {p}"));
        }
        let path = self.resolve(p)?;
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent).map_err(|e| format!("{parent:?}: {e}"))?;
        }
        std::fs::write(&path, content.as_bytes()).map_err(|e| format!("{path:?}: {e}"))?;
        Ok(format!("已写入 {} 字节 → {}", content.len(), path.display()))
    }

    pub(crate) fn search(&self, args: &Value) -> std::result::Result<String, String> {
        let pat = args.get("pattern").and_then(|v| v.as_str()).unwrap_or("");
        if pat.is_empty() {
            return Err("pattern 为空".into());
        }
        let sub = args.get("path").and_then(|v| v.as_str()).unwrap_or(".");
        let base = self.resolve(sub)?;
        let max = args.get("max_results").and_then(|v| v.as_u64()).unwrap_or(80) as usize;
        let mut hits: Vec<String> = Vec::new();
        let mut stack = vec![base];
        while let Some(dir) = stack.pop() {
            let rd = match std::fs::read_dir(&dir) {
                Ok(r) => r,
                Err(_) => continue,
            };
            for e in rd.filter_map(|e| e.ok()) {
                let path = e.path();
                let name = e.file_name().to_string_lossy().to_string();
                if ["target-win", "target", "node_modules", ".git", "build", ".venv", "__pycache__"]
                    .contains(&name.as_str())
                {
                    continue;
                }
                if path.is_dir() {
                    stack.push(path);
                    continue;
                }
                let md = match e.metadata() {
                    Ok(m) => m,
                    Err(_) => continue,
                };
                if md.len() > 1_000_000 {
                    continue;
                }
                let text = match std::fs::read(&path).ok().and_then(|d| String::from_utf8(d).ok()) {
                    Some(t) => t,
                    None => continue,
                };
                for (i, line) in text.lines().enumerate() {
                    if line.contains(pat) {
                        let rel = path.strip_prefix(&self.root).unwrap_or(&path);
                        hits.push(format!(
                            "{}:{}: {}",
                            rel.display(),
                            i + 1,
                            truncate(line.trim(), 200)
                        ));
                        if hits.len() >= max {
                            hits.push(format!("…（达到上限 {max} 条）"));
                            return Ok(hits.join("\n"));
                        }
                    }
                }
            }
        }
        if hits.is_empty() {
            Ok(format!("没有找到包含 {pat:?} 的行"))
        } else {
            Ok(format!("{} 条命中:\n{}", hits.len(), hits.join("\n")))
        }
    }
}
