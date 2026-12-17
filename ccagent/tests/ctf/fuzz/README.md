# core 包 fuzz 工具

针对 `cici/core/`（events / llm / kernel / record）的模糊测试。591 行，零依赖，seed 可复现，
支持 delta 最小化与 CI 集成。

## 跑法

```bash
# 在 Cici/ 根目录
python3 cici/fuzz/fuzz_core.py --list                              # 13 个 target
python3 cici/fuzz/fuzz_core.py --seed 42 --rounds 20 --samples 300  # 78000 次
```

有发现退出码 1（可接 CI），无发现 0。

## 13 个 target

```
llm.loose_json           llm.extract_usage       llm.call_parsers
llm.parse_text_calls     llm.openai              kernel.heal
kernel.units             kernel.charge           kernel.result
kernel.estimate_repeat   kernel.run              kernel.resume
record.recorder
```

## 2026-12-09 首跑抓到的问题（v0.8.1 已修）

全部是同一类：**provider 返回畸形数据 → 整个 run 崩在记账或清洗这一步**。

| 位置 | 症状 | 修法 |
|---|---|---|
| `extract_usage` | `int("abc")` / `int("1e9")` 抛 ValueError；`details` 是 str 时 `.get` 抛 | `_usage_int` 容错转换，畸形值记 anomaly |
| `Budget.charge` | 同上 | `_safe_count` 容错 |
| `Result.reasoning_tokens` 等三个属性 | 同上 | 改用 `_safe_count` |
| `sanitize` | `content` 是数组、`tool_calls` 不是 list、`function` 是 str 时崩 | 一律降级成内核认识的形状 |
| `tool_calls_of` | 元素是 None/int 时崩 | 非 dict 跳过 |
| `heal_orphan_tool_calls` / `verify_pairing` | 消息不是 dict、`tool_calls` 元素是 None 时崩 | 逐个 isinstance 检查 |
| `parse_text_calls` | content 是 int/bool/float 时崩 | 非 str 先降级 |

修复后 78000 次（seed 42 / 20 轮 / 300 样本）**0 发现**。

对应回归测试：`tests/core/test_kernel.py::TestMalformedInput`（6 个用例）。

## 设计要点（工具自己的）

1. 分层生成器：usage / message / messages / budget / LLM 脚本，全部 seed 可复现
2. Target 注册：每个 target 生成一个 Case（payload + 不变量检查）
3. 不变量违反或异常 → Finding；对失败输入做 delta 最小化，给出最小复现
4. 严格区分「预期异常」（LLMError、resume 空历史 ValueError）与真实缺陷
5. `--json` 输出机器可读报告
