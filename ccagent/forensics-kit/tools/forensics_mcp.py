#!/usr/bin/env python3
"""
forensics_mcp — 美亚杯/数证杯 取证工具链的 MCP 封装

设计要点（全部来自冠军方案的可复用部分）：
  1. profile 隔离：按题型把工具分组，Agent 只加载自己那组
     → 注入上下文从「全套工具说明」压到「本题型说明」
  2. 输出预算：每个工具有 hard cap，超出自动截断并提示
     → 防止一条 fls 输出 3 万 token 把 16K 上下文冲爆
  3. 只读白名单：全部命令只读（除明确标注的 --out）
     → 避免 Agent 误改检材导致证据链失效
  4. 零依赖可启动：外部二进制缺失时返回结构化错误而非崩溃
     → 让你在装工具前就能先把 Agent 骨架跑通

环境变量：
  FP_PROFILE   逗号分隔的 profile 列表，默认 all
  FP_MAX_OUT   单次输出字符上限，默认 20000
  FP_TIMEOUT   单命令超时秒数，默认 180
  FP_E01_DIR   E01 镜像根目录
  FP_TMP       临时工作目录（挂载点、放提取结果）
"""

import os
import re
import shutil
import subprocess
import sys
import json
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------- MCP 兼容层
# mcp 1.x: from mcp.server.fastmcp import FastMCP
# mcp 2.x: from mcp.server.mcpserver import MCPServer  (FastMCP 已改名)
# 两种都支持，装哪个版本都能跑。
try:
    from mcp.server.fastmcp import FastMCP
    _MCP_V2 = False
except ImportError:
    try:
        from mcp.server.mcpserver import MCPServer
        FastMCP = MCPServer
        _MCP_V2 = True
    except ImportError:
        sys.stderr.write(
            "需要 MCP SDK：\n"
            "  pip install 'mcp<2'      # v1.x (FastMCP)\n"
            "  或 pip install 'mcp>=2'   # v2.x (MCPServer)\n"
        )
        raise

# v2.x 默认 ResourceSecurity 拒绝绝对路径与路径穿越，
# 而取证工具的参数天然就是绝对路径（E01 镜像、DB 文件），必须放开。
_SERVER_KWARGS = {"name": "forensics"}
if _MCP_V2:
    try:
        from mcp.server.mcpserver import ResourceSecurity
        _SERVER_KWARGS["resource_security"] = ResourceSecurity(
            reject_path_traversal=False,
            reject_absolute_paths=False,
            reject_null_bytes=True,
        )
    except Exception:
        pass

mcp = FastMCP(**_SERVER_KWARGS)

# ---------------------------------------------------------------- 配置

MAX_OUT = int(os.environ.get("FP_MAX_OUT", "20000"))
TIMEOUT = int(os.environ.get("FP_TIMEOUT", "180"))
_KIT_ROOT = Path(__file__).resolve().parent.parent
E01_DIR = os.environ.get("FP_E01_DIR", str(_KIT_ROOT / "data" / "evidence"))
TMP_DIR = os.environ.get("FP_TMP", str(_KIT_ROOT / "data" / "tmp"))

PROFILES = {
    "disk": {
        "desc": "磁盘/镜像文件系统（E01、SleuthKit）",
        "tools": ["ewfinfo", "mmls", "fsstat", "fls", "icat", "istat"],
    },
    "memory": {
        "desc": "内存镜像取证（Volatility 3）",
        "tools": ["vol_windows_info", "vol_processes", "vol_netscan", "vol_filescan", "vol_malfind", "vol_cmdline"],
    },
    "network": {
        "desc": "流量/网络日志（tshark）",
        "tools": ["tshark_summary", "tshark_http", "tshark_dns", "tshark_tcp_streams", "tshark_credentials"],
    },
    "mobile": {
        "desc": "手机/数据库/聊天记录（sqlite + 解密 + 媒体）",
        "tools": ["sqlite_tables", "sqlite_query", "sqlite_dump", "exif_meta", "ffprobe_media", "strings_scan"],
    },
    "misc": {
        "desc": "杂项（编码、哈希、时间戳、密码）",
        "tools": ["hash_file", "b64_decode", "hex_dump", "unix_ts", "crack_hash", "entrophy"],
    },
    "archive": {
        "desc": "压缩包与容器（7z / zip）",
        "tools": ["list_archive", "extract_archive"],
    },
}

