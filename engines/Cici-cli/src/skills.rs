//! 技能：读引擎根下 `skills/*.md`，把启用的技能拼进 system prompt。
//! 与桌面端 `src-tauri/src/skills.rs` 的约定一致：
//!   - 只有 `.md` 是启用状态，`.md.disabled` 视为停用
//!   - frontmatter 只认 `key: value`（name / when / tags）

use std::path::{Path, PathBuf};

use crate::cli::Args;

pub struct Skill {
    pub name: String,
    pub when: String,
    pub tags: Vec<String>,
    pub body: String,
}

/// 引擎根：--root > $CICI_ROOT > exe 同级 > cwd（与 bridge 的 runs 根一致）
pub fn engine_root(a: &Args) -> PathBuf {
    a.root
        .clone()
        .or_else(|| std::env::var("CICI_ROOT").ok().map(PathBuf::from))
        .or_else(|| {
            std::env::current_exe()
                .ok()
                .and_then(|p| p.parent().map(Path::to_path_buf))
        })
        .unwrap_or_else(|| std::env::current_dir().unwrap_or_else(|_| PathBuf::from(".")))
}

fn split_front(text: &str) -> (Vec<(String, String)>, String) {
    let trimmed = text.trim_start();
    if !trimmed.starts_with("---") {
        return (Vec::new(), text.to_string());
    }
    let rest = &trimmed[3..];
    let Some(end) = rest.find("\n---") else {
        return (Vec::new(), text.to_string());
    };
    let meta_text = &rest[..end];
    let body = rest[end + 4..].trim_start_matches('\n').to_string();
    let mut meta = Vec::new();
    for line in meta_text.lines() {
        let line = line.trim();
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        if let Some((k, v)) = line.split_once(':') {
            meta.push((k.trim().to_lowercase(), v.trim().to_string()));
        }
    }
    (meta, body)
}

fn meta_of(meta: &[(String, String)], key: &str) -> String {
    meta.iter()
        .find(|(k, _)| k == key)
        .map(|(_, v)| v.clone())
        .unwrap_or_default()
}

/// 读 `root/skills/*.md`（跳过 `.disabled`），按文件名排序。
pub fn load(root: &Path) -> Vec<Skill> {
    let dir = root.join("skills");
    let mut out = Vec::new();
    let entries = match std::fs::read_dir(dir) {
        Ok(e) => e,
        Err(_) => return out,
    };
    for e in entries.filter_map(|e| e.ok()) {
        let path = e.path();
        if path.extension().and_then(|s| s.to_str()) != Some("md") {
            continue;
        }
        let Ok(text) = std::fs::read_to_string(&path) else {
            continue;
        };
        let (meta, body) = split_front(&text);
        if body.trim().is_empty() {
            continue;
        }
        let stem = path
            .file_stem()
            .map(|s| s.to_string_lossy().to_string())
            .unwrap_or_default();
        let name = {
            let n = meta_of(&meta, "name");
            if n.is_empty() { stem } else { n }
        };
        let tags: Vec<String> = meta_of(&meta, "tags")
            .split(|c| c == ',' || c == '，')
            .map(|t| t.trim().to_string())
            .filter(|t| !t.is_empty())
            .collect();
        out.push(Skill {
            name,
            when: meta_of(&meta, "when"),
            tags,
            body,
        });
    }
    out.sort_by(|a, b| a.name.cmp(&b.name));
    out
}

/// 把技能拼进 system prompt。单个技能超过 4000 字符时只列标题+路径提示，
/// 总预算 12000 字符，防止把上下文撑爆。
pub fn augment(system: &str, root: &Path) -> String {
    let skills = load(root);
    if skills.is_empty() {
        return system.to_string();
    }
    let mut out = String::from(system);
    out.push_str("\n\n# 技能库\n");
    out.push_str("下面是用户维护的技能，按「适用」判断要不要用；用了就照它的步骤做。\n");

    let mut budget = 12_000usize;
    for s in &skills {
        let head = format!(
            "\n## {}\n适用：{}\n{}",
            s.name,
            if s.when.is_empty() { "（未写适用条件）" } else { &s.when },
            if s.tags.is_empty() { String::new() } else { format!("标签：{}\n", s.tags.join("、")) }
        );
        let body: String = if s.body.chars().count() > 4000 {
            s.body.chars().take(4000).collect::<String>() + "\n…（技能过长，已截断）"
        } else {
            s.body.clone()
        };
        let entry = format!("{head}{body}\n");
        if entry.len() > budget {
            out.push_str(&format!("（技能 {} 因上下文预算跳过，需要时用 read_file 读）\n", s.name));
            continue;
        }
        budget -= entry.len();
        out.push_str(&entry);
    }
    out
}
