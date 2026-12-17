# Cici

本地运行的 CTF 解题 agent。给它一个题目目录，它自己看文件、跑命令、写脚本、拿 flag。

**当前版本 v0.8.0**（内核 core 1.0.0，支持交互式对话）。

---

## 快速开始

```bash
pip install pyyaml
cp .env.example .env            # 填 DEEPSEEK_API_KEY 或 QWEN_API_KEY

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
| `batch` | 扫目录跑所有 challenge |
| `compare` | 对比若干 run 的指标 |
| `report` | 从 transcript 重建 writeup |
| `resume` | 从 checkpoint 断点续跑 |
| `bench` | 回归基准：对比 `profile/bench_baseline.json`，退化三条判据 |
| `probe` | 探测供应商 API（usage 字段 / tool_calls / 跨模型） |

## 题目（11 道）

`challenges/misc1` – `challenges/misc11`。生成脚本在 `scripts/make_misc*.py`。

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

## 架构

```
cici/
  core/       内核：循环、预算、事件、记录、压缩、停滞、脱困、交互
  tools/      工具：exec / read_file / write_file / list_dir / get_hint / PTY 会话
  drivers/    CTF 场景：flag 判据（含 sha256）、system prompt、writeup、脱困策略
  cli/        8 个命令
```

**内核 8 条不变量**（见 `KERNEL.md`）：

1. 历史严格交替：assistant(tool_calls) → tool 结果
2. 预算超限是正常结束（`reason=budget`），不是异常
3. 每条事件都落盘，`transcript.jsonl` 是唯一真相
4. 续跑不重放已完成的工具调用
5. 压缩是投影：`check_rewrite` 校验内容身份，失败退回机械裁剪
6. 判据只看 `run_tail`（模型与工具的产出），注入的提示不算
7. 工具错误不抛异常，返回可读文本
8. `seq` 单调，任何写入都不覆盖历史

**交互式**（v0.8.0 新增）：`Kernel(inbox=..., interactive=True)`
- 每步开始 `_drain_inbox` 收用户插话（干活期间打的字，下一步生效）
- 模型答完不结束，`_await_user` 等下一句
- 用户 /exit → 哨兵 `None` → 收工

---

## 目录

```
Cici/
├── cici/              代码（304K / 6.4k 行）
├── challenges/        11 道题（5.3M）
├── docs/
│   ├── reviews/       23 份外部审核与分析
│   ├── observations/  15 篇实跑观察
│   ├── reports/       每轮报告
│   └── observation-guides/  观察口径
├── profile/           基准与成本实测
├── runs/              历史 run（~27M）
├── scripts/           出题、备份、版本检查、交付验收（27 个）
├── tests/             262 个测试
├── KERNEL.md          内核契约（8 条不变量）
├── TOOLS.md           工具层契约
├── VERSIONING.md      版本约定
└── CHANGELOG.md       每版做了什么
```

---

## 版本

产品版本与内核版本分开：

| core | 含义 | 产品版本 |
|---|---|---|
| `0.x.x` | 单向任务内核 | v0.1.0 – v0.7.20 |
| `1.0.0` | 交互式内核 | **v0.8.0 起** |

改动六步（见 `VERSIONING.md`）：

```bash
# 改代码 → 升 cici/__init__.py 的 __version__ → CHANGELOG 顶部加条目
git add -A && git commit -m "type(scope): subject" && git tag v0.x.y
python3 scripts/check_version.py
bash scripts/backup.sh        # 四层备份
bash scripts/backup_core.sh   # 只备份内核（core 版本自动推断）
```

## 测试

```bash
python3 -m unittest discover -s tests   # 262 个（自带，unittest）
pytest tests_legacy -q                  # 373 个（外部穷尽测试，见 tests_legacy/README.md）
pytest tests tests_legacy -q            # 635 个（全部，约 14 秒）
```

交付验收（起一个真引擎，按桌面端的 JSONL 协议聊两轮）：

```bash
python3 scripts/bridge_e2e.py            # 默认用 dist/cici-engine.exe + deepseek-flash
python3 scripts/bridge_e2e.py --exe ../Front-end/engine/cici-engine.exe
```

判据：`ready → tool_start → assistant → awaiting_input`（停住等下一句）→ 第二轮
`assistant` → `exit` → `finished`，且 `steps >= 2`。从 WSL 起 Windows 引擎时要靠
`WSLENV` 才能把 `CICI_ROOT` 递过去（脚本已处理）。

## 相关项目

- `../Normal Cici/` —— 通用任务 agent（同一内核，换驱动）
- `../Front-end/` —— 桌面窗口（Tauri + TS，看两个引擎的 run）
