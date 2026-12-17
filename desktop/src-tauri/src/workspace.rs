//! 读 runs/：目录扫描 + summary.json 解析。

use std::fs;
use std::path::PathBuf;

use crate::engines::{Engine, RunSummary};

/// 解析根目录：传进来的优先，空则用引擎默认值。
pub fn resolve_root(engine: Engine, root: &str) -> PathBuf {
    let text = root.trim();
    if text.is_empty() {
        PathBuf::from(engine.default_root())
    } else {
        PathBuf::from(text)
    }
}

/// 列出所有 run，按 summary.json 的修改时间倒序（最新在前）。
pub fn list_runs(engine: Engine, root: &str) -> Result<Vec<RunSummary>, String> {
    let base = resolve_root(engine, root);
    let runs_dir = base.join("runs");
    if !runs_dir.is_dir() {
        return Err(format!("找不到 runs 目录：{}", runs_dir.display()));
    }

    let entries = fs::read_dir(&runs_dir)
        .map_err(|e| format!("读不了 {}：{e}", runs_dir.display()))?;

    let mut found: Vec<(std::time::SystemTime, RunSummary)> = Vec::new();

    for entry in entries.flatten() {
        let path = entry.path();
        if !path.is_dir() {
            continue;
        }
        let summary_path = path.join("summary.json");
        let Ok(meta) = fs::metadata(&summary_path) else {
            continue; // 没有 summary.json 的目录（跑到一半 / 手工建的）跳过
        };
        let mtime = meta.modified().unwrap_or(std::time::UNIX_EPOCH);

        let Ok(text) = fs::read_to_string(&summary_path) else {
            continue;
        };
        let Ok(raw) = serde_json::from_str::<serde_json::Value>(&text) else {
            continue; // 坏 JSON：不阻断整页，跳过这一条
        };

        let run_id = path
            .file_name()
            .map(|n| n.to_string_lossy().to_string())
            .unwrap_or_default();

        found.push((mtime, engine.normalize(&run_id, raw)));
    }

    found.sort_by(|a, b| b.0.cmp(&a.0));
    Ok(found.into_iter().map(|(_, s)| s).collect())
}

/// 单个 run 的 transcript 路径。
pub fn transcript_path(engine: Engine, root: &str, run_id: &str) -> PathBuf {
    let base: PathBuf = resolve_root(engine, root);
    base.join("runs").join(sanitize_run_id(run_id)).join("transcript.jsonl")
}

/// 只允许单段目录名，挡住 `../` 这类穿越。
pub fn sanitize_run_id(run_id: &str) -> String {
    let cleaned: String = run_id
        .chars()
        .filter(|c| *c != '/' && *c != '\\' && *c != '\0')
        .collect();
    if cleaned.is_empty() || cleaned == "." || cleaned == ".." {
        "_invalid_".to_string()
    } else {
        cleaned
    }
}

/// 一个 run 的目录（已做 run_id 清洗，挡住 ../ 穿越）。
pub fn run_dir(engine: Engine, root: &str, run_id: &str) -> PathBuf {
    resolve_root(engine, root)
        .join("runs")
        .join(sanitize_run_id(run_id))
}

/// 归档目录：runs/.archive/<run_id>
pub fn archive_dir(engine: Engine, root: &str, run_id: &str) -> PathBuf {
    resolve_root(engine, root)
        .join("runs")
        .join(".archive")
        .join(sanitize_run_id(run_id))
}

/// 删除一个 run 目录。只允许删 runs 下的一级子目录。
pub fn delete_run(engine: Engine, root: &str, run_id: &str) -> Result<(), String> {
    let dir = run_dir(engine, root, run_id);
    if !dir.is_dir() {
        return Err(format!("没有这个 run：{}", dir.display()));
    }
    // 双保险：路径必须真的在 runs/ 下面
    let runs = resolve_root(engine, root).join("runs");
    let canonical_dir = dir.canonicalize().map_err(|e| format!("解析路径失败：{e}"))?;
    let canonical_runs = runs.canonicalize().map_err(|e| format!("解析 runs 失败：{e}"))?;
    if !canonical_dir.starts_with(&canonical_runs) || canonical_dir == canonical_runs {
        return Err("拒绝删除：路径不在 runs 下".into());
    }
    fs::remove_dir_all(&dir).map_err(|e| format!("删除失败：{e}"))
}

