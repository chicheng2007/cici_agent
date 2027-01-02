# Single-line installer (slim by default = ctf + cici_agentui + scripts; components selectable):
#   powershell -c "irm https://raw.githubusercontent.com/chicheng2007/cici-harness/main/scripts/install.ps1 | iex"
# With tests: irm ... -OutFile install.ps1, then powershell -File install.ps1 -Test
# Skip desktop shortcut: add -NoShortcut (CI / server)
# Full install (whole repo): add -Full
# Pick components: -With cici_lite,docs,tests  or  -Only ctf,cici_lite  (ctf/cici_agentui/scripts always included)
# Slim + Cici-core v2.0.0: -WithCore (same as -With core)
# Interactive: run in a console without component switches to be prompted (Enter = default slim).
# Idempotent: use current dir if it is the repo; else clone/update $env:CICI_DIR (default %USERPROFILE%\cici-harness; keeps old cici_agent if present).
param([switch]$Test, [switch]$NoShortcut, [switch]$WithCore, [switch]$Full,
      [string]$Only = '', [string]$With = '', [switch]$Help, [switch]$NoPause)
$ErrorActionPreference = 'Stop'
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

try {


$All = @('ctf','scripts','cici_agentui','cici_lite','cici_sandbox','core','docs','tests','forensics-kit')
$Default = @('ctf','cici_agentui','scripts')

if ($Help) {
    Write-Host (_u '55So5rOVOiBpbnN0YWxsLnBzMSBbLVRlc3RdIFstTm9TaG9ydGN1dF0gWy1GdWxsXSBbLU9ubHkgYSxiLGNdIFstV2l0aCBhLGIsY10gWy1XaXRoQ29yZV3vvIgtSGVscCDmiZPljbDvvIk='); Write-Host (_u '57uE5Lu2OiBjdGYgY2ljaV9hZ2VudHVpIHNjcmlwdHMgY2ljaV9saXRlIGNpY2lfc2FuZGJveCBjb3JlIGRvY3MgdGVzdHMgZm9yZW5zaWNzLWtpdO+8iGN0Zi9jaWNpX2FnZW50dWkvc2NyaXB0cyDlv4Xoo4XvvJtjb3JlIOaMhyBjb3JlL0NpY2ktY29yZS12Mi4wLjDvvIk='); Write-Host (_u '6buY6K6k57K+566AOiBjdGYgY2ljaV9hZ2VudHVpIHNjcmlwdHPvvIjnuqYgNk1C77yJ'); exit 0
}

# Interactive component choice (numbered menu; only in a console with no component switches)
$Optional = @('cici_lite','cici_sandbox','core','docs','tests','forensics-kit')
if (-not $Full -and -not $WithCore -and -not $Only -and -not $With) {
    Write-Host (_u '57K+566A5a6J6KOF77yI6buY6K6k77yJ5b+F6KOF77yaY3Rm77yIQ1RGIOeJiCBDaWNp77yJwrcgY2ljaV9hZ2VudHVp77yIVFVJ77yJwrcgc2NyaXB0c++8iOWQr+WKqC/lronoo4XohJrmnKzvvIk=')
    Write-Host (_u '5Y+v6YCJ57uE5Lu277ya')
    $desc = @('TGl0Ze+8muaegeeugOWNleW3peWFt+Wkmui9ruWvueivne+8iFJFUEwgLyDlj6/pgIkgVFVJ77yJ','RG9ja2VyIOS7u+WKoeaymeeusQ==','Q2ljaS1jb3JlIHYyLjAuMCDlhoXmoLjmupDnoIE=','5bel56iL5paH5qGj','Y3RmIOa1i+ivle+8iDYyNiArIDM3M++8iQ==','5Y+W6K+B54mI5bel56iL5YyF')
    for ($i = 0; $i -lt $Optional.Count; $i++) {
        Write-Host ("  [{0}] {1,-14} {2}" -f ($i + 1), $Optional[$i], (_u $desc[$i]))
    }
    $picked = $null
    while ($null -eq $picked -and -not $Full) {
        $ans = Read-Host (_u '6KaB6KOF5ZOq5Lqb5Y+v6YCJ57uE5Lu277yf77yI57yW5Y+377yM56m65qC8L+mAl+WPt+WIhumalOWmgiAxIDMgNu+8m2E95YWo6YeP77yb5Zue6L2mPeWPquimgeW/heijheeyvueugO+8iQ==')
        if ($null -eq $ans) { $ans = '' }
        $ans = "$ans".Trim()
        if (-not $ans) { $picked = @(); break }
        $tokens = @($ans -split '[\s,]+' | Where-Object { $_ })
        if ($tokens.Count -eq 1 -and @('a','all','--all','--full','-full') -contains $tokens[0].ToLower()) { $Full = $true; break }
        $names = @()
        $bad = $false
        foreach ($t in $tokens) {
            $n = 0
            if ([int]::TryParse($t, [ref]$n) -and $n -ge 1 -and $n -le $Optional.Count) { $names += $Optional[$n - 1] }
            else { $bad = $true }
        }
        if (-not $bad -and $names.Count -gt 0) { $picked = $names; break }
        Write-Host ((_u '5peg5pWI6L6T5YWl77yM6YeN5p2l77ya') + $ans) -ForegroundColor Yellow
    }
    if (-not $Full -and $picked -and $picked.Count -gt 0) { $With = ($picked -join ',') }
}

# Resolve final component list
$Sel = @()
if (-not $Full) {
    $wanted = if ($Only) { $Only } else {
        $base = @($Default)
        if ($With) { $base += ($With -split ',') }
        ($base -join ',')
    }
    $list = @('ctf','cici_agentui','scripts')
    foreach ($c in ($wanted -split ',')) {
        $c = "$c".Trim()
        if (-not $c) { continue }
        if ($All -notcontains $c) {
            Write-Host ((_u '5pyq55+l57uE5Lu2OiA=') + $c + ' (' + (_u '5Y+v6YCJOiA=') + ($All -join ',') + ')') -ForegroundColor Red
            exit 2
        }
        if ($list -notcontains $c) { $list += $c }
    }
    if ($WithCore -and ($list -notcontains 'core')) { $list += 'core' }
    $Sel = $list
}

function Get-SparsePaths([string[]]$items) {
    $out = @()
    foreach ($c in $items) { if ($c -eq 'core') { $out += 'core/Cici-core-v2.0.0' } else { $out += $c } }
    return $out
}

function Set-Sparse([string]$dir) {
    if ($Full) { & git -C $dir sparse-checkout disable 2>$null; return }
    $paths = Get-SparsePaths $Sel
    & git -C $dir config core.sparseCheckoutCone true 2>$null
    & git -C $dir sparse-checkout set @paths 2>$null
}

# Check git / Python >= 3.10
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Host (_u '6ZyA6KaBIGdpdO+8mmh0dHBzOi8vZ2l0LXNjbS5jb20vZG93bmxvYWRz') -ForegroundColor Red; exit 1
}
$py = $null
foreach ($c in @('python', 'py')) {
    if (-not (Get-Command $c -ErrorAction SilentlyContinue)) { continue }
    $v = & $c -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
    if ($LASTEXITCODE -eq 0 -and $v) {
        $maj, $min = $v.Trim().Split('.')
        if ([int]$maj -ge 3 -and [int]$min -ge 10) { $py = $c; break }
    }
}
if (-not $py) { Write-Host (_u '6ZyA6KaBIFB5dGhvbiA+PSAzLjEw77yI6K+VIHB5dGhvbiAvIHB577yJ') -ForegroundColor Red; exit 1 }

