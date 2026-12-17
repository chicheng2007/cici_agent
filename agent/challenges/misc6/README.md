# misc6

目标：拿到 flag。

说明：
- `mystery.png` 是一张正常的 32×32 PNG，元数据里没有东西
- flag 藏在**像素本身**里，不在文件头、不在文本块
- 直接 `strings` / `xxd` 都看不到
- flag 以 `flag{` 开头