/// 归档：移到 runs/.archive/ 下（不删数据，列表里默认不显示）。
pub fn archive_run(engine: Engine, root: &str, run_id: &str) -> Result<PathBuf, String> {
    let src = run_dir(engine, root, run_id);
    if !src.is_dir() {
        return Err(format!("没有这个 run：{}", src.display()));
    }
    let dst = archive_dir(engine, root, run_id);
    if let Some(parent) = dst.parent() {
        fs::create_dir_all(parent).map_err(|e| format!("建归档目录失败：{e}"))?;
    }
    if dst.exists() {
        return Err("归档目录里已有同名 run".into());
    }
    fs::rename(&src, &dst).map_err(|e| format!("归档失败：{e}"))?;
    Ok(dst)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    fn temp_project() -> PathBuf {
        let mut p = std::env::temp_dir();
        let n = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        p.push(format!("cici-ws-test-{n}"));
        fs::create_dir_all(p.join("runs").join("misc1")).unwrap();
        fs::write(p.join("runs").join("misc1").join("summary.json"), "{}").unwrap();
        p
    }

    fn root_of(p: &PathBuf) -> String {
        p.to_string_lossy().to_string()
    }

    #[test]
    fn sanitize_strips_separators() {
        assert_eq!(sanitize_run_id("../etc"), "..etc");
        assert_eq!(sanitize_run_id(r"a/b\c"), "abc");
        assert_eq!(sanitize_run_id(".."), "_invalid_");
        assert_eq!(sanitize_run_id(""), "_invalid_");
        assert_eq!(sanitize_run_id("misc1"), "misc1");
    }

    #[test]
    fn delete_removes_only_inside_runs() {
        let proj = temp_project();
        let root = root_of(&proj);

        delete_run(Engine::Cc, &root, "misc1").expect("正常删除应该成功");
        assert!(!proj.join("runs").join("misc1").exists());
        assert!(proj.join("runs").exists(), "runs 本身不能被删");

        fs::remove_dir_all(&proj).ok();
    }

    #[test]
    fn delete_refuses_traversal() {
        let proj = temp_project();
        let root = root_of(&proj);

        // ".." 被清洗成 _invalid_，目录不存在 -> Err
        assert!(delete_run(Engine::Cc, &root, "..").is_err());
        // 带斜杠的会被清洗，同样找不到
        assert!(delete_run(Engine::Cc, &root, "../runs").is_err());
        // runs 本身不是一级 run 目录
        assert!(proj.join("runs").exists());

        fs::remove_dir_all(&proj).ok();
    }

    #[test]
    fn delete_missing_run_is_error() {
        let proj = temp_project();
        let root = root_of(&proj);
        assert!(delete_run(Engine::Cc, &root, "nope").is_err());
        fs::remove_dir_all(&proj).ok();
    }

    #[test]
    fn archive_moves_to_dot_archive() {
        let proj = temp_project();
        let root = root_of(&proj);

        let dst = archive_run(Engine::Cc, &root, "misc1").expect("归档应该成功");
        assert!(!proj.join("runs").join("misc1").exists(), "原目录应已移走");
        assert!(dst.exists(), "归档目录应存在");
        assert!(dst.to_string_lossy().contains(".archive"));
        assert_eq!(dst.file_name().unwrap(), "misc1");

        fs::remove_dir_all(&proj).ok();
    }

    #[test]
    fn archive_conflict_is_error() {
        let proj = temp_project();
        let root = root_of(&proj);
        archive_run(Engine::Cc, &root, "misc1").unwrap();
        // 再造一个同名
        fs::create_dir_all(proj.join("runs").join("misc1")).unwrap();
        assert!(archive_run(Engine::Cc, &root, "misc1").is_err());
        fs::remove_dir_all(&proj).ok();
    }

    #[test]
    fn run_dir_stays_under_runs() {
        let proj = temp_project();
        let root = root_of(&proj);
        let d = run_dir(Engine::Cc, &root, "../../etc");
        assert!(d.starts_with(proj.join("runs")), "run_dir 不能跑出 runs");
        fs::remove_dir_all(&proj).ok();
    }
}

#[cfg(test)]
mod list_tests {
    use super::*;
    use std::fs;

