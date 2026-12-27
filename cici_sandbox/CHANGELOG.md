# 变更日志

## [0.1.0] - 2026-12-27

- 测试：`cici_sandbox/tests/test_sandbox.py` 13 条（命令/路径校验、docker 隔离参数、run_once 校验与结果解析、Docker 集成可 skip）。
- 新建独立模块化 Docker 任务沙箱：一次性运行 Shell/Python；显式输入文件与导出清单；断网、只读 rootfs、有限 tmpfs/资源、进程级超时与有界输出；CLI 和 Python API 不依赖 Cici。
