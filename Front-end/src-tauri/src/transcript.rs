//! 增量读 transcript.jsonl：按字节偏移，只返回完整的行。
//!
//! 为什么不用 `tail -f`：我们要把内容送进前端逐行渲染，
//! 自己管偏移量才能保证「不重不漏」，且写入中的半行要留到下次。

use std::fs::File;
use std::io::{Read, Seek, SeekFrom};
use std::path::Path;

use serde::Serialize;

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ReadTranscriptResult {
    /// 新增的完整行（不含换行符）
    pub lines: Vec<String>,
    /// 下次调用传这个偏移
    pub next_bytes: u64,
    /// 是否已读到文件末尾
    pub eof: bool,
}

/// 一次最多返回这么多字节，避免巨长 transcript 卡住 IPC。
const MAX_CHUNK: u64 = 512 * 1024;

pub fn read_from(path: &Path, from_bytes: u64) -> Result<ReadTranscriptResult, String> {
    let mut file = File::open(path).map_err(|e| format!("打开失败 {}：{e}", path.display()))?;
    let total = file
        .metadata()
        .map_err(|e| format!("取不到大小：{e}"))?
        .len();

    if from_bytes >= total {
        return Ok(ReadTranscriptResult { lines: Vec::new(), next_bytes: total, eof: true });
    }

    file.seek(SeekFrom::Start(from_bytes))
        .map_err(|e| format!("seek 失败：{e}"))?;

    let want = std::cmp::min(total - from_bytes, MAX_CHUNK);
    let mut buf = vec![0u8; want as usize];
    let mut read = 0usize;
    while read < buf.len() {
        match file.read(&mut buf[read..]) {
            Ok(0) => break,
            Ok(n) => read += n,
            Err(e) => return Err(format!("读失败：{e}")),
        }
    }
    buf.truncate(read);

    // 只取完整的行：最后一个 \n 之后的内容可能是写入中的半行
    let text = String::from_utf8_lossy(&buf);
    let last_newline = text.rfind('\n');

    let (complete, consumed) = match last_newline {
        Some(idx) => (&text[..idx], idx + 1),
        None => ("", 0),
    };

    let lines: Vec<String> = complete
        .lines()
        .filter(|l| !l.trim().is_empty())
        .map(str::to_string)
        .collect();

    let next_bytes = from_bytes + consumed as u64;
    let eof = next_bytes >= total;

    Ok(ReadTranscriptResult { lines, next_bytes, eof })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;

    fn temp_file(content: &str) -> std::path::PathBuf {
        let mut p = std::env::temp_dir();
        p.push(format!("cici-test-{}.jsonl", uuid_like()));
        let mut f = File::create(&p).unwrap();
        f.write_all(content.as_bytes()).unwrap();
        p
    }

    fn uuid_like() -> u128 {
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos()
    }

    #[test]
    fn reads_complete_lines_only() {
        let p = temp_file("{\"a\":1}\n{\"b\":2}\n{\"c\":3"); // 最后一行没有换行
        let r = read_from(&p, 0).unwrap();
        assert_eq!(r.lines.len(), 2);
        assert_eq!(r.lines[0], "{\"a\":1}");
        // 半行不消费，偏移停在第二个换行之后
        assert_eq!(r.next_bytes, 16);
        assert!(!r.eof);
        std::fs::remove_file(p).ok();
    }

    #[test]
    fn incremental_read_continues() {
        let p = temp_file("{\"a\":1}\n");
        let r1 = read_from(&p, 0).unwrap();
        assert_eq!(r1.lines.len(), 1);
        assert!(r1.eof);

        let r2 = read_from(&p, r1.next_bytes).unwrap();
        assert!(r2.lines.is_empty());
        assert_eq!(r2.next_bytes, r1.next_bytes);
        std::fs::remove_file(p).ok();
    }

    #[test]
    fn missing_file_is_an_error() {
        let r = read_from(Path::new("/definitely/not/here.jsonl"), 0);
        assert!(r.is_err());
    }
}
