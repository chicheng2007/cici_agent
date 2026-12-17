# 外部分析报告的穷尽测试（373 项）

来源：`future/fix/cici-core-test-suite/分析报告.md`（2026-12-08，外部审核）。
针对旧内核写的，2026-12-09 适配到 `cici.core` 后**全部通过**。

```bash
pip install -r requirements-dev.txt
pytest tests_legacy -q          # 373 项
pytest tests tests_legacy -q    # 590 项（含项目自带的 217 项）
```

## 覆盖范围

| 文件 | 用例 | 范围 |
|---|---|---|
| `test_llm.py` | 109 | loose_json / parse_text_calls（三格式 + 护栏）/ tool_calls_of / extract_usage（四家字段 + clamp）/ sanitize / **OpenAILLM 全部网络路径**（payload、鉴权、extra_body、HTTP 429/500、URLError、超时、JSON 错误） |
| `test_kernel_utils.py` | 111 | Event / Budget（计费、缓存、clamp）/ Result 全部属性 / heal / verify_pairing / units_of / check_rewrite 全场景 / 私有方法 |
| `test_kernel_loop.py` | 51 | 五种退出路径 / 判据优先于预算 / 重试退避 / 计量盲区双重止损 / before_call 全分支 / 事件流顺序 |
| `test_record_resume.py` | 46 | read_events / Recorder / _rebuild / load_messages / load_state / resume 全部校验分支 |
| `test_core.py` | 56 | 冒烟基线 |

## 与自带测试的关系

- `tests/`（217 项，unittest）：项目自己的，覆盖交互式、fuzz 回归
- `tests_legacy/`（373 项，pytest）：外部写的穷尽测试，**覆盖更细**（网络层错误路径、压缩钩子全分支）

两套互补，一起跑 590 项。

## 适配改动（2026-12-09）

1. `from core import` → `from cici.core import`（包名）
2. 移除 P1 的两个 `xfail(strict=True)` 标记——缺陷已在 v0.8.3 修掉，现在是通过状态
3. `conftest.py` 的 `MockLLM` 导入改包名，路径指向项目根
