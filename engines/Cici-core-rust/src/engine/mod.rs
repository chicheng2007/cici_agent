//! engine 层：内核循环与不变量（对应 Python cici/engine/ 与 C++ include/cici/engine/）
//!
//! 本层是纯计算核心，无 I/O：
//!   - models    数据契约（Task/Budget/Result/Usage/Message）
//!   - events    事件结构
//!   - ports     可插拔端口（Dispatch / BeforeCall）
//!   - fingerprint  ★指纹缓存（极限优化）
//!   - parsing   工具调用解析
//!   - invariants 不变量校验（零拷贝）
//!   - usage     token/成本计量
//!   - dispatch  工具分发解析
//!   - compress  压缩钩子协议
//!   - kernel    one-shot 主循环

pub mod models;
pub mod events;
pub mod ports;
pub mod fingerprint;
pub mod parsing;
pub mod invariants;
pub mod usage;
pub mod dispatch;
pub mod compress;
pub mod kernel;
