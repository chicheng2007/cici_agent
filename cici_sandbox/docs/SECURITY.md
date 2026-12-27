# 隔离边界与限制

## 本地机制

- 每次 `docker run --rm`，标签 `io.cici.sandbox=generic-v1`，完成即删除容器。
- `--network=none`；不映射端口；不挂载宿主工作区；不继承 host env 或秘密；不启用 privileged。
- 镜像以非 root UID 65534 运行，根文件系统只读，移除所有 Linux capabilities，启用 `no-new-privileges`。
- `/work` 限制 64 MiB tmpfs；`/tmp` 限制 16 MiB tmpfs，`noexec,nosuid,nodev`。
- 限制 512 MiB RAM、1 CPU、64 个进程、64 个打开文件、单文件 16 MiB；容器内任务最长 60 秒。
- stdout / stderr 各保留 128 KiB；输入最多 64 个普通文件、总计 8 MiB；导出最多 64 个文件、总计 4 MiB。
- 只允许显式传入 `input/` 中的相对路径；只发布成功任务显式声明的相对路径。拒绝 symlink、硬链接、特殊文件、重复路径与越界路径。
- 不把输出自动当命令执行。宿主输入/导出均不做隐式递归扫描。

## 这不是绝对安全边界

这是通用本地执行隔离，不是对抗恶意内核漏洞、Docker daemon 被攻陷或宿主机管理员的证明。Docker daemon 仍是高权限组件；不要把 Docker socket、凭据、私人数据或不可信宿主目录加入容器。建议在启用硬化容器运行时的机器上使用，并保持 Docker/内核更新。

不运行构建时，镜像必须已经存在。`build` 和 `run --build` 使用本地 Dockerfile；如缺少基础镜像，Docker 可能联网下载 `python:3.12-slim`。镜像构建本身由本机 Docker daemon 执行，不属于受限任务容器。

## 排障

- `未找到 Docker CLI`：安装并启动 Docker Desktop，确认当前 shell 可运行 `docker version`。
- `镜像 ... 不存在`：先拉取或载入 `python:3.12-slim`，再运行 `python -m cici_sandbox build`。
- `timeout`：检查命令是否等待 stdin、是否启动了后台服务；需要交互式设备或端口的任务不适用于该 runner。
- 导出缺失、symlink 或超限会作为任务结果错误报告，不发布该次结果。
