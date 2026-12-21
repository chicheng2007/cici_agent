---
name: reverse-lite
when: 拿到未加壳的 stripped ELF，需要从反汇编还原逻辑
tags: reverse, elf
---
用于未加壳 stripped ELF 的反汇编与逻辑还原（加壳/VM 保护转 packed-riscv-re）。
1. 先看保护与结构：`file` / `readelf -h`（Type 是 EXEC 就没有 PIE）
2. 反汇编用 Intel 语法，比默认 AT&T 好读：`objdump -d -M intel <bin> | head -300`
3. 只读数据段常常直接有答案：`objdump -s -j .rodata <bin>`
4. 找关键函数：`nm <bin>`（有符号表时）、`strings -a <bin> | head -50`
5. 看到比较就找数据源：常量表 → 反算（异或 / 反转 / 加减）
验证：把算出来的输入喂给程序，看是否输出正确。
