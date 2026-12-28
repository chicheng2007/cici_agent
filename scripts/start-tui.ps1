# Usage: powershell -ExecutionPolicy Bypass -File scripts\start-tui.ps1 [-Model deepseek-flash] [-Workdir <dir>] [-Multi <N>] [-NoWt]
param(
    [string]$Model = 'deepseek-flash',
    [string]$Workdir = (Join-Path $env:USERPROFILE 'cici-workspace'),
    [int]$Multi = 0,
    [switch]$NoWt,
    [switch]$NoPause
)
# _u decodes UTF-8 text from base64 so this script stays pure ASCII (PS 5.1 / GBK safe)
function _u([string]$b64) { [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($b64)) }

# Keep the console window open when launched by Explorer "Run with PowerShell"
# (Explorer opens a console that closes the instant the script returns -> looks like a flash)
function Test-FromExplorer {
    try {
        $me = Get-CimInstance Win32_Process -Filter "ProcessId=$PID" -ErrorAction Stop
        $par = Get-CimInstance Win32_Process -Filter "ProcessId=$($me.ParentProcessId)" -ErrorAction Stop
        return ($par.Name -ieq 'explorer.exe')
    } catch { return $false }
}
function Wait-IfExplorer {
    if ($NoPause) { return }
    if (Test-FromExplorer) {
        Write-Host ''
        Read-Host (_u '5oyJ5Zue6L2m6ZSu5YWz6Zet56qX5Y+j') | Out-Null
    }
}

$WtHandoff = $false
try {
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
            if ($LASTEXITCODE -eq 0) { $WtHandoff = $true; exit 0 }   # wt took over -> close this classic window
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
if ($code -ne 0) { Write-Host ((_u '5ZCv5Yqo5aSx6LSl77yM6YCA5Ye656CBIA==') + $code) -ForegroundColor Red; exit $code }

} catch {
    Write-Host ((_u 'W3hdIOWHuumUme+8mg==') + $_.Exception.Message) -ForegroundColor Red
    exit 1
} finally {
    if (-not $WtHandoff) { Wait-IfExplorer }
}
