//! Provider 注册表（对应 Python providers/registry.py）：按名字登记可用 LLM 提供方。

use std::collections::BTreeMap;

/// 已登记的 provider 元信息
#[derive(Clone, Debug, PartialEq)]
pub struct ProviderInfo {
    pub name: String,
    pub model: String,
    pub streaming: bool,
}

/// 轻量注册表：记录 provider 名称 → 模型。真实 provider 实现 AsyncLlm 后登记于此。
#[derive(Default)]
pub struct Registry {
    entries: BTreeMap<String, ProviderInfo>,
}
impl Registry {
    pub fn new() -> Self { Self::default() }
    pub fn register(&mut self, info: ProviderInfo) {
        self.entries.insert(info.name.clone(), info);
    }
    pub fn get(&self, name: &str) -> Option<&ProviderInfo> { self.entries.get(name) }
    pub fn names(&self) -> Vec<&str> { self.entries.keys().map(|s| s.as_str()).collect() }
    pub fn len(&self) -> usize { self.entries.len() }
}
