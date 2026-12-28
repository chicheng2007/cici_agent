# Usage: powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 [-Test] [-NoVenv] [-NoShortcut]
param([switch]$Test, [switch]$NoVenv, [switch]$NoShortcut, [switch]$NoPause)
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

$Root = Split-Path -Parent $PSScriptRoot          # parent of scripts/ = repo root

# 1) Find Python >= 3.10 (python, then py)
$py = $null
foreach ($c in @('python', 'py')) {
    if (-not (Get-Command $c -ErrorAction SilentlyContinue)) { continue }
    $v = & $c -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
    if ($LASTEXITCODE -eq 0 -and $v) {
        $maj, $min = $v.Trim().Split('.')
        if ([int]$maj -ge 3 -and [int]$min -ge 10) { $py = $c; break }
    }
}
if (-not $py) { Write-Host (_u 'W3hdIOmcgOimgSBQeXRob24gPj0gMy4xMO+8iOivlei/hyBweXRob24gLyBwee+8iQ==') -ForegroundColor Red; exit 1 }

# 2) .venv
if ($NoVenv) { $run = $py }
else {
    if (-not (Test-Path "$Root\.venv\Scripts\python.exe")) { & $py -m venv "$Root\.venv" }
    $run = "$Root\.venv\Scripts\python.exe"
}

# 3) Dependencies
& $run -m pip install -q -r "$Root\ctf\requirements.txt" -r "$Root\cici_agentui\requirements.txt" pytest
if ($LASTEXITCODE -ne 0) { exit 1 }

# 4) ctf\.env
if (-not (Test-Path "$Root\ctf\.env")) {
    Copy-Item "$Root\ctf\.env.example" "$Root\ctf\.env"
    Write-Host (_u 'WypdIOW3sueUn+aIkCBjdGZcLmVudiDigJTigJQg5aGrIERFRVBTRUVLX0FQSV9LRVnvvIhEZWVwU2VlayDlrpjmlrnvvInmiJYgUVdFTl9BUElfS0VZ77yI55m+54K877yJ77yb6KeBIGN0Zi9SRUFETUUubWTjgIxBUEkga2V5IOiuvue9ruOAjQ==') -ForegroundColor Yellow
}

