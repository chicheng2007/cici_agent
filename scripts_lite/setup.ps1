# ctf_lite 的一键准备：powershell -ExecutionPolicy Bypass -File scripts_lite\setup.ps1 [-NoVenv]
param([switch]$NoVenv)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Lite = Join-Path $Root 'ctf_lite'

$py = $null
foreach ($c in @('python', 'py')) {
    if (-not (Get-Command $c -ErrorAction SilentlyContinue)) { continue }
    $v = & $c -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
    if ($LASTEXITCODE -eq 0 -and $v) {
        $maj, $min = $v.Trim().Split('.')
        if ([int]$maj -ge 3 -and [int]$min -ge 10) { $py = $c; break }
    }
}
if (-not $py) { Write-Host '[x] 需要 Python >= 3.10（试过 python / py）' -ForegroundColor Red; exit 1 }

if ($NoVenv) { $run = $py }
else {
    if (-not (Test-Path "$Root\.venv\Scripts\python.exe")) { & $py -m venv "$Root\.venv" }
    $run = "$Root\.venv\Scripts\python.exe"
}

& $run -m pip install -q -r "$Lite\requirements.txt" -r "$Root\cici_agentui\requirements.txt"
if ($LASTEXITCODE -ne 0) { exit 1 }

if (-not (Test-Path "$Lite\.env")) {
    Copy-Item "$Lite\.env.example" "$Lite\.env"
    Write-Host '[*] 已生成 ctf_lite\.env —— 填 DEEPSEEK_API_KEY（也可直接复制 ctf\.env）' -ForegroundColor Yellow
}

& $run -c "import sys; sys.path.insert(0, r'$Lite'); import cici; print('[ok] ctf_lite', cici.__version__)"
Write-Host "[ok] 下一步: cd $Lite; $run -m cici run challenges\misc1 --hint A --dry"
