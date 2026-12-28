# Cici Sandbox

**当前版本 v0.3.0** · [架构](docs/ARCHITECTURE.md) · [隔离与资源限制](docs/SECURITY.md) · [变更日志](CHANGELOG.md) · [返回仓库](../README.md)

独立的通用任务执行器。一次调用启动一个 Linux 容器，运行 Shell 命令或 Python 脚本，返回退出状态、文本输出和指定文件。它不导入 Cici，不读取模型配置，不接管 Agent 或 AgentUI 的工具调用。

## 快速开始

**精简安装默认不含本目录**：`--with cici_sandbox`（Windows `-With cici_sandbox`；交互菜单 `[3]`）或 `git sparse-checkout add cici_sandbox`。

需要 Python ≥ 3.10 和 Docker Engine，Windows 可使用 Docker Desktop 的 Linux 容器模式。宿主 Python 只用标准库。以下命令都在**仓库根目录**执行；Linux / WSL 可将 `python` 换为 `python3`。

```bash
python -m cici_sandbox build
python -m cici_sandbox run --command "echo hello > result.txt" --export result.txt
```

**从旧版本升级必须重新执行 `python -m cici_sandbox build`。** 新入口固定为 `/sandbox/v3/worker.py`，旧镜像不能代替新镜像。请使用本项目构建的可信镜像；命令使用 Docker 的 `default` 上下文。首次构建可能需要下载 `python:3.12-slim`。任务运行使用本地镜像，不联网。成功后查看 JSON 中的 `exports`，实际文件位于 `cici_sandbox/output/<run_id>/result.txt`。不传 `--export` 时，仅返回文本和状态，不创建结果目录。

### 执行 Python 文件

将下面的脚本保存为 `cici_sandbox/input/summary.py`：

```python
from pathlib import Path

rows = Path('data.txt').read_text(encoding='utf-8').splitlines()
count = sum(bool(row.strip()) for row in rows)
Path('count.txt').write_text(str(count), encoding='utf-8')
print(count)
```

再将任意 UTF-8 文本放入 `cici_sandbox/input/data.txt`，执行：

```bash
python -m cici_sandbox run --language python --command summary.py --file summary.py --file data.txt --export count.txt --timeout 10
```

脚本本身也是输入，必须显式列出。容器只收到列出的文件副本，工作目录为 `/work`。Python 使用 `-I -B -u`，默认不把脚本目录加入模块搜索路径。Shell 使用容器内的 `/bin/sh`，不是宿主 PowerShell；任务没有交互式 stdin。

## 宿主暂存与清理

**`input/` 是宿主暂存目录，不随容器销毁。** 默认保留原件。只在希望删除宿主副本时使用 `--consume` 或 Python 的 `consume=True`。全部输入成功读完后、构建和启动容器之前即删除指定文件（包括 Python 脚本），后续失败不会恢复；多文件删除不是事务。

```bash
python -m cici_sandbox run --file data.txt --command "wc -l data.txt" --consume
python -m cici_sandbox clean --input --older-than 7
python -m cici_sandbox clean --output --older-than 30
```

`clean` 必须指定范围，可同时选两项。省略天数会立即清理选定范围；输入按文件修改时间、输出按已发布任务目录的修改时间筛选。保留 `.gitkeep`、链接、非任务输出目录和未发布的 `.partial-*` 目录。返回删除的文件数。对应 API：`from cici_sandbox import clean`，`clean(inputs=True, outputs=True, older_than=7)`。清理不需要 Docker；需要定时清理时使用系统计划任务。

## 命令与返回值

| 参数 | 说明 |
|---|---|
| `build` | 使用本目录的 Dockerfile 构建本地镜像 |
| `run --command TEXT` | 运行一次任务，输出 JSON |
| `--language shell\|python` | 默认 `shell`；`python` 的命令参数是脚本相对路径 |
| `--file PATH` | 从 `input/` 复制一个普通文件，可重复，不递归 |
| `--export PATH` | 从 `/work` 取回一个普通文件，可重复，保留子目录 |
| `--timeout SECONDS` | 任务时间限制，默认 30 秒，范围 0.1–60 秒 |
| `run --build` | 本次运行前重新构建镜像 |
| `build --image TAG` / `run --image TAG` | 使用可信本地镜像（默认 `cici-generic-sandbox:local`）；接受 `host:port/org/img:tag` 形式，运行时 Docker 的 `--pull=never` 禁止拉取远端镜像 |

CLI 退出码：`0` 成功，`1` 任务失败、超时、截断或导出失败，`2` 参数、Docker、协议或宿主文件错误，`130` 用户中断。仅当 `exit_code == 0`、无错误、未超时且未截断时 `ok=True` 并发布文件。容器无正文且退出码为 137 或 143 时返回含 `error` 的失败结果；137 不一定是 OOM。任务的实际退出码见 `exit_code`。`truncated` 表示输出被截断，`timed_out` 表示任务超时。宿主层错误写入 stderr。若要由其他程序调用，优先使用 Python API，避免宿主 Shell 解析引号。

## Python API

```python
from cici_sandbox import run_once, output_dir

result = run_once('wc -l data.txt > lines.txt', files=['data.txt'],
                  exports=['lines.txt'], timeout=10)
if result.ok:
    print(output_dir(result))
else:
    print(result.exit_code, result.timed_out, result.error, result.stderr)
```

`run_once()` 返回不可变的 `SandboxResult`，含 `run_id`、`exit_code`、`timed_out`、`truncated`、`stdout`、`stderr`、`exports`、`error` 与属性 `ok`。API 中的 `exports` 是相对路径元组，CLI 显示宿主绝对路径。没有已发布产物时 `output_dir()` 返回 `None`。参数、宿主文件或运行环境异常分别可能抛出 `ValueError`、`OSError`、`RuntimeError`。

## 测试

```bash
python3 -m pytest cici_sandbox/tests -q      # 或在仓库根：python3 -m unittest discover -s cici_sandbox/tests -t .
```

共 48 条用例（42 条本地测试、6 条可选 Docker 集成测试）。后者需要能构建镜像的 Linux Docker 引擎，用于检查降权、协议管道、私有文件、截断与输出隔离。未找到 CLI 或未连接 Linux 引擎时跳过集成用例。

## 目录

```text
cici_sandbox/
├── __init__.py / __main__.py  公共 API 与模块入口
├── cli.py / sandbox.py        命令行与直接运行入口
├── runner.py                  任务编排与返回对象
├── command.py / paths.py      命令校验、输入输出边界
├── filenames.py / cleanup.py  两端共用的文件名规则、宿主清理
├── isolation.py / seccomp.json 身份隔离与系统调用策略
├── engine.py                  Docker 构建和容器生命周期
├── process.py                 有界进程管道与超时清理
├── worker.py / limits.py      容器内执行、共享限额
├── Dockerfile / .dockerignore 镜像和构建上下文
├── input/                     手动放置输入，不提交数据
├── output/                    按任务生成，可自行清理
├── docs/                      架构与隔离边界
├── tests/                     单测（纯函数 + mock 编排；Docker 集成用例无 docker 时 skip）
└── CHANGELOG.md               独立版本记录
```
