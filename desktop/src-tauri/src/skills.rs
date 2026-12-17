//! 技能文件：读 / 写 / 启停。
//!
//! 技能就是引擎根下 `skills/*.md`，带极简 frontmatter（只认 `key: value`）。
//! 停用靠改名 `x.md` -> `x.md.disabled`，加载器只认 `.md`。

use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct SkillInfo {
    pub name: String,
    pub when: String,
    pub tags: Vec<String>,
    pub body: String,
    pub path: String,
    pub enabled: bool,
}

fn skills_dir(root: &str) -> PathBuf {
    Path::new(root).join("skills")
}

/// 拆 frontmatter：返回 (meta, body)。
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

fn parse_skill(path: &Path, enabled: bool) -> Option<SkillInfo> {
    let text = std::fs::read_to_string(path).ok()?;
    let (meta, body) = split_front(&text);
    if body.trim().is_empty() {
        return None;
    }
    let stem = path
        .file_name()
        .map(|s| s.to_string_lossy().trim_end_matches(".disabled").trim_end_matches(".md").to_string())
        .unwrap_or_default();
    let name = {
        let n = meta_of(&meta, "name");
        if n.is_empty() { stem } else { n }
    };
    let tags = meta_of(&meta, "tags")
        .split(|c| c == ',' || c == '，')
        .map(|t| t.trim().to_string())
        .filter(|t| !t.is_empty())
        .collect();

    Some(SkillInfo {
        name,
        when: meta_of(&meta, "when"),
        tags,
        body,
        path: path.to_string_lossy().to_string(),
        enabled,
    })
}

/// 列出所有技能（含已停用的）。
#[tauri::command]
pub fn skills_list(cici_root: String) -> Result<Vec<SkillInfo>, String> {
    let dir = skills_dir(&cici_root);
    if !dir.is_dir() {
        return Ok(Vec::new());
    }
    let mut out = Vec::new();
    let entries = std::fs::read_dir(&dir).map_err(|e| format!("读不了 {}：{e}", dir.display()))?;
    for entry in entries.flatten() {
        let p = entry.path();
        if !p.is_file() {
            continue;
        }
        let fname = p.file_name().map(|s| s.to_string_lossy().to_string()).unwrap_or_default();
        let (enabled, ok) = if fname.ends_with(".md") {
            (true, true)
        } else if fname.ends_with(".md.disabled") {
            (false, true)
        } else {
            (false, false)
        };
        if !ok {
            continue;
        }
        if let Some(info) = parse_skill(&p, enabled) {
            out.push(info);
        }
    }
    out.sort_by(|a, b| a.name.cmp(&b.name));
    Ok(out)
}

/// 启用/停用：改文件后缀。
#[tauri::command]
pub fn skills_toggle(path: String, enabled: bool) -> Result<String, String> {
    let p = PathBuf::from(&path);
    if !p.is_file() {
        return Err(format!("技能文件不存在：{path}"));
    }
    let text = p.to_string_lossy().to_string();
    let (from, to) = if enabled {
        (text.clone(), text.trim_end_matches(".disabled").to_string())
    } else {
        (text.clone(), format!("{text}.disabled"))
    };
    if Path::new(&to).exists() {
        return Err("目标文件名已存在".into());
    }
    std::fs::rename(&from, &to).map_err(|e| format!("改名失败：{e}"))?;
    Ok(to)
}

/// 新建或覆盖一个技能文件。
#[tauri::command]
pub fn skills_save(cici_root: String, name: String, content: String) -> Result<String, String> {
    // 只取文件名，挡住路径穿越
    let safe: String = name
        .chars()
        .filter(|c| !matches!(c, '/' | '\\' | ':' | '*' | '?' | '"' | '<' | '>' | '|'))
        .collect();
    let safe = safe.trim().trim_end_matches(".md").to_string();
    if safe.is_empty() {
        return Err("文件名不合法".into());
    }
    let dir = skills_dir(&cici_root);
    std::fs::create_dir_all(&dir).map_err(|e| format!("建不了 skills 目录：{e}"))?;
    let target = dir.join(format!("{safe}.md"));
    std::fs::write(&target, content).map_err(|e| format!("写失败：{e}"))?;
    Ok(target.to_string_lossy().to_string())
}

#[tauri::command]
pub fn skills_delete(path: String) -> Result<(), String> {
    let p = PathBuf::from(&path);
    if !p.is_file() {
        return Err(format!("技能文件不存在：{path}"));
    }
    std::fs::remove_file(&p).map_err(|e| format!("删除失败：{e}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn split_front_reads_meta() {
        let (meta, body) = split_front("---\nname: rev\nwhen: 二进制\ntags: 逆向, elf\n---\n步骤\n");
        assert_eq!(meta_of(&meta, "name"), "rev");
        assert_eq!(meta_of(&meta, "when"), "二进制");
        assert_eq!(body.trim(), "步骤");
    }

    #[test]
    fn no_front_keeps_whole_body() {
        let (meta, body) = split_front("就是一段说明\n");
        assert!(meta.is_empty());
        assert_eq!(body.trim(), "就是一段说明");
    }

    #[test]
    fn parse_skill_uses_filename_when_no_name() {
        let dir = std::env::temp_dir().join(format!(
            "cici-skill-{}",
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.as_nanos())
                .unwrap_or(0)
        ));
        std::fs::create_dir_all(&dir).unwrap();
        let p = dir.join("plain.md");
        std::fs::write(&p, "正文\n").unwrap();
        let info = parse_skill(&p, true).unwrap();
        assert_eq!(info.name, "plain");
        assert!(info.enabled);
        std::fs::remove_dir_all(&dir).ok();
    }

    #[test]
    fn empty_body_is_skipped() {
        let dir = std::env::temp_dir().join(format!(
            "cici-skill2-{}",
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.as_nanos())
                .unwrap_or(0)
        ));
        std::fs::create_dir_all(&dir).unwrap();
        let p = dir.join("empty.md");
        std::fs::write(&p, "---\nname: x\n---\n\n").unwrap();
        assert!(parse_skill(&p, true).is_none());
        std::fs::remove_dir_all(&dir).ok();
    }
}
