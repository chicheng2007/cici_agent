# 工具层说明

`forensics_mcp.py` 是一个 MCP server，把取证命令行工具封装成 Agent 可调用的工具。

## 设计约束（每条都对应一个真实踩坑）

| 约束 | 做法 | 解决什么问题 |
|---|---|---|
| **profile 隔离** | `FP_PROFILE` 环境变量裁剪可见工具，未激活的工具对 Agent 完全不存在 | 全套工具说明进上下文会挤爆 16K，实测需压到 1 万 token 量级 |
| **输出预算** | `FP_MAX_OUT`（默认 20000 字符）硬截断 + 提示剩余量 | 一条 `fls -r` 能吐出几万行 |
| **正则收窄** | `fls(pattern=)` / `sqlite_query(limit=)` / `strings_scan(pattern=)` | 让工具自己过滤，而不是把全量丢给模型 |
| **只读优先** | 除 `extract_archive` 外全部只读；`sqlite_query` 只允许 `SELECT` | Agent 误改检材 = 证据链失效 |
| **缺失降级** | 外部二进制缺失时返回结构化错误，不崩溃 | 让你在没装工具的机器上先跑通 Agent 骨架 |
| **时间区显式** | `unix_ts` 默认按北京时间解析裸时间，`assume_tz` 可切 UTC | MACB 时间按本地存储，用错时区整体差 8 小时 |

## 工具清单（31 个）

### disk — 磁盘/镜像

| 工具 | 用途 |
|---|---|
| `ewfinfo` | E01 元信息：分区布局、采集信息 |
| `mmls` | 列出分区表，拿 offset |
| `fsstat` | 文件系统类型、块大小、时间戳 |
| `fls` | 递归列目录（默认含已删除文件），**不挂载不占内存** |
| `icat` | 按 inode 提取文件内容 |
| `istat` | 单 inode 元信息：MACB 时间、属主、权限 |

### memory — 内存镜像

`vol_windows_info` / `vol_processes` / `vol_netscan` / `vol_filescan` / `vol_malfind` / `vol_cmdline`

### network — 流量

`tshark_summary` / `tshark_http` / `tshark_dns` / `tshark_tcp_streams` / `tshark_credentials`

### mobile — 手机与数据库

`sqlite_tables` / `sqlite_query` / `sqlite_dump` / `exif_meta` / `ffprobe_media` / `strings_scan`

### misc — 杂项

`hash_file` / `b64_decode` / `hex_dump` / `unix_ts` / `crack_hash` / `entrophy`

### archive — 容器

`list_archive` / `extract_archive`

## 关键调用模式

### 从镜像里找被删的文件（不挂载，省内存）

```
fls(image_path="case.E01", image_offset=0, pattern="(?i)\\.docx?$")
→ 得到 inode 与路径
icat(image_path="case.E01", inode="1234-128-3", out_path="/tmp/out.docx")
```

### 从手机 DB 里提取（防拉爆上下文）

```
sqlite_tables(db_path="wechat.db")
→ 得到表名与列名
sqlite_query(db_path="wechat.db", sql="SELECT msgContent, createTime FROM MSG WHERE msgContent LIKE '%转账%' LIMIT 50")
```

### 定位外传行为

```
tshark_dns(pcap_path="traffic.pcap", pattern="(?i)cdn|upload|exfil")
tshark_http(pcap_path="traffic.pcap", pattern="(?i)\\.zip|\\.rar|\\.7z")
```

### 判断文件是否加密

```
entrophy(data_path="vault.db")
→ 熵值 > 7.5 提示很可能已加密
```

## 扩展一个新工具

在 `tools/forensics_mcp.py` 里：

```python
@mcp.tool()
def my_tool(arg: str) -> str:
    """一句话说明用途——这段 docstring 会进 Agent 上下文，写清楚点。"""
    return _run(["your-tool", arg])
```

然后把它加进 `PROFILES` 里对应的分组，**同时加进该 profile 的 `tools` 列表**，
否则 profile 过滤时会被裁掉。

## 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `FP_PROFILE` | `all` | 逗号分隔：`disk` `memory` `network` `mobile` `misc` `archive` |
| `FP_MAX_OUT` | `20000` | 单次输出字符上限 |
| `FP_TIMEOUT` | `180` | 单命令超时秒数 |
| `FP_E01_DIR` | `data/evidence` | 检材根目录 |
| `FP_TMP` | `data/tmp` | 临时工作目录 |

## MCP SDK 版本

- `mcp<2`：用 `FastMCP`
- `mcp>=2`（当前 2.3.0）：`FastMCP` 已改名 `MCPServer`，代码里做了兼容
- v2 的 `ResourceSecurity` 默认拒绝绝对路径，本文件已显式放开（取证路径天然是绝对路径）