ALL_TOOLS = [t for p in PROFILES.values() for t in p["tools"]]
ACTIVE_PROFILES = os.environ.get("FP_PROFILE", "all").split(",")
if "all" in ACTIVE_PROFILES:
    ACTIVE_PROFILES = list(PROFILES.keys())
ACTIVE_TOOLS = set()
for p in ACTIVE_PROFILES:
    if p in PROFILES:
        ACTIVE_TOOLS.update(PROFILES[p]["tools"])


# ---------------------------------------------------------------- 工具基座

class ToolError(Exception):
    pass


def _run(cmd: list[str], timeout: int | None = None) -> str:
    """执行只读命令，返回截断后的文本输出。"""
    missing = [c for c in cmd[:1] if shutil.which(c) is None]
    if missing:
        raise ToolError(
            f"工具未安装: {missing[0]}。安装命令见 README「工具链安装」章节。"
        )
    try:
        p = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout or TIMEOUT,
            errors="replace",
        )
    except subprocess.TimeoutExpired:
        raise ToolError(f"命令超时({timeout or TIMEOUT}s): {' '.join(cmd[:4])}…")
    out = (p.stdout or "") + (("\n[stderr] " + p.stderr.strip()) if p.stderr.strip() else "")
    if len(out) > MAX_OUT:
        dropped = len(out) - MAX_OUT
        out = out[:MAX_OUT] + f"\n\n…[输出已截断，另有 {dropped} 字符未显示。若需完整结果请用更窄的过滤条件重跑]"
    return out or "(无输出)"


def _grep_filter(text: str, pattern: str, ctx: int = 1, limit: int = 300) -> str:
    """按正则过滤输出，只保留命中行 ±ctx 行 —— 省 context 的关键一步。"""
    if not pattern:
        return text
    try:
        rx = re.compile(pattern, re.I)
    except re.error as e:
        raise ToolError(f"正则非法: {pattern} ({e})")
    lines = text.splitlines()
    keep: set[int] = set()
    for i, ln in enumerate(lines):
        if rx.search(ln):
            for j in range(max(0, i - ctx), min(len(lines), i + ctx + 1)):
                keep.add(j)
    if not keep:
        return "(无匹配行)"
    out = []
    prev = -2
    for i in sorted(keep):
        if i != prev + 1:
            out.append("  …")
        out.append(lines[i])
        prev = i
    if len(out) > limit:
        out = out[:limit] + [f"  …(共 {len(out)} 行，已截断)"]
    return "\n".join(out)


def _need(cond: bool, msg: str):
    if not cond:
        raise ToolError(msg)


# ================================================================ disk

@mcp.tool()
def ewfinfo(image_path: str) -> str:
    """E01 镜像元信息：分区布局、时间线、采集信息。查检材结构的第一站。"""
    return _run(["ewfinfo", image_path])


@mcp.tool()
def mmls(image_path: str, image_offset: int = 0) -> str:
    """列出磁盘分区表（MBR/GPT），返回分区偏移量。拿到 offset 后才能用 fls/icat。"""
    return _run(["mmls", "-o", str(image_offset), image_path])


@mcp.tool()
def fsstat(image_path: str, image_offset: int = 0) -> str:
    """文件系统元信息：类型、块大小、时间戳。判断是 NTFS/EXT4/FAT32。"""
    return _run(["fsstat", "-o", str(image_offset), image_path])


@mcp.tool()
def fls(image_path: str, image_offset: int = 0, path: str = "", deleted: bool = True,
        pattern: str = "", max_lines: int = 800) -> str:
    """递归列出目录内容（默认含已删除文件），无需挂载、不占内存。
    这是取证里最高频的工具之一：找文件名、找已删除文件、找文件大小。
    pattern: 只保留匹配该正则的路径（强烈建议使用以省 context）。"""
    cmd = ["fls", "-r", "-o", str(image_offset)]
    if deleted:
        cmd.append("-d")   # 已删除条目
    if path:
        cmd += ["-p", path]
    out = _run(cmd)
    if pattern:
        out = _grep_filter(out, pattern, ctx=0, limit=max_lines)
    return out


@mcp.tool()
def icat(image_path: str, inode: str, image_offset: int = 0, out_path: str = "",
         size: int = 0) -> str:
    """按 inode 提取文件内容到 out_path（不指定则打印到 stdout）。
    fls 找到 inode 后用它把文件真正取出来。"""
    cmd = ["icat", "-o", str(image_offset)]
    if out_path:
        cmd += ["-O", out_path]
    cmd += [image_path, inode]
    res = _run(cmd)
    if out_path:
        p = Path(out_path)
        if p.exists():
            return f"已提取到 {out_path} ({p.stat().st_size} 字节)"
    return res