# 5) -Test: per-project suites + ctf tests/ (PTY tests skip on Windows; judge by exit code, not counts)
if ($Test) {
    if (-not (Test-Path "$Root\tests\ctf\unit")) {
        & git -C $Root rev-parse --is-inside-work-tree 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { & git -C $Root sparse-checkout add tests 2>$null | Out-Null }
    }
    $fail = $false
    # Per-project suites (present in slim install too)
    if (Test-Path "$Root\cici_agentui\tests") {
        Push-Location "$Root\cici_agentui"; & $run -m pytest tests -q; if ($LASTEXITCODE) { $fail = $true }; Pop-Location
    }
    foreach ($proj in @('cici_lite', 'cici_hub', 'cici_sandbox')) {
        if (Test-Path "$Root\$proj\tests") {
            Push-Location $Root; & $run -m pytest "$proj\tests" -q; if ($LASTEXITCODE) { $fail = $true }; Pop-Location
        }
    }
    # ctf suites live in tests/ (slim install may omit them)
    if (Test-Path "$Root\tests\ctf\unit") {
        Push-Location "$Root\ctf"; & $run -m unittest discover -s ..\tests\ctf\unit; if ($LASTEXITCODE) { $fail = $true }; Pop-Location
        Push-Location $Root;       & $run -m pytest tests\ctf\legacy -q;           if ($LASTEXITCODE) { $fail = $true }; Pop-Location
    } else {
        Write-Host (_u '5rKh5om+5YiwIHRlc3RzL++8iOeyvueugOWuieijheS4jeWQqyBjdGYg5rWL6K+V77yJ4oCU4oCUIOW3sui3s+i/hyBjdGYgdW5pdC9sZWdhY3nvvJvopoHot5HlhYjvvJpnaXQgc3BhcnNlLWNoZWNrb3V0IGFkZCB0ZXN0cw==') -ForegroundColor DarkGray
    }
    if ($fail) { Write-Host (_u 'W3hdIOaciea1i+ivleWksei0pQ==') -ForegroundColor Red; exit 1 }
    Write-Host (_u 'W29rXSDmtYvor5Xlhajov4c=') -ForegroundColor Green
}
# 6) Desktop shortcuts (cici icon; one per installed entry point; -NoShortcut skips)
if (-not $NoShortcut) {
    try {
        $iconDir = Join-Path $Root 'cici_agentui\assets'
        $iconDefault = Join-Path $iconDir 'cici-icon.ico'
        # Desktop dir: Desktop -> DesktopDirectory -> %USERPROFILE%\Desktop
        # (GetFolderPath can return "" -> Join-Path would drop the .lnk into cwd; guard against that)
        $desk = [Environment]::GetFolderPath('Desktop')
        if (-not $desk) { $desk = [Environment]::GetFolderPath('DesktopDirectory') }
        if (-not $desk -and $env:USERPROFILE) { $desk = Join-Path $env:USERPROFILE 'Desktop' }
        if ($desk -and -not (Test-Path -LiteralPath $desk)) { New-Item -ItemType Directory -Force $desk | Out-Null }
        if (-not $desk -or -not (Test-Path -LiteralPath $desk)) {
            Write-Host (_u 'W3hdIOaJvuS4jeWIsOahjOmdouebruW9lSDigJTigJQg5YqgIC1Ob1Nob3J0Y3V0IOi3s+i/h++8jOaIluaJi+WKqOWcqOahjOmdouW7uuW/q+aNt+aWueW8jw==') -ForegroundColor Red
        } else {
            $ws = New-Object -ComObject WScript.Shell
            $ps = Join-Path $PSHOME 'powershell.exe'
            if (-not (Test-Path -LiteralPath $ps)) { $ps = 'powershell.exe' }
            $entries = @()
            if (Test-Path "$Root\cici_agentui\agentui\__init__.py") {
                $entries += @{ Name = 'Cici TUI';  Script = 'start-tui.ps1';  Desc = 'Cici TUI';  Icon = 'cici-icon-tui.ico' }
            }
            if (Test-Path "$Root\cici_lite\__init__.py") {
                $entries += @{ Name = 'Cici Lite'; Script = 'start-lite.ps1'; Desc = 'Cici Lite'; Icon = 'cici-icon-lite.ico' }
            }
            if (Test-Path "$Root\cici_hub\__init__.py") {
                $entries += @{ Name = 'Cici Hub';  Script = 'start-hub.ps1';  Desc = 'Cici Hub';  Icon = 'cici-icon-hub.ico' }
            }
            foreach ($e in $entries) {
                try {
                    $lnkPath = Join-Path $desk ($e.Name + '.lnk')
                    $lnk = $ws.CreateShortcut($lnkPath)
                    $lnk.TargetPath = $ps
                    $lnk.Arguments = "-ExecutionPolicy Bypass -NoProfile -File `"$Root\scripts\$($e.Script)`""
                    $lnk.WorkingDirectory = $Root
                    $lnk.Description = $e.Desc
                    $icon = Join-Path $iconDir $e.Icon
                    if (-not (Test-Path -LiteralPath $icon)) { $icon = $iconDefault }
                    if (Test-Path -LiteralPath $icon) { $lnk.IconLocation = "$icon,0" }
                    $lnk.Save()
                    Write-Host ((_u 'W29rXSDmoYzpnaLlv6vmjbfmlrnlvI/vvJo=') + $lnkPath)
                } catch {
                    Write-Host ((_u '[x] ') + $e.Name + (_u 'IOW/q+aNt+aWueW8j+WIm+W7uuWksei0pe+8mg==') + $_.Exception.Message) -ForegroundColor Red
                    # COM .lnk failed -> fallback: drop a .bat launcher on the desktop
                    try {
                        $batPath = Join-Path $desk ($e.Name + '.bat')
                        $batBody = "@echo off`r`nstart `"$($e.Name)`" `"$ps`" -ExecutionPolicy Bypass -NoProfile -File `"$Root\scripts\$($e.Script)`"`r`n"
                        Set-Content -LiteralPath $batPath -Value $batBody -Encoding ASCII
                        Write-Host ((_u '[ok] ') + $batPath + (_u '77yI5bey5pS555So5qGM6Z2iIC5iYXQg5YWc5bqV77yJ')) -ForegroundColor Yellow
                    } catch { }
                }
            }
            Write-Host (_u '5pen55qEIENpY2kgVFVJLmJhdCDlj6/liKDvvJvoo4XkuoYgY2ljaV9saXRlIC8gY2ljaV9odWIg55qE6K+d5Y+m5pyJIENpY2kgTGl0ZS5sbmsgLyBDaWNpIEh1Yi5sbmvvvIjpg73mjIflkJEgc2NyaXB0c1xzdGFydC0qLnBzMe+8iQ==') -ForegroundColor DarkGray
        }
    } catch {
        Write-Host ((_u 'W3hdIOiHquWKqOW7uuahjOmdouW/q+aNt+aWueW8j+Wksei0pe+8mg==') + $_.Exception.Message) -ForegroundColor Yellow
    }
}
Write-Host ((_u 'CuS4i+S4gOatpe+8mjEpIOWhqyBjdGZcLmVudiDnmoQgREVFUFNFRUtfQVBJX0tFWSAgMikgc2NyaXB0c1xzdGFydC10dWkucHMxICAzKSBjZCBjdGY7IA==') + $run + (_u 'IC1tIGNpY2kgcnVuIGNoYWxsZW5nZXNcbWlzYzEgLS1oaW50IEE='))

} catch {
    Write-Host ((_u 'W3hdIOWHuumUme+8mg==') + $_.Exception.Message) -ForegroundColor Red
    exit 1
} finally {
    Wait-IfExplorer
}
