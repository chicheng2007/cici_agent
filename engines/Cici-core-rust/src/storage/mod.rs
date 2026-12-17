//! storage 层：会话记录与落盘（对应 Python cici/storage/）
//!   - record  JSONL 追加记录器（带 seq 水位）
//!   - store   会话存储查询

pub mod record;
pub mod store;