@mcp.tool()
def istat(image_path: str, inode: str, image_offset: int = 0) -> str:
    """查看单个 inode 的元信息：时间戳（MACB）、属主、权限。题目问「文件何时被修改」时用它。"""
    return _run(["istat", "-o", str(image_offset), image_path, inode])


# ================================================================ memory

def _vol_plugin(plugin: str, image_path: str, extra: list[str] | None = None) -> str:
    cmd = ["vol.py", "-q", "-f", image_path, plugin]
    cmd += extra or []
    return _run(cmd)


@mcp.tool()
def vol_windows_info(image_path: str) -> str:
    """Volatility windows.info：系统时间、机器名、挂载点。确认这是不是目标机器的内存。"""
    return _vol_plugin("windows.info", image_path)


@mcp.tool()
def vol_processes(image_path: str, name_filter: str = "") -> str:
    """Volatility windows.pslist：进程列表 + PID + PPID。找可疑进程（lsass 异常、未知父进程）。"""
    out = _vol_plugin("windows.pslist", image_path)
    if name_filter:
        out = _grep_filter(out, name_filter, ctx=0)
    return out


@mcp.tool()
def vol_netscan(image_path: str, pattern: str = "") -> str:
    """Volatility windows.netscan：网络连接 + 归属进程。外传数据/后门连接的常用入口。
    pattern: IP / 端口 / 进程名 过滤。"""
    out = _vol_plugin("windows.netscan", image_path)
    if pattern:
        out = _grep_filter(out, pattern, ctx=0)
    return out


@mcp.tool()
def vol_filescan(image_path: str, pattern: str = "") -> str:
    """Volatility windows.filescan：在内存中扫描文件对象。找内存里的文件（被删但仍在内存）。"""
    out = _vol_plugin("windows.filescan", image_path)
    if pattern:
        out = _grep_filter(out, pattern, ctx=0, limit=400)
    return out


@mcp.tool()
def vol_malfind(image_path: str) -> str:
    """Volatility windows.malfind：疑似注入内存的进程。查内存马/进程注入。"""
    return _vol_plugin("windows.malfind", image_path)


@mcp.tool()
def vol_cmdline(image_path: str, pattern: str = "") -> str:
    """Volatility windows.cmdline：所有进程命令行。命令行里的 base64/powershell -enc 是常见线索。"""
    out = _vol_plugin("windows.cmdline", image_path)
    if pattern:
        out = _grep_filter(out, pattern, ctx=0)
    return out


# ================================================================ network

@mcp.tool()
def tshark_summary(pcap_path: str) -> str:
    """tshark 概要：协议分布、会话数、抓包时长。先看全局再下钻。"""
    return _run(["tshark", "-r", pcap_path, "-q", "-z", "io,phs", "-z", "conv,tcp", "-z", "conv,ip"],
                timeout=max(TIMEOUT, 300))


@mcp.tool()
def tshark_http(pcap_path: str, pattern: str = "") -> str:
    """提取 HTTP 请求/响应（URL、方法、状态码）。找外传文件名、上传行为。"""
    out = _run(["tshark", "-r", pcap_path, "-Y", "http.request || http.response",
                "-T", "fields",
                "-e", "frame.number", "-e", "ip.src", "-e", "ip.dst",
                "-e", "http.request.method", "-e", "http.host", "-e", "http.request.uri",
                "-e", "http.response.code", "-e", "http.content_type"],
               timeout=max(TIMEOUT, 300))
    if pattern:
        out = _grep_filter(out, pattern, ctx=0)
    return out


@mcp.tool()
def tshark_dns(pcap_path: str, pattern: str = "") -> str:
    """提取 DNS 查询/应答。域名是网络取证里信息密度最高的一列。"""
    out = _run(["tshark", "-r", pcap_path, "-Y", "dns",
                "-T", "fields",
                "-e", "frame.number", "-e", "ip.src", "-e", "ip.dst",
                "-e", "dns.qry.name", "-e", "dns.a"],
               timeout=max(TIMEOUT, 300))
    if pattern:
        out = _grep_filter(out, pattern, ctx=0)
    return out


