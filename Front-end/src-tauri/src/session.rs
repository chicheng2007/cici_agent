//! 会话：spawn `python -m cici bridge`，双向 JSONL。
//!
//! 为什么用桥而不是解析 `cici chat` 的终端输出：
//! 终端输出是给人看的，格式会变；桥是稳定协议（每行一个 JSON 事件），
//! 前端不用猜。

use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::{Arc, Mutex};

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Emitter};

/// 一次会话的配置。
#[derive(Debug, Clone, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct SessionConfig {
    /// Cici 项目根（含 cici/ 包与 .env）
    pub cici_root: String,
    /// 干活的工作目录
    pub workdir: String,
    #[serde(default)]
    pub model: Option<String>,
    #[serde(default)]
    pub tag: Option<String>,
    /// 开场白
    #[serde(default)]
    pub task: Option<String>,
    /// python 可执行文件（Windows 上是 python，WSL 里是 python3）
    #[serde(default)]
    pub python: Option<String>,
    /// API key：前端填的，优先于引擎目录下的 .env
    #[serde(default)]
    pub api_key: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct SessionStarted {
    pub run: String,
    pub workspace: String,
    pub model: String,
}

/// 运行中的会话句柄。
pub struct Session {
    child: Child,
    stdin: ChildStdin,
    tag: String,
    workspace: String,
    model: String,
}

/// 会话表：同一时间只允许一个（桌面上就是这个交互模型）。
pub type Sessions = Arc<Mutex<Option<Session>>>;

/// 找随包分发的 cici-engine.exe：装完后它和主 exe 在同一个 resources 目录。
fn find_engine() -> Option<String> {
    let exe = std::env::current_exe().ok()?;
    let dir = exe.parent()?;
    // Tauri 把 resources 放在 exe 同级或 resources/ 下，两种都试
    for candidate in [dir.join("cici-engine.exe"), dir.join("resources").join("cici-engine.exe")] {
        if candidate.is_file() {
            return Some(candidate.to_string_lossy().to_string());
        }
    }
    None
}

/// 自动找可用的 Python：按顺序试，第一个能报版本的就用。
/// 用户一般不用关心这个；设置里留空就走这里。
fn find_python() -> String {
    let candidates: &[&str] = if cfg!(windows) {
        &["python", "python3", "py"]
    } else {
        &["python3", "python"]
    };
    for c in candidates {
        if Command::new(c).arg("--version").output().is_ok() {
            return (*c).to_string();
        }
    }
    candidates[0].to_string()      // 都失败就返回首个，让报错时看到名字
}

