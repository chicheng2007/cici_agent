//! Cici 桌面窗口：Tauri v2 入口。
//!
//! 渲染进程只通过这里暴露的命令访问文件系统与子进程，不直接拿 Node / fs 能力。

mod engines;
mod home;
mod session;
mod skills;
mod transcript;
mod workspace;

use std::sync::{Arc, Mutex};

use engines::{Engine, RunSummary};
use session::{SessionConfig, SessionStarted, Sessions};
use transcript::ReadTranscriptResult;
use tauri::{AppHandle, Manager, State};

#[tauri::command]
fn list_runs(engine: String, root: String) -> Result<Vec<RunSummary>, String> {
    let e = Engine::parse(&engine)?;
    workspace::list_runs(e, &root)
}

#[tauri::command]
fn read_transcript(
    engine: String,
    root: String,
    run_id: String,
    from_bytes: u64,
) -> Result<ReadTranscriptResult, String> {
    let e = Engine::parse(&engine)?;
    let path = workspace::transcript_path(e, &root, &run_id);
    transcript::read_from(&path, from_bytes)
}

/// 默认根目录：安装包模式用应用数据目录，源码模式才用项目路径。
#[tauri::command]
fn default_root(app: AppHandle, engine: String) -> Result<String, String> {
    Engine::parse(&engine)?;
    if let Ok(home) = app.path().app_data_dir() {
        if home.join("cici").is_dir() || home.join("cici-engine.exe").is_file() {
            return Ok(home.to_string_lossy().to_string());
        }
    }
    Ok(Engine::parse(&engine)?.default_root().to_string())
}

/// 数据目录布局（前端设置面板用来回填默认值）。
/// 让用户选一个目录（原生对话框）。取消返回 None。
#[tauri::command]
fn pick_dir() -> Option<String> {
    rfd::FileDialog::new()
        .pick_folder()
        .map(|p| p.to_string_lossy().to_string())
}

#[tauri::command]
fn app_home(app: AppHandle) -> Result<home::HomeLayout, String> {
    let root = app.path().app_data_dir().map_err(|e| e.to_string())?;
    Ok(home::layout(&root))
}

// ---------- 会话管理 ----------

#[tauri::command]
fn delete_run(engine: String, root: String, run_id: String) -> Result<(), String> {
    workspace::delete_run(Engine::parse(&engine)?, &root, &run_id)
}

#[tauri::command]
fn archive_run(engine: String, root: String, run_id: String) -> Result<String, String> {
    workspace::archive_run(Engine::parse(&engine)?, &root, &run_id)
        .map(|p| p.to_string_lossy().to_string())
}

/// 在资源管理器里定位这个 run（Windows: explorer /select）。
#[tauri::command]
fn reveal_run(engine: String, root: String, run_id: String) -> Result<(), String> {
    let dir = workspace::run_dir(Engine::parse(&engine)?, &root, &run_id);
    if !dir.is_dir() {
        return Err(format!("没有这个 run：{}", dir.display()));
    }
    #[cfg(windows)]
    {
        std::process::Command::new("explorer")
            .arg(format!("/select,{}", dir.display()))
            .spawn()
            .map_err(|e| format!("打不开资源管理器：{e}"))?;
    }
    #[cfg(target_os = "macos")]
    {
        std::process::Command::new("open")
            .arg("-R").arg(&dir)
            .spawn()
            .map_err(|e| format!("打不开 Finder：{e}"))?;
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        std::process::Command::new("xdg-open")
            .arg(dir.parent().unwrap_or(&dir))
            .spawn()
            .map_err(|e| format!("打不开文件管理器：{e}"))?;
    }
    Ok(())
}

/// 用系统默认程序打开一个文件（交付物点一下就看）。
#[tauri::command]
fn open_path(path: String) -> Result<(), String> {
    let p = std::path::PathBuf::from(&path);
    if !p.exists() {
        return Err(format!("文件不存在：{path}"));
    }
    #[cfg(windows)]
    {
        // start 是 cmd 内置命令，必须经过 cmd
        std::process::Command::new("cmd")
            .args(["/C", "start", "", &path])
            .spawn()
            .map_err(|e| format!("打开失败：{e}"))?;
    }
    #[cfg(target_os = "macos")]
    {
        std::process::Command::new("open").arg(&path)
            .spawn().map_err(|e| format!("打开失败：{e}"))?;
    }
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        std::process::Command::new("xdg-open").arg(&path)
            .spawn().map_err(|e| format!("打开失败：{e}"))?;
    }
    Ok(())
}