@mcp.tool()
def tshark_tcp_streams(pcap_path: str) -> str:
    """列出 TCP 流编号。后续可用 -z follow,tcp,raw,N 逐流看内容。"""
    return _run(["tshark", "-r", pcap_path, "-T", "fields", "-e", "tcp.stream"], timeout=max(TIMEOUT, 300))


@mcp.tool()
def tshark_credentials(pcap_path: str, protocol: str = "http") -> str:
    """提取明文凭据/认证信息。protocol: http / ftp / telnet / smtp / imap / pop3。"""
    filters = {
        "http": "http.authorization || http.request.uri contains \"login\" || http.request.uri contains \"pass\"",
        "ftp": "ftp.request.command contains \"PASS\" || ftp.request.command contains \"USER\"",
        "telnet": "telnet",
        "smtp": "smtp.request.parameter contains \"AUTH\" || smtp.request.parameter contains \"LOGIN\"",
        "imap": "imap",
        "pop3": "pop3",
    }
    filt = filters.get(protocol.lower())
    if not filt:
        raise ToolError(f"不支持的协议 {protocol}，可选: {list(filters)}")
    return _run(["tshark", "-r", pcap_path, "-Y", filt, "-T", "fields",
                 "-e", "frame.number", "-e", "ip.src", "-e", "ip.dst",
                 "-e", "_ws.col.Info"], timeout=max(TIMEOUT, 300))


# ================================================================ mobile

@mcp.tool()
def sqlite_tables(db_path: str) -> str:
    """列出 SQLite 数据库所有表名 + 字段。手机取证第一步。"""
    _need(Path(db_path).exists(), f"文件不存在: {db_path}")
    conn = _sqlite_connect(db_path)
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table','view') ORDER BY name"
    ).fetchall()
    if not rows:
        conn.close()
        return "(无表，可能是加密库或非 SQLite)"
    out = []
    for (t,) in rows:
        try:
            cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{t}")')]
            cnt = conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            out.append(f"{t}  (rows={cnt})  cols: {', '.join(cols)}")
        except Exception as e:
            out.append(f"{t}  (读取失败: {e})")
    conn.close()
    return "\n".join(out)


def _sqlite_connect(db_path: str):
    import sqlite3
    uri = f"file:{db_path}?mode=ro"
    return sqlite3.connect(uri, uri=True)


@mcp.tool()
def sqlite_query(db_path: str, sql: str, limit: int = 200) -> str:
    """执行只读 SQL 查询数据库。limit 是硬上限，防止拉爆上下文。"""
    _need(Path(db_path).exists(), f"文件不存在: {db_path}")
    if not sql.strip().lower().startswith("select"):
        raise ToolError("只允许 SELECT 语句（防误写检材）")
    conn = _sqlite_connect(db_path)
    try:
        cur = conn.execute(sql)
        cols = [d[0] for d in cur.description] if cur.description else []
        rows = cur.fetchmany(limit + 1)
        truncated = len(rows) > limit
        rows = rows[:limit]
        lines = [" | ".join(cols), "-" * 60]
        for r in rows:
            lines.append(" | ".join("" if v is None else str(v) for v in r))
        if truncated:
            lines.append(f"…(超过 limit={limit}，已截断)")
        return "\n".join(lines)
    except Exception as e:
        raise ToolError(f"SQL 错误: {e}")
    finally:
        conn.close()


@mcp.tool()
def sqlite_dump(db_path: str, table: str, limit: int = 200) -> str:
    """按表名导出内容（等价 SELECT * FROM table），比手写 SQL 方便。"""
    return sqlite_query(db_path, f'SELECT * FROM "{table}" LIMIT {int(limit)}')


@mcp.tool()
def exif_meta(file_path: str) -> str:
    """读取图片/视频元数据：拍摄时间、GPS、设备型号。图片题必用。"""
    return _run(["exiftool", "-a", "-u", "-G1", file_path])


@mcp.tool()
def ffprobe_media(file_path: str) -> str:
    """媒体文件探针：分辨率、时长、编码、音轨。视频题第一步。"""
    return _run(["ffprobe", "-v", "error", "-show_format", "-show_streams", file_path])


@mcp.tool()
def strings_scan(file_path: str, pattern: str = "", min_len: int = 6, limit: int = 300) -> str:
    """二进制文件里的可打印字符串提取 + 正则过滤。挖 flag / URL / 密钥的通用手段。"""
    out = _run(["strings", "-n", str(min_len), "-a", file_path])
    if pattern:
        out = _grep_filter(out, pattern, ctx=0, limit=limit)
    elif len(out.splitlines()) > limit:
        out = "\n".join(out.splitlines()[:limit]) + f"\n…(共 {len(out.splitlines())} 行，已截断)"
    return out


