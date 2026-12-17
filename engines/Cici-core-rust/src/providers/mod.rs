//! providers 层：LLM 提供方抽象（对应 Python cici/providers/）
//!   - llm      AsyncLlm trait + MockLLM
//!   - registry provider 名称注册表

pub mod llm;
pub mod registry;
