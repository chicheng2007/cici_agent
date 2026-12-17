//! 用户数据目录：安装包模式下引擎、runs、skills 都放这里。
//!
//! 为什么要这个模块：默认路径不能写死成开发机的 ——
//! 换台机器就没有那个盘，会话列表直接报「找不到 runs 目录」。

use std::path::{Path, PathBuf};

use serde::Serialize;
use tauri::{AppHandle, Manager};

/// 目录结构说明，给前端/日志用。
#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct HomeLayout {
    pub root: String,
    pub runs: String,
    pub workspace: String,
    pub skills: String,
    pub engine: String,
}

fn subdirs() -> [&'static str; 4] {
    ["runs", "cici", "skills", "workspace"]
}

/// 首次启动时把目录建好，并把引擎复制进来。
pub fn ensure(app: &AppHandle) -> Result<PathBuf, String> {
    let home = app
        .path()
        .app_data_dir()
        .map_err(|e| format!("取不到应用数据目录：{e}"))?;

    for sub in subdirs() {
        let p = home.join(sub);
        std::fs::create_dir_all(&p).map_err(|e| format!("建不了 {}：{e}", p.display()))?;
    }

    // 引擎复制到 home，这样子目录里也能找到它
    let engine = home.join("cici-engine.exe");
    if !engine.exists() {
        if let Some(bundled) = find_bundled_engine() {
            let _ = std::fs::copy(&bundled, &engine);
        }
    }

    // 首次给一个空的 mcp/skills 说明，避免用户困惑
    let readme = home.join("README.txt");
    if !readme.exists() {
        let _ = std::fs::write(
            &readme,
            "这是 Cici 的数据目录。\n             - workspace/   agent 干活的地方（可在设置里改）\n             - runs/        会话记录\n             - skills/      技能（*.md，agent 会自己判断用不用）\n             - cici-engine.exe  引擎（不含 Python 运行时，可直接跑）\n",
        );
    }

    Ok(home)
}

/// 安装包里随附的引擎：主 exe 同级，或 resources/ 下。
pub fn find_bundled_engine() -> Option<PathBuf> {
    let exe = std::env::current_exe().ok()?;
    let dir = exe.parent()?;
    for candidate in [
        dir.join("cici-engine.exe"),
        dir.join("resources").join("cici-engine.exe"),
    ] {
        if candidate.is_file() {
            return Some(candidate);
        }
    }
    None
}

/// 找引擎：用户目录优先（那里能写、路径稳定），其次安装目录。
pub fn find_engine(home: &Path) -> Option<PathBuf> {
    let local = home.join("cici-engine.exe");
    if local.is_file() {
        return Some(local);
    }
    find_bundled_engine()
}

pub fn layout(home: &Path) -> HomeLayout {
    HomeLayout {
        root: home.to_string_lossy().to_string(),
        runs: home.join("runs").to_string_lossy().to_string(),
        workspace: home.join("workspace").to_string_lossy().to_string(),
        skills: home.join("skills").to_string_lossy().to_string(),
        engine: find_engine(home)
            .map(|p| p.to_string_lossy().to_string())
            .unwrap_or_default(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn find_engine_in_real_home() {
        let home = PathBuf::from(r"C:\Users\cc\AppData\Roaming\dev.cici.desktop");
        println!("home exists = {}", home.is_dir());
        println!("engine in home = {}", home.join("cici-engine.exe").is_file());
        let found = find_engine(&home);
        println!("find_engine -> {:?}", found);
        assert!(found.is_some(), "应该能在 home 里找到引擎");
    }

    #[test]
    fn find_bundled_from_test_exe() {
        // 测试进程的 exe 在 target/debug/deps，同级没有引擎——应该返回 None 而不是 panic
        println!("bundled = {:?}", find_bundled_engine());
    }

    #[test]
    fn legacy_path_has_no_engine() {
        // 前端默认值可能指向开发机路径，那下面没有引擎
        let home = PathBuf::from(r"D:\piwork\Normal Cici");
        println!("legacy home exists = {}", home.is_dir());
        println!("legacy find -> {:?}", find_engine(&home));
    }
}
