//! JSONL 追加记录器（对应 Python storage/record.py + journal.py）：
//! 每次 execute 落一行 JSON，带自增 seq；支持从文件恢复 seq 水位。

use serde_json::{json, Value};
use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::Path;

#[derive(Debug)]
pub enum RecordError {
    Io(std::io::Error),
    Json(serde_json::Error),
}
impl From<std::io::Error> for RecordError { fn from(e: std::io::Error) -> Self { RecordError::Io(e) } }
impl From<serde_json::Error> for RecordError { fn from(e: serde_json::Error) -> Self { RecordError::Json(e) } }

pub struct Recorder {
    path: std::path::PathBuf,
    seq: u64,
}
impl Recorder {
    pub fn open<P: AsRef<Path>>(path: P) -> Result<Self, RecordError> {
        let path = path.as_ref().to_path_buf();
        let seq = Self::max_seq(&path)?;
        Ok(Recorder { path, seq })
    }

    /// 追加一条记录，返回分配的 seq
    pub fn append(&mut self, kind: &str, step: usize, data: &Value) -> Result<u64, RecordError> {
        self.seq += 1;
        let line = json!({
            "seq": self.seq, "kind": kind, "step": step, "data": data
        });
        let mut f = OpenOptions::new().create(true).append(true).open(&self.path)?;
        writeln!(f, "{}", line.to_string())?;
        Ok(self.seq)
    }

    pub fn seq(&self) -> u64 { self.seq }

    /// 从文件扫描已有记录的最大 seq（恢复水位）
    fn max_seq(path: &Path) -> Result<u64, RecordError> {
        if !path.exists() { return Ok(0); }
        let content = fs::read_to_string(path)?;
        let mut max = 0u64;
        for line in content.lines() {
            if line.trim().is_empty() { continue; }
            if let Ok(v) = serde_json::from_str::<Value>(line) {
                if let Some(s) = v.get("seq").and_then(|x| x.as_u64()) {
                    if s > max { max = s; }
                }
            }
        }
        Ok(max)
    }
}
