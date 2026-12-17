---
name: lsb-stego
when: 图片看起来正常，怀疑隐写了数据
tags: 取证, stego, png
---
1. 先确认格式与尺寸：`file`（装了 PIL 就用 python 读像素）
2. 比较通道：R/G/B 的最低位是否接近随机——这是 LSB 隐写的特征
3. 按位平面扫：把每个通道的最低位拼成字节流（位序 MSB/LSB first 都试）
4. 通道顺序也要试：RGB / BGR / 单通道 / 加上 Alpha
5. 拼出来的字节先按魔数试探：`\x89PNG`（PNG）、`PK`（zip）、`flag{`
6. 都不对就换平面：从最高位往下扫，或者按行列交错取
