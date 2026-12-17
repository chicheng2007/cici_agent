//! 工具注册表（对应 Python tools/builtin.py 的注册逻辑）：
//! 集中登记工具规格，一键生成传给 LLM 的 tools 数组。

use crate::engine::ports::Dispatch;
use crate::tools::tool::ToolSpec;
use serde_json::Value;
use std::collections::BTreeMap;

/// 工具注册表：名字 → (规格, 分发器)
/// 用 BTreeMap 保证 tools 数组顺序稳定（等价 Python dict 插入序在指纹里排序）
pub struct ToolRegistry {
    specs: BTreeMap<String, ToolSpec>,
}
impl ToolRegistry {
    pub fn new() -> Self { Self { specs: BTreeMap::new() } }
    pub fn register(&mut self, spec: ToolSpec) { self.specs.insert(spec.name.clone(), spec); }
    pub fn get(&self, name: &str) -> Option<&ToolSpec> { self.specs.get(name) }
    pub fn names(&self) -> Vec<&str> { self.specs.keys().map(|s| s.as_str()).collect() }

    /// 生成 LLM 可识别的 tools 数组
    pub fn as_tools(&self) -> Vec<Value> {
        self.specs.values().map(|s| s.to_openai()).collect()
    }

    /// 把注册表包装成一个 Dispatch 实现（按名字转发到闭包）
    pub fn dispatcher<F>(&self, f: F) -> RegistryDispatch<F>
    where F: Fn(&str, &Value) -> String + Send + Sync {
        RegistryDispatch { names: self.names().into_iter().map(String::from).collect(), f }
    }
}

/// 由注册表生成的分发器：只接受已注册的工具名
pub struct RegistryDispatch<F> {
    names: Vec<String>,
    f: F,
}
impl<F: Fn(&str, &Value) -> String + Send + Sync> Dispatch for RegistryDispatch<F> {
    fn dispatch(&self, name: &str, args: &Value) -> String {
        if self.names.iter().any(|n| n == name) { (self.f)(name, args) }
        else { format!("unknown tool: {}", name) }
    }
}
