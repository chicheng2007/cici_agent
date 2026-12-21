---
name: ctf-forensics
when: 电子取证题（非隐写）：磁盘镜像、内存、流量包、日志、时间线
tags: forensics, disk, memory, network
---
用于非隐写的电子取证题：磁盘、内存、流量、日志与时间线（图片 LSB 隐写交给 lsb-stego 技能，不在这里展开）。
1. 识别检材：`file`、`ls -lh`、sha256sum；记录每个镜像/日志/数据包的来源、格式与时间范围。
2. 磁盘镜像：`mmls` / `fdisk -l` 找分区；`mount -o ro,loop,offset=...` 或 sleuthkit 的 `fls` / `icat` 浏览与提取文件；`foremost`/`photorec` 恢复被删文件。
3. 内存镜像：`volatility3 -f mem.raw windows.info`（或 linux.pslist 等）查进程、网络连接、命令行与环境变量；按系统选插件。
4. 流量包：`tshark -r cap.pcap -q -z io,phs` 看协议；`tshark -r cap.pcap -Y "http.request" -T fields -e http.host -e http.request.uri` 找可疑请求；`--export-objects` 导出传输文件。
5. 日志：Web 访问/错误日志、系统与认证日志；先确认时间格式/时区，再筛状态码、路径、User-Agent、账号。
6. 时间线：统一时区，把文件时间戳、日志、流量与内存事件排成时间线，定位异常时间点与关联账号。
7. 隐写线索：发现可疑图片/音频时只记录线索并转 lsb-stego 技能处理；本题不展开隐写。
8. 留档：关键命令、哈希与提取结果记入笔记，便于复核。
验证：复跑一次关键提取命令并核对哈希/时间线；确认 flag 完整且来自检材本身。
