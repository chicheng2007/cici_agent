---
name: packed-riscv-re
when: 自解码 ELF + Unicorn + 内嵌 RISC-V 字节码（高难逆向 / 加壳虚拟机）
tags: 逆向, riscv, unicorn, 加壳
---
1. `file` / `readelf -h` 看壳与 LOAD 段异常（stripped、无 section header、UPX 特征）
2. `gdb -batch -ex "catch syscall read"` 断到自解码后 `dump memory` 导出运行时代码
3. `strings -a | grep -iE "uc_|unicorn|riscv"` 确认 Unicorn 与架构
4. 反汇编内嵌字节码：`llvm-objdump -D --triple=riscv64 -b binary <bin>` 或 `llvm-mc --triple=riscv64`；
   capstone 报 Misaligned / 0 instructions 就别调参了，直接换 llvm
5. Python 复现校验算法（djb2 风格 hash 等）→ 逆推输入
6. 把输入喂回程序实跑验证
