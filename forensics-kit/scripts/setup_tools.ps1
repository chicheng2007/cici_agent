# setup_tools.ps1 — Windows 取证工具链安装
# 用法: powershell -ExecutionPolicy Bypass -File scripts/setup_tools.ps1
$ErrorActionPreference = "Continue"

function Log($m) { Write-Host "`n==> $m" -ForegroundColor Cyan }
function Ok($m)  { Write-Host "[ ok ] $m" -ForegroundColor Green }
function Warn($m){ Write-Host "[warn] $m" -ForegroundColor Yellow }

Log "检查 winget"
$hasWinget = $null -ne (Get-Command winget -ErrorAction SilentlyContinue)
if (-not $hasWinget) {
  Warn "未找到 winget，请手动安装下列工具（或在 WSL2 里跑 setup_tools.sh）："
  Write-Host "  - sleuthkit   https://github.com/sleuthkit/sleuthkit/releases"
  Write-Host "  - libewf     https://github.com/libyal/libewf/releases"
  Write-Host "  - Wireshark   https://www.wireshark.org/download.html"
  Write-Host "  - ExifTool    https://exiftool.org"
  Write-Host "  - 7-Zip       https://www.7-zip.org"
  Write-Host "  - FFmpeg      https://ffmpeg.org/download.html"
  Write-Host "  - Python 3.11 https://www.python.org/downloads/"
} else {
  Log "通过 winget 安装"
  $pkgs = @(
    @{ id = "SleuthKit.Sleuthkit"; name = "SleuthKit" },
    @{ id = "libyal.LibEWF";      name = "libewf" },
    @{ id = "WiresharkFoundation.Wireshark"; name = "Wireshark/tshark" },
    @{ id = "ExifTool.ExifTool";  name = "ExifTool" },
    @{ id = "7zip.7zip";          name = "7-Zip" },
    @{ id = "Gyan.FFmpeg";        name = "FFmpeg" }
  )
  foreach ($p in $pkgs) {
    Write-Host "  -> $($p.name)"
    winget install --id $p.id --silent --accept-package-agreements --accept-source-agreements 2>&1 | Out-Null
  }
}

Log "安装 Python 包"
$py = Get-Command python -ErrorAction SilentlyContinue
if ($py) {
  python -m pip install -q --upgrade pip
  python -m pip install -q mcp volatility3 plaso python-magic pycryptodome gmpy2 pyz3 pwntools
  Ok "Python 包已安装"
} else {
  Warn "未找到 python，请先安装 Python 3.11+ 并加入 PATH"
}

Log "校验安装结果"
foreach ($t in @("fls","mmls","icat","istat","ewfinfo","tshark","exiftool","7z","ffmpeg","strings")) {
  if (Get-Command $t -ErrorAction SilentlyContinue) { Ok $t }
  else { Warn "MISSING: $t  (加入 PATH 后重开终端)" }
}

Log "目录准备"
$Root = Split-Path -Parent $PSScriptRoot
foreach ($d in @("data\evidence","data\tmp","logs")) {
  New-Item -ItemType Directory -Force -Path (Join-Path $Root $d) | Out-Null
}
Ok "$Root\data\{evidence,tmp} 已就绪"

Write-Host @"

下一步:
  1. 把 E01 镜像放进 data\evidence\
  2. 起模型 (llama-server 或 Ollama，OpenAI 兼容端点 8080)
  3. 挂 MCP —— 见 README 第 2.3 节
  4. 校验答案: python scripts\validate_submit.py data\submit.jsonl
"@ -ForegroundColor Green
