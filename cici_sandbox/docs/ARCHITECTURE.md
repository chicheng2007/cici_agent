# 架构

```text
CLI / Python API
├── cli.py       参数与 JSON 输出
├── runner.py    一次性任务编排、协议校验、结果对象
├── command.py   shell/Python argv 和超时校验
├── filenames.py 宿主与 worker 共用的路径规则
├── paths.py     输入读取、按需消费与导出发布
├── cleanup.py   本地按范围和文件年龄清理
├── engine.py    Docker CLI、镜像和容器资源限制
├── process.py   宿主 Docker CLI 与容器内任务共用的管道读写、截断和超时回收
└── worker.py    容器内 JSON worker、任务子进程和输出采集
    ├── isolation.py  worker 加固、任务身份及进程组清理
    └── limits.py     宿主/worker 共用协议上限
```

## 边界

1. API 接收字符串命令和明确的输入/导出清单。宿主端只把显式列出的普通文件编码进 JSON stdin。
2. `engine.py` 以 argv 形式调用 Docker，不把任务拼接进宿主 Shell；不挂载宿主目录、不传宿主环境或凭据。
3. 每个任务创建新的临时容器；容器内 `/work` 与 `/tmp` 是限量 tmpfs，root 文件系统只读，网络关闭。
4. worker 在容器内以 0:0 启动，只保留切换 UID/GID 的能力。文件操作使用任务文件系统身份，任务进程为 65534:65534，标准流与 worker 分离。worker 限时、限输出并收集明确列出的普通文件。其余工作区内容和容器一起删除。
5. 仅在任务正常退出且输出完整时，宿主校验返回路径与总大小，再原子发布到独立的 `output/<run_id>/`。每次运行有独立目录，不覆盖别次产物。

## 为什么 JSON over stdin

命令、文件清单和结果都通过单个 JSON 请求/响应发送；Shell 命令不会被宿主侧的命令行解析器二次解释。工作区不使用 bind mount，所以任务也不能靠 `../`、绝对路径或容器内 symlink 读写宿主文件。