# ================================================================ misc

@mcp.tool()
def hash_file(file_path: str) -> str:
    """计算文件 MD5 / SHA1 / SHA256。题目问「校验值」时用；也用于比对两份文件是否相同。"""
    p = Path(file_path)
    _need(p.exists(), f"文件不存在: {file_path}")
    return _run(["md5sum", str(p)]) + "\n" + _run(["sha1sum", str(p)]) + "\n" + _run(["sha256sum", str(p)])


@mcp.tool()
def b64_decode(text: str) -> str:
    """Base64 解码（自动尝试 URL-safe 与补齐 padding）。"""
    import base64
    s = text.strip().replace("\n", "")
    for dec in (base64.b64decode, base64.urlsafe_b64decode):
        for pad in range(4):
            try:
                raw = dec(s + "=" * pad)
                return raw.decode("utf-8", "replace")
            except Exception:
                continue
    raise ToolError("Base64 解码失败，检查是否含额外字符")


@mcp.tool()
def hex_dump(text: str, width: int = 16) -> str:
    """十六进制字符串转可读输出（带 ASCII 侧栏）。"""
    s = re.sub(r"[^0-9a-fA-F]", "", text)
    if len(s) % 2:
        s = s[:-1]
    b = bytes.fromhex(s)
    out = []
    for off in range(0, len(b), width):
        chunk = b[off:off + width]
        hexs = " ".join(f"{c:02x}" for c in chunk).ljust(width * 3 - 1)
        asc = "".join(chr(c) if 32 <= c < 127 else "." for c in chunk)
        out.append(f"{off:08x}  {hexs}  |{asc}|")
    return "\n".join(out) if out else "(空)"


