//! 极限性能基准
use cici_rust::*;
use cici_rust::engine::invariants::{check_rewrite_plain, units_of, units_ranges};
use cici_rust::engine::fingerprint::FingerprintCache;
use cici_rust::providers::llm::{call, answer, AsyncLlm};
use cici_rust::engine::models::Messages;
use async_trait::async_trait;
use serde_json::{json, Value};

/// 每步都发 tool_call 的 LLM，强制跑满 steps 步（用于精确测 I/O 延迟）
struct LoopLLM { latency_ms: u64 }
#[async_trait]
impl AsyncLlm for LoopLLM {
    async fn chat(&self, _m: &Messages, _t: &[Value]) -> std::result::Result<Value, String> {
        tokio::time::sleep(std::time::Duration::from_millis(self.latency_ms)).await;
        Ok(call("echo", json!({"text":"x"}), "c0"))
    }
}
use std::time::Instant;

fn best_of<F: FnMut()>(mut f: F, rep: usize) -> f64 {
    let mut b = f64::MAX;
    for _ in 0..rep { let t = Instant::now(); f(); let d = t.elapsed().as_secs_f64()*1000.0; if d<b {b=d;} }
    b
}
fn dispatch(_n: &str, a: &Value) -> String { a.get("text").and_then(|v|v.as_str()).unwrap_or("").to_string() }

fn make_hist(n: usize) -> Vec<Value> {
    let mut m = vec![json!({"role":"system","content":"s"}), json!({"role":"user","content":"题"})];
    for i in 0..n {
        let cid = format!("c{}", i);
        m.push(json!({"role":"assistant","content":null,"tool_calls":[{"id":cid,"type":"function","function":{"name":"echo","arguments":"{}"}}]}));
        m.push(json!({"role":"tool","tool_call_id":cid,"name":"echo","content":format!("结果 {} ",i)+&"x".repeat(200)}));
    }
    m
}

fn main() {
    let hist = make_hist(200);
    let rep = 5;
    println!("=== Cici Rust 极限引擎基准 (best_of_{}) ===\n", rep);

    // units_of（兼容 API，深拷贝）
    let t = best_of(|| { for _ in 0..200 { let _ = units_of(&hist); } }, rep);
    println!("units_of        ×200  : {:8.3} ms", t);

    // units_ranges（零拷贝）
    let t = best_of(|| { for _ in 0..2000 { let _ = units_ranges(&hist); } }, rep);
    println!("units_ranges    ×2000 : {:8.3} ms", t);

    // check_rewrite（无缓存）
    let appended = vec![hist[0].clone(), hist[1].clone(), json!({"role":"system","content":"[摘要]"})];
    let t = best_of(|| { for _ in 0..200 { let _ = check_rewrite_plain(&hist, &appended, 0); } }, rep);
    println!("check_rewrite   ×200  : {:8.3} ms", t);

    // check_rewrite（指纹缓存复用）
    let t = best_of(|| {
        let mut c = FingerprintCache::new();
        // 预热历史指纹
        for u in units_ranges(&hist) { let _ = c.get(&json!(hist[u.start..u.end].to_vec())); }
        for _ in 0..200 { let _ = cici_rust::engine::invariants::check_rewrite(&hist, &appended, 0, &mut c); }
    }, rep);
    println!("check_rewrite   ×200 (缓存预热): {:8.3} ms", t);

    // 指纹缓存 intern
    let t = best_of(|| { let mut c = FingerprintCache::new(); let _ = c.intern_all(&hist); }, rep);
    println!("fingerprint intern ×1 : {:8.3} ms", t);

    // 端到端单次 Kernel.run
    let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
    let t = best_of(|| {
        rt.block_on(async {
            let script: Vec<Value> = (0..20).map(|i| call("echo", json!({"text":format!("v{}",i)}), format!("c{}",i))).chain(std::iter::once(answer("done"))).collect();
            let llm = MockLLM::new(script);
            let mut k = Kernel::new(&llm, &dispatch, &[]);
            let task = Task::new("x").with_budget(Budget{steps:25,..Budget::default()});
            let _ = k.run(&task).await;
        })
    }, rep);
    println!("Kernel.run      ×1(20步): {:8.3} ms", t);

    // 并发：8 任务 × 10ms 延迟
    let rt2 = tokio::runtime::Builder::new_multi_thread().worker_threads(4).enable_all().build().unwrap();
    // 串行基线
    let t_serial = best_of(|| {
        rt2.block_on(async {
            for _ in 0..8 {
                let llm = MockLLM::new(vec![answer("done")]).with_latency(10);
                let mut k = Kernel::new(&llm, &dispatch, &[]);
                let _ = k.run(&Task::new("x").with_budget(Budget{steps:1,..Budget::default()})).await;
            }
        })
    }, 3);
    // 并发
    let t_conc = best_of(|| {
        rt2.block_on(async {
            let llm = MockLLM::new(vec![]).with_latency(10);
            let tasks: Vec<Task> = (0..8).map(|_| Task::new("x").with_budget(Budget{steps:1,..Budget::default()})).collect();
            let _ = run_many_concurrent(&llm, &dispatch, &[], tasks).await;
        })
    }, 3);
    println!("并发8任务×10ms 串行   : {:8.3} ms", t_serial);
    println!("并发8任务×10ms 并发   : {:8.3} ms  ({:.2}×)", t_conc, t_serial/t_conc);

    // 对等场景：8 任务 × 20 步 × 10ms（对标 Python asyncio）
    let t_py_eq = best_of(|| {
        rt2.block_on(async {
            let llm = LoopLLM { latency_ms: 10 };
            let tasks: Vec<Task> = (0..8).map(|_| Task::new("x").with_budget(Budget{steps:20,..Budget::default()})).collect();
            let _ = run_many_concurrent(&llm, &dispatch, &[], tasks).await;
        })
    }, 3);
    println!("并发8任务×20步×10ms   : {:8.3} ms", t_py_eq);

    // 单任务串行基线：20 步 ×10ms = 200ms
    let t_one = best_of(|| {
        rt2.block_on(async {
            let llm = LoopLLM { latency_ms: 10 };
            let mut k = Kernel::new(&llm, &dispatch, &[]);
            let _ = k.run(&Task::new("x").with_budget(Budget{steps:20,..Budget::default()})).await;
        })
    }, 3);
    println!("单任务×20步×10ms      : {:8.3} ms", t_one);
}
