---
name: packed-riscv-re
when: 遇到加壳 / VM 保护的自解码 ELF（含 Unicorn 内嵌 RISC-V 字节码等高难逆向）
tags: reverse, riscv
---
用于加壳 / VM 保护的 ELF（含自解码与 Unicorn + RISC-V 字节码）逆向。
1. `file` / `readelf -h` 看壳与 LOAD 段异常（stripped、无 section header、UPX 特征）
2. `gdb -batch -ex "catch syscall read"` 断到自解码后 `dump memory` 导出运行时代码
3. `strings -a | grep -iE "uc_|unicorn|riscv"` 确认 Unicorn 与架构
4. 反汇编内嵌字节码：`llvm-objdump -D --triple=riscv64 -b binary <bin>` 或 `llvm-mc --triple=riscv64`；
   capstone 报 Misaligned / 0 instructions 就别调参了，直接换 llvm
5. Python 复现校验算法（djb2 风格 hash 等）→ 逆推输入
验证：把逆推输入喂回程序实跑，确认输出正确或拿到 flag。
