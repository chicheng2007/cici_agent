# Usage: powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 [-Test] [-NoVenv] [-NoShortcut]
param([switch]$Test, [switch]$NoVenv, [switch]$NoShortcut)
$ErrorActionPreference = 'Stop'
# _u decodes UTF-8 text from base64 so this script stays pure ASCII (PS 5.1 / GBK safe)
function _u([string]$b64) { [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($b64)) }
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
# 6) Desktop shortcut (with cici icon; -NoShortcut skips)
if (-not $NoShortcut) {
    $icon = Join-Path $Root 'cici_agentui\assets\cici-icon.ico'
    $lnkPath = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Cici TUI.lnk'
    $ws = New-Object -ComObject WScript.Shell
    $lnk = $ws.CreateShortcut($lnkPath)
    $ps = Join-Path $PSHOME 'powershell.exe'
    $lnk.TargetPath = if (Test-Path $ps) { $ps } else { 'powershell.exe' }
    $lnk.Arguments = "-ExecutionPolicy Bypass -NoProfile -File `"$Root\scripts\start-tui.ps1`""
    $lnk.WorkingDirectory = $Root
    $lnk.Description = 'Cici TUI'
    if (Test-Path $icon) { $lnk.IconLocation = "$icon,0" }
    $lnk.Save()
    Write-Host ((_u 'W29rXSDmoYzpnaLlv6vmjbfmlrnlvI/vvJo=') + $lnkPath)
    Write-Host (_u 'WypdIOaXp+eahOahjOmdoiBDaWNpIFRVSS5iYXQg5Y+v5Yig77yM55So5paw55qEIENpY2kgVFVJLmxuaw==') -ForegroundColor DarkGray
}
Write-Host ((_u 'CuS4i+S4gOatpe+8mjEpIOWhqyBjdGZcLmVudiDnmoQgREVFUFNFRUtfQVBJX0tFWSAgMikgc2NyaXB0c1xzdGFydC10dWkucHMxICAzKSBjZCBjdGY7IA==') + $run + (_u 'IC1tIGNpY2kgcnVuIGNoYWxsZW5nZXNcbWlzYzEgLS1oaW50IEE='))
