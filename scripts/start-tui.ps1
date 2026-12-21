# Usage: powershell -ExecutionPolicy Bypass -File scripts\start-tui.ps1 [-Model deepseek-flash] [-Workdir <dir>] [-Multi <N>] [-NoWt]
param(
    [string]$Model = 'deepseek-flash',
    [string]$Workdir = (Join-Path $env:USERPROFILE 'cici-workspace'),
    [int]$Multi = 0,
    [switch]$NoWt
)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot

# If not inside Windows Terminal and wt.exe is available -> relaunch via wt; fall back on failure
if (-not $NoWt -and -not $env:WT_SESSION -and -not $env:CICI_NO_WT) {
    $wt = Join-Path $env:LOCALAPPDATA 'Microsoft\WindowsApps\wt.exe'
    if (Test-Path $wt) {
        try {
            $psExe = (Get-Process -Id $PID).Path
            if (-not $psExe) { $psExe = 'powershell.exe' }
            $argList = @($psExe, '-ExecutionPolicy', 'Bypass', '-NoProfile', '-File', $PSCommandPath,
                         '-Model', $Model, '-Workdir', $Workdir)
            if ($Multi -gt 0) { $argList += @('-Multi', "$Multi") }
            & $wt @argList
            if ($LASTEXITCODE -eq 0) { exit 0 }   # wt took over -> close this classic window
        } catch { }
        # wt failed to launch (missing / exception / nonzero) -> continue in this window, no error popup
    }
}

# python: prefer .venv, then system python
$py = "$Root\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = 'python' }

New-Item -ItemType Directory -Force $Workdir | Out-Null
# shlex.split eats backslashes -> pass forward slashes + quotes to --backend
$wd  = $Workdir -replace '\\', '/'
$pyA = $py -replace '\\', '/'
$backend = "`"$pyA`" -m cici bridge --workdir `"$wd`" --model $Model"
if ($Multi -gt 0) { $backend += " --multi $Multi" }

Push-Location "$Root\cici_agentui"
& $py -m agentui --adapter cici --backend $backend
$code = $LASTEXITCODE
Pop-Location
if ($code -ne 0) { pause }
