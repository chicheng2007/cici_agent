---
name: stream-reuse
when: 给了两条密文，同 keystream / 一次一密 / 复用 nonce
tags: crypto, xor
---
用于复用 keystream / nonce 的流密码（two-time pad）恢复明文。
1. 同 keystream 用两次：c1 XOR c2 = m1 XOR m2
2. 已知任一明文 m1 → m2 = c1 XOR c2 XOR m1（按 len(c1) 截）
3. 都未知时靠已知前缀（flag{）或统计特征逐字节推
验证：解出来校验是合法 UTF-8 且是 flag{...}。
