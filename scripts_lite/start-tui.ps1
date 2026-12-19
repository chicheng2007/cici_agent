# ctf_lite 的 TUI：powershell -ExecutionPolicy Bypass -File scripts_lite\start-tui.ps1 [-Model deepseek-flash] [-Workdir <目录>]
param(
    [string]$Model = 'deepseek-flash',
    [string]$Workdir = (Join-Path $env:USERPROFILE 'cici-workspace')
)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Lite = Join-Path $Root 'ctf_lite'

$py = "$Root\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = 'python' }

New-Item -ItemType Directory -Force $Workdir | Out-Null
$wd  = $Workdir -replace '\\', '/'
$pyA = $py -replace '\\', '/'
$backend = "`"$pyA`" -m cici bridge --workdir `"$wd`" --model $Model"

Push-Location "$Root\cici_agentui"
& $py -m agentui --adapter cici --cwd "$Lite" --backend $backend
$code = $LASTEXITCODE
Pop-Location
if ($code -ne 0) { pause }
