# Cici

> 本目录即仓库根（2026-12-17 起 `.git` 也在此），下文所有路径以本目录为基准。

本地运行的 Agent。按项目分目录，全 Python：

| 目录 | 是什么 | 版本 |
|---|---|---|
| **`core/`** | **Cici-core：Python 内核**（engine / providers / storage / tools / runtime，277 用例；`history/` 20 个历史版本、`patches/` 20 个补丁、`docs/` 设计说明与 19 份审核） | **v1.7.1** |
| `ctf/` | **CTF 版 Cici**：完整解题 agent —— `cici/`（内核 + 工具 + 驱动 + CLI）+ 14 道题（11 misc + web1 + 2 crypto）+ 技能 + MCP 接线 | **v0.17.1** |
| `forensics-kit/` | **取证版 Cici 用的工程包**（美亚杯 / 数证杯电子取证赛道）：MCP 工具层（6 profile / 31 工具）+ 四角色提示词 + 答案格式校验器 | — |
| `cici_agentui/` | **通用终端聊天前端**（Textual，淡蓝×淡紫）：protocol / Backend 接口 / 适配器（demo、通用 JSONL、cici bridge）/ app / widgets | v0.3.1 |
| `tests/` | **ctf 的测试工具**：302 unittest + 373 pytest + fuzz + 出题/验收脚本 + bench 基线 | — |
| `docs/` | **工程文档**：CTF 版 Cici 的 KERNEL / TOOLS / CLI / CHANGELOG / 观察 / 报告 / 审核 | — |

```
.
├── core/            内核开发（源码 / 历史版本 / 补丁 / 文档）
├── ctf/             CTF 版 Cici（完整 agent，可直接跑）
├── forensics-kit/   取证版 Cici 的工具层 + 提示词层
├── cici_agentui/    通用终端聊天前端（Textual）
├── scripts/         一键准备 / 启动 TUI（setup.ps1 / start-tui.ps1 / setup.sh）
├── tests/           ctf 的测试工具
├── docs/            工程文档
└── CHANGELOG.md     三条版本线的全版本索引
```

## 一键准备（可选）

Windows（PowerShell）：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1            # .venv + 依赖 + ctf\.env
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -Test      # 再跑全部测试
powershell -ExecutionPolicy Bypass -File scripts\start-tui.ps1        # 起 TUI（工作区默认 %USERPROFILE%\cici-workspace）
```

Linux / WSL：

```bash
bash scripts/setup.sh --test
```

---

## core/ —— 内核（最重要）

```bash
cd core/Cici-core-v1.7.1
python3 -m unittest discover -s tests     # 277 用例
python3 -m cici.demo                      # 事件流演示
```

详细：[`core/README.md`](core/README.md)、[`core/Cici-core-v1.7.1/KERNEL.md`](core/Cici-core-v1.7.1/KERNEL.md)。

## ctf/ —— CTF 版 Cici

```bash
cd ctf
pip install -r requirements.txt
cp .env.example .env                      # 填 DEEPSEEK_API_KEY（或 QWEN_API_KEY），见 ctf/README.md「API key 设置」
python3 -m cici run challenges/misc5 --hint A
python3 -m cici chat --workdir /tmp/work  # 交互式
```

命令：`run / chat / bridge / batch / compare / report / resume / bench / probe`。
详细：[`ctf/README.md`](ctf/README.md)。

## forensics-kit/ —— 取证版 Cici 的工程包

```bash
cd forensics-kit
python3 scripts/selftest.py               # 自检（不需要装取证工具）
python3 scripts/validate_submit.py data/submit.jsonl
```

工具层（`tools/forensics_mcp.py`，MCP server，6 profile / 31 工具）+ 提示词层（`prompts/` 四个角色）
+ 校验层（`scripts/validate_submit.py`）。接入方式见 [`forensics-kit/README.md`](forensics-kit/README.md)。

## cici_agentui/ —— 通用终端聊天前端

```bash
cd cici_agentui
pip install -r requirements.txt
python3 -m agentui --demo                       # 内置演示适配器
# 接 cici bridge（--cwd 指向 ctf/ 以便 import cici）
python3 -m agentui --adapter cici --cwd ../ctf \
  --backend "python -m cici bridge --workdir ./work --model deepseek-flash"
```

Textual TUI（淡蓝 × 淡紫）。核心只认 protocol 规范化事件，后端经适配器接入
（`demo` / 通用 `jsonl` / `cici bridge`）。详细：[`cici_agentui/README.md`](cici_agentui/README.md)。

## tests/ —— ctf 的测试工具

```bash
pip install pytest
cd ctf
python3 -m unittest discover -s ../tests/ctf/unit    # 302 用例
python3 -m pytest ../tests/ctf/legacy -q            # 373 用例
```

含 fuzz（`tests/ctf/fuzz/`）、出题/验收/版本脚本（`tests/ctf/scripts/`）、bench 基线（`tests/ctf/profile/`）。
详细：[`tests/README.md`](tests/README.md)。

## docs/ —— 工程文档

CTF 版 Cici 的 `KERNEL.md` / `TOOLS.md` / `CLI.md` / `VERSIONING.md` / `CHANGELOG.md` / `PLAN.md` / `REPORT.md`
以及 `observations/`、`reports/`、`reviews/`、`observation-guides/`。见 [`docs/README.md`](docs/README.md)。

---

## 构建产物不入库

`__pycache__/`、`dist/`、`build/`、`runs/`、安装包、`.env` 等在 `.gitignore` 里，
需要时本地重新生成（PyInstaller 等）。

---

## License

[MIT](LICENSE) © 2026 chicheng2007

