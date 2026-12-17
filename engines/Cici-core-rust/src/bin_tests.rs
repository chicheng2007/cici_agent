//! 等价性 + 单元测试
use cici_rust::*;
use cici_rust::engine::invariants::{units_of, units_ranges, check_rewrite_plain, verify_pairing, heal_orphan_tool_calls};
use cici_rust::engine::fingerprint::FingerprintCache;
use cici_rust::engine::parsing::tool_calls_of;
use cici_rust::providers::llm::{call, answer};
use serde_json::{json, Value};
use std::sync::atomic::{AtomicUsize, Ordering};

static PASSED: AtomicUsize = AtomicUsize::new(0);
static FAILED: AtomicUsize = AtomicUsize::new(0);
fn ok(cond: bool, name: &str) {
    if cond { PASSED.fetch_add(1, Ordering::Relaxed); println!("  ok  - {}", name); }
    else { FAILED.fetch_add(1, Ordering::Relaxed); println!("FAIL  - {}", name); }
}
fn dispatch(_n: &str, a: &Value) -> String {
    a.get("text").and_then(|v| v.as_str()).unwrap_or("").to_string()
}

fn main() {
    println!("=== Cici Rust 极限引擎 · 等价性测试 ===\n");

    // --- units_of 语义 ---
    let hist = vec![
        json!({"role":"system","content":"s"}),
        json!({"role":"user","content":"q"}),
        json!({"role":"assistant","content":null,"tool_calls":[
            {"id":"c0","type":"function","function":{"name":"echo","arguments":"{}"}},
            {"id":"c1","type":"function","function":{"name":"echo","arguments":"{}"}}
        ]}),
        json!({"role":"tool","tool_call_id":"c0","name":"echo","content":"r0"}),
        json!({"role":"tool","tool_call_id":"c1","name":"echo","content":"r1"}),
        json!({"role":"assistant","content":"final"}),
    ];
    let units = units_of(&hist);
    ok(units.len() == 4, "units_of: 4 单元");
    ok(units[2].len() == 3, "units_of: assistant+2tool 合并一单元");
    let ranges = units_ranges(&hist);
    ok(ranges.len() == units.len(), "units_ranges 与 units_of 数量一致");

    // --- check_rewrite 语义 ---
    ok(check_rewrite_plain(&hist, &hist, 0).1 == "noop", "check_rewrite: 完全相同 → noop");
    let pruned = vec![hist[0].clone(), hist[1].clone(), hist[5].clone()];
    let (acc, how) = check_rewrite_plain(&hist, &pruned, 0);
    ok(acc && how == "prune", &format!("check_rewrite: 删整单元 → prune (got {})", how));
    let mut appended = hist.clone();
    appended.push(json!({"role":"user","content":"新消息"}));
    let (acc, how) = check_rewrite_plain(&hist, &appended, 0);
    ok(acc && how == "append", &format!("check_rewrite: 末尾追加 → append (got {})", how));
    let modified = vec![hist[0].clone(), json!({"role":"user","content":"被改"}), hist[2].clone(), hist[3].clone(), hist[4].clone(), hist[5].clone()];
    let (acc, _) = check_rewrite_plain(&hist, &modified, 0);
    ok(!acc, "check_rewrite: 原地改字节 → 拒绝");

    // --- verify_pairing / heal ---
    ok(verify_pairing(&hist).is_none(), "verify_pairing: 配对完整");
    let orphan = vec![hist[0].clone(), hist[1].clone(), hist[2].clone()];
    ok(verify_pairing(&orphan).is_some(), "verify_pairing: 孤儿 tool_call 报错");
    ok(heal_orphan_tool_calls(&orphan).len() == 2, "heal_orphan: 补 2 条");

    // --- 指纹缓存 ---
    let mut c = FingerprintCache::new();
    let m = json!({"b":1,"a":2});
    let _ = c.get(&m); let _ = c.get(&m); let _ = c.get(&m);
    let (h, miss) = c.stats();
    ok(miss == 1 && h == 2, &format!("指纹缓存: 1 miss + 2 hit (got {}h/{}m)", h, miss));

    // --- parsing ---
    let mc = call("echo", json!({"text":"hi"}), "c1");
    let calls = tool_calls_of(&mc, None);
    ok(calls.len() == 1 && calls[0].name == "echo", "tool_calls_of: 正规调用");

    // --- Kernel 端到端（同步 runtime）---
    let rt = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
    rt.block_on(async {
        let script = vec![call("echo", json!({"text":"v0"}), "c0"), answer("done")];
        let llm = MockLLM::new(script);
        let mut k = Kernel::new(&llm, &dispatch, &[]);
        let task = Task::new("x").with_budget(Budget{steps:5,..Budget::default()});
        let r = k.run(&task).await;
        ok(r.reason == "answer", &format!("Kernel: reason=answer (got {})", r.reason));
        ok(r.steps == 2, &format!("Kernel: 2 步 (got {})", r.steps));
        ok(r.answer.as_deref() == Some("done"), "Kernel: answer=done");
        ok(r.usage.total_tokens() == 40, &format!("Kernel: usage 累计 2 步=40 (got {})", r.usage.total_tokens()));

        // success 判据
        let llm2 = MockLLM::new(vec![call("echo", json!({"text":"ok"}), "c0"), answer("x")]);
        let mut k2 = Kernel::new(&llm2, &dispatch, &[]);
        let task2 = Task::new("y").with_budget(Budget{steps:5,..Budget::default()})
            .succeed_when(|m| m.iter().any(|x| x.get("content").and_then(|v|v.as_str())==Some("ok")));
        let r2 = k2.run(&task2).await;
        ok(r2.reason == "success", &format!("Kernel: success 判据 (got {})", r2.reason));
    });

    // --- 并发调度 ---
    let rt2 = tokio::runtime::Builder::new_multi_thread().worker_threads(4).enable_all().build().unwrap();
    rt2.block_on(async {
        let llm = MockLLM::new(vec![]); // 空脚本 → 直接返回 "done"
        let tasks: Vec<Task> = (0..8).map(|_| Task::new("x").with_budget(Budget{steps:1,..Budget::default()})).collect();
        let results = run_many_concurrent(&llm, &dispatch, &[], tasks).await;
        ok(results.len() == 8 && results.iter().all(|r| r.ok()), "并发: 8 任务全部成功");
    });

    let p = PASSED.load(Ordering::Relaxed);
    let f = FAILED.load(Ordering::Relaxed);
    println!("\n=== 结果: {} passed, {} failed ===", p, f);
    if f > 0 { std::process::exit(1); }
}
