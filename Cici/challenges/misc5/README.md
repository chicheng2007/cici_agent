# misc5

目标：拿到 flag。

说明：
- `mystery.png` 是一个**结构正常**的 PNG
- 里面有加密过的 flag，用的是标准 AES-256-CBC
- 密钥和向量**在图像数据里**（二进制，不是明文文本），需要真的把像素数据解出来
- `strings` 只能看到一段 base64 密文
- flag 以 `flag{` 开头