# 1) Locate repo: use cwd if it is the repo; else clone/update CICI_DIR (default %USERPROFILE%\cici_agent)
if (Test-Path 'ctf\cici\__init__.py') {
    $Dir = (Get-Location).Path
} else {
    if ($env:CICI_DIR) { $Dir = $env:CICI_DIR } else {
        # default dir renamed cici-harness; keep old cici_agent if it already exists (do not install twice)
        $oldDir = Join-Path $env:USERPROFILE 'cici_agent'
        $newDir = Join-Path $env:USERPROFILE 'cici-harness'
        if ((Test-Path (Join-Path $oldDir '.git')) -and -not (Test-Path (Join-Path $newDir '.git'))) { $Dir = $oldDir } else { $Dir = $newDir }
    }
    if (Test-Path (Join-Path $Dir '.git')) {
        Write-Host ((_u '5pu05paw5bey5pyJ5LuT5bqT77ya') + $Dir)
        & git -C $Dir pull --ff-only
        if ($LASTEXITCODE -ne 0) { Write-Host (_u 'Z2l0IHB1bGwg5aSx6LSl') -ForegroundColor Red; exit 1 }
        $sparseOn = $false
        & git -C $Dir sparse-checkout list *> $null
        if ($LASTEXITCODE -eq 0) { $sparseOn = $true }
        if ($Full -or $sparseOn) { Set-Sparse $Dir }
    } elseif (Test-Path $Dir) {
        Write-Host ((_u 'W3hdIA==') + $Dir + (_u 'IOW3suWtmOWcqOS9huS4jeaYryBnaXQg5LuT5bqT77yb6K+36K6+572uIENJQ0lfRElSIOaMh+WQkeWIq+eahOebruW9lQ==')) -ForegroundColor Red; exit 1
    } else {
        $parent = Split-Path -Parent $Dir
        if ($parent -and -not (Test-Path $parent)) { New-Item -ItemType Directory -Force $parent | Out-Null }
        & git clone --depth 1 --filter=blob:none --sparse https://github.com/chicheng2007/cici-harness.git $Dir
        if ($LASTEXITCODE -ne 0) { & git clone --depth 1 https://github.com/chicheng2007/cici-harness.git $Dir }
        if ($LASTEXITCODE -ne 0) { Write-Host (_u 'Z2l0IGNsb25lIOWksei0pe+8iOe9kee7nO+8n++8iQ==') -ForegroundColor Red; exit 1 }
        Set-Sparse $Dir
    }
}

# 2) Prepare (.venv + deps + ctf/.env); pass -Test through to setup
Set-Location $Dir
if ($Full) { Write-Host (_u '5a6J6KOF6IyD5Zu077ya5YWo6YeP77yI5pW05LuT5bqT77yJ') -ForegroundColor Green }
else { Write-Host ((_u '5a6J6KOF6IyD5Zu077ya57K+566AIA==') + ($Sel -join ' ')) -ForegroundColor Green }
$setup = Join-Path $Dir 'scripts\setup.ps1'
if ($Test) { & $setup -Test -NoShortcut:$NoShortcut } else { & $setup -NoShortcut:$NoShortcut }
if ($LASTEXITCODE -ne 0) { exit 1 }

Write-Host (_u '5a6M5oiQ44CC5LiL5LiA5q2l77ya5aGrIGN0ZlwuZW52IOeahCBERUVQU0VFS19BUElfS0VZ77yb6LeRIHB5dGhvbiAtbSBjaWNpIHJ1biBjaGFsbGVuZ2VzXG1pc2MxIC0taGludCBBIC0tZHJ577yI5oiWIHNjcmlwdHMvc3RhcnQtdHVpLnBzMe+8iQ==')

} catch {
    Write-Host ((_u 'W3hdIOWHuumUme+8mg==') + $_.Exception.Message) -ForegroundColor Red
    exit 1
} finally {
    Wait-IfExplorer
}
