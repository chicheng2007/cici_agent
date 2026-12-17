# Cici

本地运行的 Agent。仓库按项目分目录，每个目录自成一个可读、可跑的工程：

| 目录 | 是什么 | 版本 |
|---|---|---|
| **`core/`** | **Cici-core：Python 内核**（engine / providers / storage / tools / runtime，277 用例；`history/` 20 个历史版本、`patches/` 20 个补丁、`docs/` 设计说明与 19 份审核） | **v1.7.1** |
| `ctf/` | **CTF 版 Cici**（原 Cici）：完整解题 agent —— `cici/`（内核 + 工具 + 驱动 + CLI）+ 11 道题目 + 技能 + 打包脚本 | v0.9.1 |
| `forensics-kit/` | **取证版 Cici 用的工程包**（美亚杯 / 数证杯电子取证赛道）：MCP 工具层（6 profile / 31 工具）+ 四角色提示词 + 答案格式校验器 | — |
| `desktop/` | 桌面窗口（Tauri v2 + TypeScript），通过 `cici bridge` 连 `ctf/` | v0.5.3 |
| `engines/` | Rust 版引擎：`Cici-core-rust`（内核 1.0.0）+ `Cici-cli`（上层 CLI 0.1.0） | 1.0.0 / 0.1.0 |

```
piwork/
├── core/            内核开发（源码 / 历史版本 / 补丁 / 文档）
├── ctf/             CTF 版 Cici（可以直接跑的那一份）
├── forensics-kit/   取证版 Cici 的工具层 + 提示词层
├── desktop/         桌面窗口
└── engines/         Rust 引擎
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
cp .env.example .env                      # 填 CICI_API_KEY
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

## desktop/ —— 桌面窗口

```bash
cd desktop
npm install
npm run tauri dev        # Windows 侧跑（需要 Rust + WebView2）
```

详细：[`desktop/README.md`](desktop/README.md)。

## engines/ —— Rust 引擎

```bash
cd engines/Cici-core-rust && cargo build --release
```

`Cici-cli` 通过 `path = "../Cici-core-rust"` 依赖内核。见各自 `README.md`。

---

## 约定

- 版本号唯一来源：`cici/__init__.py` 的 `__version__`（或 `package.json` / `Cargo.toml`）；
- 改代码的固定动作：改代码 → bump 版本 → CHANGELOG 顶部加条目 → 跑测试；
- 每个子项目有自己的 README。

## 构建产物不入库

`__pycache__/`、`node_modules/`、`dist/`、`build/`、`runs/`、`target/`、安装包、`.env` 等
在 `.gitignore` 里，需要时本地重新生成（`npm install`、`cargo build`、PyInstaller 等）。
