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

# Windows Terminal relaunch: if not inside WT and wt.exe is found -> Start-Process a WT window and exit;
# otherwise (not found / failed / not launched via -File) just run in this window, no error popup.
# Why Start-Process: on Win10 PowerShell 5.1 the Store app-execution alias wt.exe launched via `& wt`
# often leaves $LASTEXITCODE unset -> old check misread it as failure and stayed in the classic window.
function Find-Wt {
    $cands = @()
    if ($env:LOCALAPPDATA) { $cands += (Join-Path $env:LOCALAPPDATA 'Microsoft\WindowsApps\wt.exe') }
    $cmd = Get-Command wt.exe -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source) { $cands += $cmd.Source }
    if ($env:ProgramFiles) { $cands += (Join-Path $env:ProgramFiles 'WindowsApps\wt.exe') }
    foreach ($c in $cands) {
        if ($c -and (Test-Path -LiteralPath $c)) { return $c }
    }
    return $null
}
if (-not $NoWt -and -not $env:WT_SESSION -and -not $env:WT_PROFILE_ID -and -not $env:CICI_NO_WT -and $PSCommandPath) {
    $wt = Find-Wt
    if ($wt) {
        try {
            $psExe = (Get-Process -Id $PID).Path
            if (-not $psExe) { $psExe = Join-Path $PSHOME 'powershell.exe' }
            $q = { param($x) '"' + ((("$x") -replace '"', '\"')) + '"' }
            $parts = @((& $q $psExe), '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (& $q $PSCommandPath),
                       '-Model', (& $q $Model), '-Workdir', (& $q $Workdir))
            if ($Multi -gt 0) { $parts += @('-Multi', "$Multi") }
            Start-Process -FilePath $wt -ArgumentList ($parts -join ' ') -WorkingDirectory $Root | Out-Null
            $WtHandoff = $true
            exit 0
        } catch { }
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
