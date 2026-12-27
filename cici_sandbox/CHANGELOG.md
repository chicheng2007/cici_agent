# 变更日志

## [0.2.0] - 2026-12-27

- 新增 `process.py`，并发处理 Docker 的 stdin/stdout/stderr，限制输出缓冲；拒绝截断的协议响应，超时或中断时清理本次进程/容器。
- 限制镜像与容器内存/临时目录大小；运行阶段禁用自动拉取并轮转 Docker 日志。加强跨平台文件检查和请求大小校验。
- 新增 19 条测试；共 32 条（31 条本地测试、1 条可选 Docker 集成用例）。

## [0.1.0] - 2026-12-27

- 测试：`cici_sandbox/tests/test_sandbox.py` 13 条（命令/路径校验、docker 隔离参数、run_once 校验与结果解析、Docker 集成可 skip）。
- 新建独立模块化 Docker 任务沙箱：一次性运行 Shell/Python；显式输入文件与导出清单；断网、只读 rootfs、有限 tmpfs/资源、进程级超时与有界输出；CLI 和 Python API 不依赖 Cici。
