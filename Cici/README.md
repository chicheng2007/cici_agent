# Cici

本地运行的 CTF 解题 agent。给它一个题目目录，它自己看文件、跑命令、写脚本、拿 flag。

**当前版本 v0.9.1**（内核 core 1.0.0，支持交互式对话）。

---

## 快速开始

```bash
pip install -r requirements.txt
cp .env.example .env            # 填 CICI_API_KEY（或 DEEPSEEK_API_KEY / QWEN_API_KEY …）

# 一次性任务：跑到判据满足或预算耗尽
python3 -m cici run challenges/misc5 --hint A

# 交互式对话：模型答完等你下一句
python3 -m cici chat --workdir /tmp/work
```

---

## 命令

| 命令 | 作用 |
|---|---|
| `run` | 跑一个 challenge（A/B/C 三档 hint、`--model`、`--repeats`、`--no-escape`、`--stagnation`） |
| `chat` | 交互式对话（模型答完停下，等你说下一句；`/exit` 结束） |
| `bridge` | JSONL over stdio —— 桌面窗口（`../Front-end/`）用的桥 |
| `batch` | 扫目录跑所有 challenge |
| `compare` | 对比若干 run 的指标 |
| `report` | 从 transcript 重建 writeup |
| `resume` | 从 checkpoint 断点续跑 |
| `bench` | 回归基准：对比基线（`--baseline` 指定；默认 `profile/bench_baseline.json`） |
| `probe` | 探测供应商 API（usage 字段 / tool_calls / 跨模型） |

---

## 目录

```
Cici/
├── cici/                    agent 本体（40 个 .py）
│   ├── core/                内核：循环、预算、事件、记录、压缩、停滞、脱困、交互
│   ├── tools/               工具：exec / read_file / write_file / list_dir / get_hint / PTY 会话
│   ├── drivers/             CTF 驱动：flag 判据（含 sha256）、system prompt、writeup、脱困策略
│   └── cli/                 9 个命令
├── challenges/              11 道示例题（misc1 – misc11，含 challenge.yaml）
├── skills/                  技能（markdown，agent 自己判断用不用）
├── engine_entry.py          PyInstaller 入口
├── cici-engine.spec         打包配置
├── build_engine.ps1         一键打包（Windows）
├── .env.example             供应商 / 模型 / key 配置样本
└── requirements.txt
```

---

## 题目（11 道）

`challenges/misc1` – `challenges/misc11`。每道题一个目录：
`challenge.yaml`（题干 / 提示 / flag 判据）+ `README.md` + 附件。

| 题 | 类型 | 要点 |
|---|---|---|
| misc1–4 | misc 入门 | base64 / zip / PNG / 编码链 |
| misc5 | 非标准 PNG | chunk 顺序打乱 |
| misc6 | LSB | 位平面 |
| misc7 | 私有协议 | 自定义帧格式 |
| misc8 | 组合链 | 多层嵌套 |
| misc9 | 容器 + 陷阱 | 假 flag 明文可见，真 flag 分两半（XOR + AES） |
| misc10 | stripped ELF | `objdump -d -M intel` + `.rodata` 反算 |
| misc11 | ret2win | 栈溢出，需要 PTY 会话工具 |

---

## 打包成单文件 exe（桌面窗口用）

```powershell
powershell -ExecutionPolicy Bypass -File build_engine.ps1     # → dist\cici-engine.exe
```

等价于 `pyinstaller --onefile --name cici-engine --add-data "skills;skills" --hidden-import yaml engine_entry.py`
（见 `cici-engine.spec`）。打出来的 `cici-engine.exe` 放进 `../Front-end/engine/` 即可被桌面窗口加载。

---

## 相关项目

- `../Front-end/` —— 桌面窗口（Tauri + TS），通过 `cici bridge` 和本 agent 对话
- `../core/` —— Python 内核（v1.7.1）完整版：源码 + 历史版本 + 补丁 + 文档
- `../engines/` —— Rust 版引擎（Cici-core-rust + Cici-cli）