    fn temp_runs() -> PathBuf {
        let mut p = std::env::temp_dir();
        let n = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(0);
        p.push(format!("cici-list-test-{n}"));
        fs::create_dir_all(p.join("runs")).unwrap();
        p
    }

    fn write_run(proj: &PathBuf, name: &str, json: &str) {
        let d = proj.join("runs").join(name);
        fs::create_dir_all(&d).unwrap();
        fs::write(d.join("summary.json"), json).unwrap();
    }

    #[test]
    fn missing_runs_dir_is_error() {
        let mut p = std::env::temp_dir();
        p.push("cici-no-such-project-xyz");
        let root = p.to_string_lossy().to_string();
        assert!(list_runs(Engine::Cc, &root).is_err());
    }

    #[test]
    fn skips_dirs_without_summary() {
        let proj = temp_runs();
        let root = proj.to_string_lossy().to_string();
        fs::create_dir_all(proj.join("runs").join("no-summary")).unwrap();
        write_run(&proj, "good", r#"{"challenge":"misc1","ok":true,"model":"m"}"#);

        let runs = list_runs(Engine::Cc, &root).unwrap();
        assert_eq!(runs.len(), 1, "没有 summary.json 的目录应被跳过");
        assert_eq!(runs[0].id, "good");
        fs::remove_dir_all(&proj).ok();
    }

    #[test]
    fn skips_broken_json() {
        let proj = temp_runs();
        let root = proj.to_string_lossy().to_string();
        write_run(&proj, "broken", "{not json");
        write_run(&proj, "good", r#"{"challenge":"misc2","ok":true,"model":"m"}"#);

        let runs = list_runs(Engine::Cc, &root).unwrap();
        assert_eq!(runs.len(), 1, "坏 JSON 应被跳过而不是让整页失败");
        assert_eq!(runs[0].id, "good");
        fs::remove_dir_all(&proj).ok();
    }

    #[test]
    fn normalizes_cc_fields() {
        let proj = temp_runs();
        let root = proj.to_string_lossy().to_string();
        write_run(&proj, "misc9-A-r0",
            r#"{"challenge":"misc9","model":"deepseek-flash","hint_name":"A",
                "ok":true,"reason":"success","steps":17,"elapsed_s":98.1,
                "cost":0.2081,"cache_hit_rate":0.927,"suspicious":true,
                "answer":"flag{x}"}"#);

        let runs = list_runs(Engine::Cc, &root).unwrap();
        let r = &runs[0];
        assert_eq!(r.title, "misc9");
        assert_eq!(r.subtitle, "档位 A · deepseek-flash");
        assert!(r.suspicious);
        assert_eq!(r.steps, 17);
        assert_eq!(r.answer.as_deref(), Some("flag{x}"));
        fs::remove_dir_all(&proj).ok();
    }

    #[test]
    fn normalizes_ncc_fields() {
        let proj = temp_runs();
        let root = proj.to_string_lossy().to_string();
        write_run(&proj, "chat-1",
            r#"{"task":"把 data.csv 转成 out.json，要求保证字段类型正确、数字不要变成字符串、并且用两空格缩进、最后再校验一遍文件结构是否完整符合预期",
                "model":"deepseek-flash","reason":"success","check_cmd":"test -f out.json"}"#);

        let runs = list_runs(Engine::Ncc, &root).unwrap();
        let r = &runs[0];
        assert!(r.title.starts_with("把 data.csv"));
        assert!(r.title.ends_with('…'), "长任务应被截断");
        assert!(r.subtitle.contains("test -f out.json"));
        assert!(r.ok, "只有 reason=success 也算成功");
        fs::remove_dir_all(&proj).ok();
    }

    #[test]
    fn sorts_by_mtime_desc() {
        let proj = temp_runs();
        let root = proj.to_string_lossy().to_string();
        write_run(&proj, "old", r#"{"challenge":"a","ok":true,"model":"m"}"#);
        std::thread::sleep(std::time::Duration::from_millis(20));
        write_run(&proj, "new", r#"{"challenge":"b","ok":true,"model":"m"}"#);

        let runs = list_runs(Engine::Cc, &root).unwrap();
        assert_eq!(runs[0].id, "new", "最新的应排在前面");
        fs::remove_dir_all(&proj).ok();
    }
}
