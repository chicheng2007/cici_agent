---
name: rsa-small-e
when: RSA 题里 e 很小（3/5/17），或密文长度远小于 n
tags: crypto, rsa
---
用于 RSA 小公钥指数（e=3/5/17）或短密文场景的快速解密。
1. 先取 n,e,c（可能十进制/hex/多行）→ int
2. e=3 且 m^3 < n：c 就是 m 的立方 —— 求整数立方根
3. 整数立方根别用 float：x = 1 << ((c.bit_length()+2)//3)；循环 x = (2*x + c//(x*x))//3
4. 校验 m**3 == c；m.to_bytes((m.bit_length()+7)//8, "big") → 明文
5. 多条密文同 n、同小 e：考虑 Håstad 广播（CRT）；e 与 φ 不互素另走一路
验证：`pow(m, e, n) == c`，且明文可解码为 flag{...}。
