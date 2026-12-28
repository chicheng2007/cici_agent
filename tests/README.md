# tests — ctf 的测试工具

从 `ctf/` 拆出来的开发 / 测试材料（`ctf/` 只放完整可跑的 agent）。

```
tests/ctf/
├── unit/               626 个用例（unittest）—— 原 ctf/tests
├── legacy/             373 个用例（pytest）—— 原 ctf/tests_legacy（外部分析报告的穷尽测试）
├── fuzz/               fuzz_core.py —— 内核 fuzz（可 seed 复现，14 个 target）
├── scripts/            出题 / 验收 / 版本 / 备份脚本（原 ctf/scripts，26 个）
├── profile/            bench 基线 + 实测数据（原 ctf/profile）
└── mcp_servers.yaml    MCP 示例配置（echo fixture）
```

## 跑测试

```bash
pip install pyyaml pytest

cd ctf
python3 -m unittest discover -s ../tests/ctf/unit    # 626 用例（unit/core 166）
python3 -m pytest ../tests/ctf/legacy -q            # 373 用例

# AgentUI（TUI）：177 用例
cd ../cici_agentui && python3 -m pytest tests -q

# hub 控制台 TUI（cici_agentui/hub_tui）：8 用例
python3 -m pytest cici_agentui/hub_tui/tests -q

# cici_hub（控制面，离线）：40 用例
cd .. && python3 -m pytest cici_hub/tests -q

# Cici-core v2.0.0：277 + 11 subtests
cd ../core/Cici-core-v2.0.0 && PYTHONPATH=. python3 -m pytest tests -q

# Cici Lite：30 条离线用例（无 Textual 时 TUI 用例 skip）
cd ../.. && python3 -m pytest cici_lite/tests -q

# cici_sandbox：42 passed / 6 skipped（Docker 集成用例需本机 Docker 在跑；Windows Python 上 48 passed / 2 skipped）
python3 -m pytest cici_sandbox/tests -q
```

（legacy 那套从仓库根也能跑：`python3 -m pytest tests/ctf/legacy -q`）

## fuzz

```bash
python3 tests/ctf/fuzz/fuzz_core.py --list
python3 tests/ctf/fuzz/fuzz_core.py --seed 42 --rounds 20 --samples 500
```

## scripts 备注

脚本里的 ROOT 都指回 `ctf/`（原 `ctf/scripts` 的路径假设已改成 `parents[3] / "ctf"`）。
`tests/ctf/profile/bench_baseline.json` 是 `cici bench --baseline` 的基线文件。