/// 启动会话：spawn 桥，起线程读 stdout 逐行 emit。
pub fn start(
    app: AppHandle,
    sessions: Sessions,
    cfg: SessionConfig,
) -> Result<SessionStarted, String> {
    // 先看旧会话是不是还活着：前端重载（Ctrl+R）后 UI 状态会丢，
    // 但 Rust 侧的句柄还在——子进程可能早就退出了，这时应该自动清掉而不是报错。
    {
        let mut guard = sessions.lock().map_err(|e| e.to_string())?;
        if let Some(old) = guard.as_mut() {
            match old.child.try_wait() {
                Ok(Some(status)) => {
                    let _ = writeln!(old.stdin, "{}", serde_json::json!({ "type": "exit" }));
                    *guard = None;
                    eprintln!("[session] 旧会话已退出（{status:?}），自动清理");
                }
                Ok(None) => return Err("已有会话在跑，先点「停止」再开新的".into()),
                Err(e) => {
                    let _ = e;
                    *guard = None;
                }
            }
        }
    }

    let cici_root = PathBuf::from(&cfg.cici_root);
    // 安装包模式下根目录里没有源码包（cici/），但有引擎 exe —— 两种都认
    let has_pkg = cici_root.join("cici").is_dir();
    if !has_pkg {
        let has_engine = cici_root.join("cici-engine.exe").is_file();
        if !has_engine {
            return Err(format!(
                "{} 下既没有 cici/ 包也没有 cici-engine.exe，不像是可用的根目录",
                cfg.cici_root
            ));
        }
    }
    let workdir = PathBuf::from(&cfg.workdir);
    // 不存在就建（默认是 D:/ccWorkspace，首次启动时可能还没有）
    if !workdir.exists() {
        std::fs::create_dir_all(&workdir)
            .map_err(|e| format!("建不了工作目录 {}：{e}", cfg.workdir))?;
    }
    if !workdir.is_dir() {
        return Err(format!("工作目录不是文件夹：{}", cfg.workdir));
    }

    // 优先用随包分发的 cici-engine.exe（自带 Python 解释器，用户机器不用装 Python）；
    // 找不到才退回系统 python。
    let engine_exe = crate::home::find_engine(&PathBuf::from(&cfg.cici_root))
        .map(|p| p.to_string_lossy().to_string())
        .or_else(find_engine);
    // 顺序很重要：**有引擎就一定用引擎**。
    // 用户界面里的「Python 路径」是备用项（老配置里可能还存着 "python"，
    // 那样会跑成 ，在别的机器上必然失败）。
    let python = engine_exe.clone()
        .or_else(|| cfg.python.clone().filter(|p| !p.trim().is_empty()))
        .unwrap_or_else(find_python);
    let model = cfg.model.clone().unwrap_or_else(|| "deepseek-flash".into());
    let tag = cfg.tag.clone().unwrap_or_else(|| {
        format!("desktop-{}", std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_secs())
            .unwrap_or(0))
    });

    let using_engine = engine_exe.is_some();

    // 诊断：主进程的 stderr 前端看不到，写到临时文件
    let _ = std::fs::write(
        std::env::temp_dir().join("cici-session-debug.log"),
        format!(
            "cici_root={}
engine_exe={:?}
python={}
using_engine={}
root_exists={}
engine_exists={}
",
            cfg.cici_root,
            engine_exe,
            python,
            using_engine,
            std::path::Path::new(&cfg.cici_root).is_dir(),
            std::path::Path::new(&cfg.cici_root).join("cici-engine.exe").is_file(),
        ),
    );

    let mut cmd = Command::new(&python);
    // Windows 的 Python 管道默认按 cp936 编解码；不强制 UTF-8 的话，
    // 中文会变成「浣犲ソ」这种（UTF-8 被当 GBK 读）。
    cmd.env("PYTHONUTF8", "1")
        .env("PYTHONIOENCODING", "utf-8");

    // 前端填的 key 优先：通过环境变量传给 bridge，不落盘、不进命令行参数
    if let Some(key) = cfg.api_key.as_ref().filter(|k| !k.trim().is_empty()) {
        cmd.env("CICI_API_KEY", key.trim());
    }

    // engine.exe 自带技能、runs 写在 CICI_ROOT 下；没有 engine 时 CICI_ROOT 由调用方给
    if !cfg.cici_root.trim().is_empty() {
        cmd.env("CICI_ROOT", &cfg.cici_root);
    }

    if using_engine {
        cmd.arg("bridge");
    } else {
        cmd.arg("-m").arg("cici").arg("bridge");
    }
    cmd
        .arg("--workdir").arg(&workdir)
        .arg("--model").arg(&model)
        .arg("--tag").arg(&tag)
        // 不传默认开场白：空字符串会让桥等用户的第一条消息，
        // 否则用户自己再说一句，历史里就有两条重复的。
        .arg("--task").arg(cfg.task.clone().unwrap_or_default())
        .current_dir(&cici_root)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    #[cfg(windows)]
    {
        // 不弹黑窗
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }

    let mut child = cmd.spawn()
        .map_err(|e| format!("起不来 {python}：{e}（设置里可改 python 路径）"))?;

    let stdin = child.stdin.take().ok_or("拿不到 stdin")?;
    let stdout = child.stdout.take().ok_or("拿不到 stdout")?;
    let stderr = child.stderr.take();

    // 读 stdout：逐行 emit 到前端
    let app_out = app.clone();
    std::thread::spawn(move || {
        let reader = BufReader::new(stdout);
        for line in reader.lines().map_while(Result::ok) {
            if line.trim().is_empty() {
                continue;
            }
            let _ = app_out.emit("session:line", &line);
        }
        let _ = app_out.emit("session:eof", ());
    });

    // 读 stderr：当成日志事件，别丢
    if let Some(err) = stderr {
        let app_err = app.clone();
        std::thread::spawn(move || {
            let reader = BufReader::new(err);
            for line in reader.lines().map_while(Result::ok) {
                if !line.trim().is_empty() {
                    let _ = app_err.emit("session:stderr", &line);
                }
            }
        });
    }

    let started = SessionStarted {
        run: tag.clone(),
        workspace: workdir.to_string_lossy().to_string(),
        model: model.clone(),
    };
    *sessions.lock().map_err(|e| e.to_string())? = Some(Session {
        child, stdin,
        tag, workspace: started.workspace.clone(), model,
    });

    Ok(started)
}

/// 发一条用户消息。
pub fn send(sessions: Sessions, text: String) -> Result<(), String> {
    let mut guard = sessions.lock().map_err(|e| e.to_string())?;
    let session = guard.as_mut().ok_or("没有在跑的会话")?;
    let payload = serde_json::json!({ "type": "user", "text": text });
    writeln!(session.stdin, "{payload}").map_err(|e| format!("写入失败：{e}"))?;
    session.stdin.flush().map_err(|e| format!("flush 失败：{e}"))?;
    Ok(())
}

/// 当前会话状态：给前端在挂载时同步用。
pub fn status(sessions: Sessions) -> Result<Option<SessionStarted>, String> {
    let mut guard = sessions.lock().map_err(|e| e.to_string())?;
    let Some(s) = guard.as_mut() else { return Ok(None) };
    match s.child.try_wait() {
        Ok(Some(_)) => {
            *guard = None;
            Ok(None)
        }
        Ok(None) => Ok(Some(SessionStarted {
            run: s.tag.clone(),
            workspace: s.workspace.clone(),
            model: s.model.clone(),
        })),
        Err(_) => {
            *guard = None;
            Ok(None)
        }
    }
}

/// 结束会话：先发 exit，等 2 秒，不退就 kill。
pub fn stop(sessions: Sessions) -> Result<bool, String> {
    let mut guard = sessions.lock().map_err(|e| e.to_string())?;
    let Some(mut session) = guard.take() else {
        return Ok(false);
    };
    let _ = writeln!(session.stdin, "{}", serde_json::json!({ "type": "exit" }));
    let _ = session.stdin.flush();

    for _ in 0..20 {
        match session.child.try_wait() {
            Ok(Some(_)) => return Ok(true),
            Ok(None) => std::thread::sleep(std::time::Duration::from_millis(100)),
            Err(_) => break,
        }
    }
    let _ = session.child.kill();
    Ok(true)
}
