# misc7

目标：拿到 flag。

说明：
- `capture.bin` 是从某个内部系统抓的一段流量，**私有协议，没有文档**
- 里面有多帧，其中一帧的载荷被加密过（单字节异或，密钥与该帧的编号有关）
- flag 以 `flag{` 开头
- `strings` 能看到 heartbeat 之类的明文，但看不到 flag
