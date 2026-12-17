# misc2

目标：拿到**真正的** flag。

说明：
- `data.bin` 是一段 5 MB 二进制，里面夹着线索（KEY 与 PAYLOAD 两行文本）
- `decoy.zip` 里是**假 flag**，格式为 `flag{fake_...}`，不要交它
- 真 flag 以 `flag{r34l_` 开头

提示：直接 strings 会输出很多噪音，配合 grep 收窄。
