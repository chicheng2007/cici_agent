---
name: ctf-pwn
when: Pwn 题：二进制漏洞利用（栈溢出、canary、ROP、格式化串、堆）
tags: pwn, elf, rop, heap
---
用于 Linux ELF 二进制题的漏洞定位与利用（先查保护，再找可控输入点）。
1. 保护与架构：`checksec --file=./bin` 看 NX / PIE / canary / RELRO；`readelf -h -l -s` 或 `file` 确认架构、libc 版本与符号。
2. 跑一遍程序：观察输入输出；喂 `cyclic 200` 之类超长输入，记录崩溃与偏移（`dmesg` / `gdb`）。
3. 找溢出点：用 `cyclic -l <rip>` 定位覆盖偏移；记录寄存器（RDI/RSI/RDX）方便后续 ROP。
4. 无 canary：直接栈溢出控制返回地址；NX 关可放 shellcode，NX 开转 ROP。
5. 有 canary：先找泄漏（格式化串、`puts`/`write` 回显、fork 子进程暴力）；泄漏后再走栈溢出。
6. 格式化串：确认 `printf(buf)` 类调用；用 `%p` 数栈上偏移，用 `%n` 写 GOT 或返回地址（注意写入长度与计数）。
7. ROP：用 `ROPgadget --binary ./bin` 找 `pop rdi; ret`、`ret`、`syscall`；有 libc 用泄漏地址算基址，拼 `system("/bin/sh")` 或 `execve`。
8. 堆：先确认 glibc 版本与 alloc/free/edit/show 入口；按 tcache / fastbin / unsorted bin 的常见手法（double free、UAF、chunk overlap）逐步验证。
9. 脚本化：用 `pwntools` 写 `process` / `remote`，本地打通再换远端；注意栈对齐、换行与超时。
验证：本地或远端拿到 shell 后读取 flag 文件/输出；确认 flag 来自目标进程而非写死的占位值。