@mcp.tool()
def unix_ts(value: str, assume_tz: str = "CST") -> str:
    """Unix 时间戳转可读时间，也支持反向：把可读时间转时间戳。
    取证题里时间戳是高频考点（MACB 时间的统一基准）。

    value:   "1710491400" 或 "2024-03-15 08:30:00"
    assume_tz: 解析裸时间字符串时假设的时区，"CST"(北京时间, 默认) / "UTC"。
               注意 MACB 时间通常按本地时间存储，用错时区会整体差 8 小时。
    """
    import datetime
    v = value.strip()
    try:
        ts = float(v)
        is_numeric = True
    except ValueError:
        is_numeric = False
        s = v.replace("T", " ").replace("Z", "")
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d"):
            try:
                dt = datetime.datetime.strptime(s, fmt)
                break
            except ValueError:
                continue
        else:
            raise ToolError(f"无法解析时间: {value}")
        if assume_tz.upper() in ("CST", "UTC+8", "BEIJING", "CN"):
            off = datetime.timezone(datetime.timedelta(hours=8))
        elif assume_tz.upper() == "UTC":
            off = datetime.timezone.utc
        else:
            raise ToolError(f"assume_tz 仅支持 CST(默认) / UTC，实际: {assume_tz}")
        ts = dt.replace(tzinfo=off).timestamp()

    dt = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc)
    cst = dt + datetime.timedelta(hours=8)
    src = "epoch" if is_numeric else f"输入 {value} 按 {assume_tz} 解析"
    return (f"输入   : {src}\n"
            f"UTC     : {dt.strftime('%Y-%m-%d %H:%M:%S')} UTC\n"
            f"北京时间: {cst.strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"epoch   : {int(ts)}")


@mcp.tool()
def crack_hash(hash_value: str, hashtype: str = "md5") -> str:
    """常见弱哈希对照查询（走本地字典/彩虹表，不联网）。hashtype: md5/sha1/sha256/ntlm。
    用于 CTF 里「已知哈希求原文」的低成本尝试。"""
    import hashlib
    h = hash_value.strip().lower()
    algo = {"md5": hashlib.md5, "sha1": hashlib.sha1, "sha256": hashlib.sha256}.get(hashtype.lower())
    _need(algo is not None, "hashtype 仅支持 md5/sha1/sha256")
    d = Path(__file__).resolve().parent.parent / "data" / "rockyou.txt"
    if not d.exists():
        return f"字典不存在: {d}\n（自行放置 rockyou.txt 后重试）"
    hits = []
    with d.open("rb") as f:
        for line in f:
            w = line.decode("utf-8", "ignore").strip()
            if not w:
                continue
            if algo(w.encode()).hexdigest() == h:
                hits.append(w)
                if len(hits) >= 5:
                    break
    return "\n".join(hits) if hits else "字典内未命中"


@mcp.tool()
def entrophy(data_path: str) -> str:
    """熵值分析：判断文件/区块是否已加密或压缩（高熵=加密/压缩，低熵=明文）。
    用于在镜像里快速定位加密的 DB、压缩的包。"""
    import math
    p = Path(data_path)
    _need(p.exists(), f"文件不存在: {data_path}")
    b = p.read_bytes()
    if not b:
        return "(空文件)"
    freq = {}
    for c in b:
        freq[c] = freq.get(c, 0) + 1
    ent = -sum((v / len(b)) * math.log2(v / len(b)) for v in freq.values())
    verdict = "高度随机（很可能已加密）" if ent > 7.5 else \
              "中高（压缩或编码）" if ent > 6.5 else "偏低（明文/结构化数据）"
    return f"文件: {data_path}\n大小: {len(b)} 字节\n熵值: {ent:.4f} / 8.0\n判定: {verdict}"


# ================================================================ archive

@mcp.tool()
def list_archive(archive_path: str, password: str = "") -> str:
    """列出压缩包内容（支持 zip/7z/rar）。password 可选。"""
    if shutil.which("7z"):
        cmd = ["7z", "l", "-p", password, "-y", archive_path]
    elif shutil.which("unzip"):
        cmd = ["unzip", "-l", archive_path]
    else:
        raise ToolError("需要安装 p7zip-full 或 unzip")
    return _run(cmd)


@mcp.tool()
def extract_archive(archive_path: str, out_dir: str = "", password: str = "") -> str:
    """解压到指定目录（默认解到 FP_TMP）。这是少数允许写操作的工具。"""
    out_dir = out_dir or str(Path(TMP_DIR) / "extracted")
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    if shutil.which("7z"):
        cmd = ["7z", "x", "-p", password, "-y", f"-o{out_dir}", archive_path]
    elif shutil.which("unzip"):
        cmd = ["unzip", "-o", "-d", out_dir]
        cmd.append(archive_path)
        if password:
            cmd.append("-P" + password)
    else:
        raise ToolError("需要安装 p7zip-full 或 unzip")
    res = _run(cmd)
    n = sum(1 for _ in Path(out_dir).rglob("*") if _.is_file())
    return res + f"\n\n已解压到 {out_dir}，共 {n} 个文件"


# ---------------------------------------------------------------- profile 过滤

def _apply_profile_filter():
    """按 FP_PROFILE 从已注册的 MCP 工具中裁剪出当前可见的那部分。
    这是 profile 隔离真正生效的地方 —— 未激活的工具对 Agent 完全不可见，
    也就不会进入它的上下文。"""
    tm = getattr(mcp, "_tool_manager", None)
    if tm is None or not hasattr(tm, "_tools"):
        sys.stderr.write("[forensics_mcp] 警告: 无法访问 tool_manager，profile 过滤未生效\n")
        return
    all_tools = dict(tm._tools)
    if not ACTIVE_TOOLS or ACTIVE_TOOLS >= set(all_tools):
        sys.stderr.write(f"[forensics_mcp] profile=all, {len(all_tools)} 个工具全部可见\n")
        return
    removed = 0
    for name in list(all_tools):
        if name not in ACTIVE_TOOLS:
            try:
                mcp.remove_tool(name)
            except Exception:
                tm._tools.pop(name, None)
            removed += 1
    remaining = len(getattr(mcp, "_tool_manager", None)._tools) if hasattr(getattr(mcp, "_tool_manager", None), "_tools") else "?"
    sys.stderr.write(
        f"[forensics_mcp] profile={ACTIVE_PROFILES} → 可见 {remaining} 个工具, "
        f"隐藏 {removed} 个\n"
    )


# ---------------------------------------------------------------- 启动

if __name__ == "__main__":
    Path(TMP_DIR).mkdir(parents=True, exist_ok=True)
    _apply_profile_filter()
    active_desc = "; ".join(
        f"{p}({', '.join(PROFILES[p]['tools'])})" for p in ACTIVE_PROFILES if p in PROFILES
    )
    sys.stderr.write(f"[forensics_mcp] profiles={ACTIVE_PROFILES}\n")
    sys.stderr.write(f"[forensics_mcp] {active_desc}\n")
    sys.stderr.flush()
    mcp.run()
