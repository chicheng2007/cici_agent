---
name: lsb-stego
when: 图片 LSB 隐写（PNG/BMP）——图片看起来正常，怀疑隐写了数据
tags: forensics, stego, png
---
用于图片 LSB 隐写（PNG/BMP）的位平面提取。
1. 先确认格式与尺寸：`file`（装了 PIL 就用 python 读像素）
2. 比较通道：R/G/B 的最低位是否接近随机——这是 LSB 隐写的特征
3. 按位平面扫：把每个通道的最低位拼成字节流（位序 MSB/LSB first 都试）
4. 通道顺序也要试：RGB / BGR / 单通道 / 加上 Alpha
5. 拼出来的字节先按魔数试探：`\x89PNG`（PNG）、`PK`（zip）、`flag{`
6. 都不对就换平面：从最高位往下扫，或者按行列交错取
验证：提取结果出现合法文件头或 flag{...}，并检查 PNG/BMP 原始尺寸与通道数一致。
