# 用法: powershell -ExecutionPolicy Bypass -File scripts\start-tui.ps1 [-Model deepseek-flash] [-Workdir <目录>] [-Multi <N>]
param(
    [string]$Model = 'deepseek-flash',
    [string]$Workdir = (Join-Path $env:USERPROFILE 'cici-workspace'),
    [int]$Multi = 0
)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot

# python：优先 .venv，其次系统
$py = "$Root\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = 'python' }

New-Item -ItemType Directory -Force $Workdir | Out-Null
# shlex.split 会吃反斜杠 → 传给 --backend 的路径一律正斜杠 + 引号
$wd  = $Workdir -replace '\\', '/'
$pyA = $py -replace '\\', '/'
$backend = "`"$pyA`" -m cici bridge --workdir `"$wd`" --model $Model"
if ($Multi -gt 0) { $backend += " --multi $Multi" }

Push-Location "$Root\cici_agentui"
& $py -m agentui --adapter cici --backend $backend
$code = $LASTEXITCODE
Pop-Location
if ($code -ne 0) { pause }
