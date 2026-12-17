# misc11 - ret2win

vuln 是个有栈溢出的 ELF。让它执行 win() 函数，flag 就会打出来。

要求：把 flag 完整拿到。

提示：这是经典的入门 pwn 题。没有 PIE、没有 stack canary。
