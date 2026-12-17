# Cici

本地运行的解题 Agent：一个五层 Python 内核 + CTF 解题入口 + 桌面窗口 + Rust 引擎。

## 目录

| 目录 | 是什么 | 版本 |
|---|---|---|
| **`core/`** | **Cici-core：Python 内核**（engine / providers / storage / tools / runtime，277 用例，含 20 个历史版本、20 个补丁、19 份审核报告） | **v1.7.1** |
| `Cici/` | CTF 解题 agent：内核 + 工具 + 驱动 + CLI，带 11 道题目 | v0.9.1 |
| `Front-end/` | 桌面窗口（Tauri v2 + TypeScript），看 `Cici/` 的 run | v0.5.3 |
| `engines/` | Rust 版引擎：`Cici-core-rust`（内核 1.0.0）+ `Cici-cli`（上层 CLI） | 1.0.0 / 0.1.0 |

### core/ —— 最重要

`core/` 是整套东西的根：`Cici-core-v1.7.1/` 当前版本源码 + 测试 + fuzz + 基准，
`history/` 每版一个能直接跑的目录，`patches/` 相邻版本的全量补丁，`docs/` 设计说明与审核。

```bash
cd core/Cici-core-v1.7.1
python3 -m unittest discover -s tests     # 277 用例
python3 -m cici.demo                      # 事件流演示
```

详细：见 [`core/README.md`](core/README.md)、[`core/Cici-core-v1.7.1/KERNEL.md`](core/Cici-core-v1.7.1/KERNEL.md)。

### Cici/ —— CTF 解题 agent

```bash
cd Cici
pip install pyyaml
cp .env.example .env                      # 填 DEEPSEEK_API_KEY 或 QWEN_API_KEY
python3 -m cici run challenges/misc5 --hint A
python3 -m cici chat --workdir /tmp/work  # 交互式
```

命令：`run / chat / batch / compare / report / resume / bench / probe`。见 [`Cici/README.md`](Cici/README.md)。

### Front-end/ —— 桌面窗口

```bash
cd Front-end
npm install
npm run tauri dev        # Windows 侧跑（需要 Rust + WebView2）
```

见 [`Front-end/README.md`](Front-end/README.md)。

### engines/ —— Rust 引擎

```bash
cd engines/Cici-core-rust && cargo build --release
```

`Cici-cli` 通过 `path = "../Cici-core-rust"` 依赖内核。见各自 `README.md`。

---

## 约定

- 版本号唯一来源：`cici/__init__.py` 的 `__version__`（或 `package.json` / `Cargo.toml`）；
- 改代码的固定动作：改代码 → bump 版本 → CHANGELOG 顶部加条目 → 跑测试；
- 每个子项目有自己的 `CHANGELOG.md` / `VERSIONING.md`。

## 构建产物不入库

`__pycache__/`、`node_modules/`、`dist/`、`build/`、`runs/`、`target/`、安装包、`.env` 等
在 `.gitignore` 里，需要时本地重新生成（`npm install`、`cargo build`、PyInstaller 等）。
