//! tools 层：工具定义与注册（对应 Python cici/tools/）
//!   - tool     工具规格（schema）
//!   - registry 工具注册表（生成 LLM tools 数组）
//!   - output   工具输出归一化

pub mod tool;
pub mod registry;
pub mod output;
