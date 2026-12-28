# 隔离边界与限制 · v0.3.0

## 三项保证及前提

1. **任务不直接持有结果通道。** 前提是使用本项目重新构建的可信镜像、独立 PID 命名空间及正常的 Linux UID 与 `/proc` 权限检查。Docker 的 init 和 worker 在容器内以 0:0 启动，丢弃全部 capabilities 后只加回 `SETUID`、`SETGID`。worker 清空附加组、设置 `umask 077`、禁用 core dump 和 dumpable，启用 `no-new-privileges`。任务以 65534:65534、空附加组执行；stdin 为 `/dev/null`，stdout/stderr 是独立管道。只有 worker 输出协议 JSON。任务打印 JSON 也只是文本。身份设置失败时不以 root 回退执行。
2. **不直接共享宿主工作区或外网。** 前提是信任本机 Docker CLI、默认上下文、守护进程、镜像和沙箱源码，宿主暂存目录不被其他用户或进程并发替换。任务使用 `--network=none`、只读根文件系统，不挂载宿主目录或 Docker socket。输入显式复制；只有声明过的普通文件能发布，且仅在退出码为零、无错误、未超时、未截断时发布。CLI 子进程使用环境白名单和 `--context default`，不继承 `DOCKER_*` 或模型密钥；Docker 仍可读默认用户配置。容器内大小写代理变量显式置空。构建阶段可能下载基础镜像，不属于任务网络隔离范围。
3. **资源与生命周期受限。** 前提是 Linux 内核、Docker 运行时和 cgroup 相应控制器可用。默认 512 MiB 内存、1 CPU、`--pids-limit=64`；若无 pids 控制器，`nproc=128` 只提供按真实 UID 的补充限制，并非等价的容器配额，同 UID 的多个任务可能互相影响。每进程 64 个打开文件，单文件上限 16 MiB。`/work` 64 MiB、`/tmp` 16 MiB，均为 `noexec,nosuid,nodev,mode=1777` 的 tmpfs。解释器仍可读取脚本。容器不替代独立虚拟机，不能抵御宿主内核或 daemon 被攻陷。

## 文件与进程身份

仅有 `SETUID` 和 `SETGID` 的 root 没有 `CHOWN`、`DAC_OVERRIDE` 或 `KILL`。worker 在输入创建和导出读取期间通过 Linux `setfsuid` / `setfsgid` 使用 65534 的文件系统身份，切换后回读校验，结束即恢复。输入文件以 `0600`、子目录以 `0700` 创建，直接归任务所有。权限为 `000` 的文件可能无法导出。收尾时仅在向任务进程组发信号期间临时切换有效 UID，真实及保存 UID 仍为 0。

任务限时 0.1–60 秒。普通后台进程随任务进程组终止；脱离进程组的守护进程如果仍占用输出管道，排空期限过后对应输出会被丢弃并标记 `truncated=True`、`ok=False`。`--init` 负责回收孤儿进程，容器退出时由运行时终止剩余进程并通过 `--rm` 删除。宿主等待任务超时加宽限期（默认 15 秒，至少 1 秒）。超时或中断时尝试强制删除；若失败，错误包含本次容器名和清理命令。宿主崩溃或 daemon 不可达时不能保证即时回收。

## 协议、日志与存储

- `--pull=never` 只使用本地镜像。`--log-driver=none` 不保留 Docker 容器日志；JSON 由附加的 stdout 返回。调用方仍可能保存输出。Docker 的警告不单独视作任务错误。
- JSON 请求最多 12 MiB、响应最多 8 MiB（含编码开销）；stdout、stderr 各保留 128 KiB。协议截断属于宿主错误，任务文本截断则返回失败结果。容器无正文且退出码为 137/143 时返回结构化错误，不能仅凭退出码断定 OOM。
- 输入最多 64 个文件、合计 8 MiB，导出最多 64 个、合计 4 MiB。拒绝符号链接、硬链接、特殊文件、越界路径、Unicode 控制符和格式字符及行/段分隔符。清单用 NFC 和大小写折叠检查重名和父子冲突。不要在暂存目录内创建挂载点，或并发清理正在写入的任务。
- `input/` 是宿主暂存区，`--consume` 是普通删除，不是安全擦除。`output/` 在 POSIX 发布前收紧为 `0700`；Windows 及不支持 POSIX 权限的挂载应使用宿主 ACL。`clean` 按需执行，不是常驻配额服务。详见[使用说明](../README.md)。

## seccomp 来源与回退

[`seccomp.json`](../seccomp.json) 修改自 [Moby v27.5.1 默认配置](https://github.com/moby/moby/blob/v27.5.1/profiles/seccomp/default.json)，保留 `SCMP_ACT_ERRNO` 默认动作和 `EPERM`，移除 `ptrace`、`process_vm_readv`、`process_vm_writev`、`kcmp`、`userfaultfd`、`bpf`、`perf_event_open` 的所有放行规则。上游 [Apache-2.0 许可证](MOBY-LICENSE.txt) 和 [NOTICE](MOBY-NOTICE.txt)。

策略缺失或 Docker 明确在启动前拒绝附加策略时发出警告，回退到引擎默认配置，不使用 `unconfined`，不改变 UID 和 capabilities。无法确认是启动前的错误时不重跑任务。默认策略的实际强度取决于 daemon 和内核；Yama 和 seccomp 不是身份隔离的替代品。