/// 把前端拖/选的文件写进工作区，返回落盘路径。
#[tauri::command]
fn save_attachment(workdir: String, name: String, base64: String) -> Result<String, String> {
    use std::io::Write;
    // 只取文件名，挡住 ../ 穿越
    let safe = std::path::Path::new(&name)
        .file_name()
        .map(|s| s.to_string_lossy().to_string())
        .filter(|s| !s.is_empty())
        .ok_or("文件名不合法")?;

    let dir = std::path::PathBuf::from(&workdir);
    std::fs::create_dir_all(&dir).map_err(|e| format!("建不了工作目录：{e}"))?;

    let bytes = base64_decode(&base64)?;
    // 重名就加后缀
    let mut target = dir.join(&safe);
    if target.exists() {
        let stem = std::path::Path::new(&safe).file_stem().map(|s| s.to_string_lossy().to_string()).unwrap_or_default();
        let ext = std::path::Path::new(&safe).extension().map(|s| s.to_string_lossy().to_string());
        for i in 1..1000 {
            let candidate = match &ext {
                Some(e) => dir.join(format!("{stem}-{i}.{e}")),
                None => dir.join(format!("{stem}-{i}")),
            };
            if !candidate.exists() { target = candidate; break; }
        }
    }
    let mut f = std::fs::File::create(&target).map_err(|e| format!("写不进去：{e}"))?;
    f.write_all(&bytes).map_err(|e| format!("写失败：{e}"))?;
    Ok(target.to_string_lossy().to_string())
}

/// 极简 base64 解码（避免为这一个功能引入 crate）。
fn base64_decode(text: &str) -> Result<Vec<u8>, String> {
    let table = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = Vec::with_capacity(text.len() * 3 / 4);
    let mut buf: u32 = 0;
    let mut bits = 0u32;
    for c in text.bytes() {
        if c == b'=' || c == 10u8 || c == 13u8 {
            continue;
        }
        let v = table.iter().position(|&x| x == c)
            .ok_or_else(|| format!("非法 base64 字符：{}", c as char))? as u32;
        buf = (buf << 6) | v;
        bits += 6;
        if bits >= 8 {
            bits -= 8;
            out.push((buf >> bits) as u8);
        }
    }
    Ok(out)
}

// ---------- 交互式会话 ----------

#[tauri::command]
fn session_start(
    app: AppHandle,
    sessions: State<'_, Sessions>,
    config: SessionConfig,
) -> Result<SessionStarted, String> {
    session::start(app, sessions.inner().clone(), config)
}

#[tauri::command]
fn session_send(sessions: State<'_, Sessions>, text: String) -> Result<(), String> {
    session::send(sessions.inner().clone(), text)
}

#[tauri::command]
fn session_stop(sessions: State<'_, Sessions>) -> Result<bool, String> {
    session::stop(sessions.inner().clone())
}

#[tauri::command]
fn session_status(sessions: State<'_, Sessions>) -> Result<Option<SessionStarted>, String> {
    session::status(sessions.inner().clone())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .manage::<Sessions>(Arc::new(Mutex::new(None)))
        .setup(|app| {
            // 首次启动：建好用户数据目录、把引擎复制进去
            if let Err(e) = home::ensure(&app.handle()) {
                eprintln!("[home] 初始化失败：{e}");
            }
            // 窗口关闭时把子进程收掉
            let handle = app.handle().clone();
            if let Some(win) = app.get_webview_window("main") {
                win.on_window_event(move |event| {
                    if let tauri::WindowEvent::Destroyed = event {
                        if let Some(s) = handle.try_state::<Sessions>() {
                            let _ = session::stop(s.inner().clone());
                        }
                    }
                });
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            list_runs,
            read_transcript,
            default_root,
            session_start,
            session_send,
            session_stop,
            session_status,
            delete_run,
            archive_run,
            reveal_run,
            open_path,
            save_attachment,
            skills::skills_list,
            skills::skills_toggle,
            skills::skills_save,
            skills::skills_delete,
            app_home,
            pick_dir
        ])
        .run(tauri::generate_context!())
        .expect("启动失败");
}
