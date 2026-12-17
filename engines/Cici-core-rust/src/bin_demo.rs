//! Demo：展示极限引擎一次完整执行
use cici_rust::*;
use cici_rust::providers::llm::{call, answer};
use serde_json::{json, Value};

fn dispatch(name: &str, args: &Value) -> String {
    match name {
        "echo" => args.get("text").and_then(|v| v.as_str()).unwrap_or("").to_string(),
        "add" => {
            let a = args.get("a").and_then(|v| v.as_i64()).unwrap_or(0);
            let b = args.get("b").and_then(|v| v.as_i64()).unwrap_or(0);
            (a + b).to_string()
        }
        _ => format!("unknown tool: {}", name),
    }
}

fn main() {
    let rt = tokio::runtime::Builder::new_multi_thread().worker_threads(4).enable_all().build().unwrap();
    rt.block_on(async {
        let script = vec![
            call("echo", json!({"text":"你好"}), "c0"),
            call("add", json!({"a":3,"b":4}), "c1"),
            answer("任务完成：问候已回，3+4=7"),
        ];
        let llm = MockLLM::new(script);
        let tools = vec![
            json!({"type":"function","function":{"name":"echo"}}),
            json!({"type":"function","function":{"name":"add"}}),
        ];
        let task = Task::new("请问候并计算 3+4")
            .with_budget(Budget{steps:6,..Budget::default()})
            .with_system("你是一个助手");
        let mut k = Kernel::new(&llm, &dispatch, &tools);
        let r = k.run(&task).await;

        println!("=== Cici Rust 极限引擎 Demo ===\n");
        println!("reason : {}", r.reason);
        println!("steps  : {}", r.steps);
        println!("answer : {}", r.answer.unwrap_or_default());
        println!("tokens : {}", r.usage.total_tokens());
        println!("\n--- 消息序列 ---");
        for (i, m) in r.messages.iter().enumerate() {
            let role = m.get("role").and_then(|v| v.as_str()).unwrap_or("?");
            let content = m.get("content").and_then(|v| v.as_str()).unwrap_or("");
            let tc = if m.get("tool_calls").is_some() { " [tool_calls]" } else { "" };
            println!("  {}. {}{} {}", i + 1, role, tc, content);
        }
    });
}
