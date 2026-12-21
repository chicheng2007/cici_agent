# Single-line installer:
#   powershell -c "irm https://raw.githubusercontent.com/chicheng2007/cici_agent/main/scripts/install.ps1 | iex"
# With tests: irm ... -OutFile install.ps1, then powershell -File install.ps1 -Test
# Skip desktop shortcut: add -NoShortcut (CI / server)
# Also fetch Cici-core v2.0.0: add -WithCore
# Idempotent: use current dir if it is the repo; else clone/update $env:CICI_DIR (default %USERPROFILE%\cici_agent).
param([switch]$Test, [switch]$NoShortcut, [switch]$WithCore)
$ErrorActionPreference = 'Stop'
# _u decodes UTF-8 text from base64 so this script stays pure ASCII (PS 5.1 / GBK safe)
function _u([string]$b64) { [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($b64)) }

# Check git / Python >= 3.10
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Host (_u 'W3hdIOmcgOimgSBnaXTvvJpodHRwczovL2dpdC1zY20uY29tL2Rvd25sb2Fkcw==') -ForegroundColor Red; exit 1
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
if (-not $py) { Write-Host (_u 'W3hdIOmcgOimgSBQeXRob24gPj0gMy4xMO+8iOivlei/hyBweXRob24gLyBwee+8iQ==') -ForegroundColor Red; exit 1 }

# 1) Locate repo: use cwd if it is the repo; else clone/update CICI_DIR (default %USERPROFILE%\cici_agent)
if (Test-Path 'ctf\cici\__init__.py') {
    $Dir = (Get-Location).Path
} else {
    if ($env:CICI_DIR) { $Dir = $env:CICI_DIR } else { $Dir = Join-Path $env:USERPROFILE 'cici_agent' }
    if (Test-Path (Join-Path $Dir '.git')) {
        Write-Host ((_u 'WypdIOabtOaWsOW3suacieS7k+W6k++8mg==') + $Dir)
        & git -C $Dir pull --ff-only
        if ($LASTEXITCODE -ne 0) { Write-Host (_u 'W3hdIGdpdCBwdWxsIOWksei0pQ==') -ForegroundColor Red; exit 1 }
        if ($WithCore) {
            & git -C $Dir config core.sparseCheckoutCone true 2>$null
            & git -C $Dir sparse-checkout add core/Cici-core-v2.0.0 2>$null
        }
    } elseif (Test-Path $Dir) {
        Write-Host ((_u 'W3hdIA==') + $Dir + (_u 'IOW3suWtmOWcqOS9huS4jeaYryBnaXQg5LuT5bqT77yb6K+36K6+572uIENJQ0lfRElSIOaMh+WQkeWIq+eahOebruW9lQ==')) -ForegroundColor Red; exit 1
    } else {
        $parent = Split-Path -Parent $Dir
        if ($parent -and -not (Test-Path $parent)) { New-Item -ItemType Directory -Force $parent | Out-Null }
        & git clone --depth 1 --filter=blob:none --sparse https://github.com/chicheng2007/cici_agent.git $Dir
        if ($LASTEXITCODE -ne 0) { & git clone --depth 1 https://github.com/chicheng2007/cici_agent.git $Dir }
        if ($LASTEXITCODE -ne 0) { Write-Host (_u 'W3hdIGdpdCBjbG9uZSDlpLHotKXvvIjnvZHnu5zvvJ/vvIk=') -ForegroundColor Red; exit 1 }
        & git -C $Dir config core.sparseCheckoutCone true
        if ($WithCore) {
            & git -C $Dir sparse-checkout set ctf cici_agentui scripts core/Cici-core-v2.0.0
        } else {
            & git -C $Dir sparse-checkout set ctf cici_agentui scripts
        }
    }
}

# 2) Prepare (.venv + deps + ctf/.env); pass -Test through to setup
Set-Location $Dir
$setup = Join-Path $Dir 'scripts\setup.ps1'
if ($Test) { & $setup -Test -NoShortcut:$NoShortcut } else { & $setup -NoShortcut:$NoShortcut }
if ($LASTEXITCODE -ne 0) { exit 1 }

Write-Host (_u 'W29rXSDkuIvkuIDmraXvvJrloasgY3RmXC5lbnYg55qEIERFRVBTRUVLX0FQSV9LRVkg4oaSIOi3kSBweXRob24gLW0gY2ljaSBydW4gY2hhbGxlbmdlc1xtaXNjMSAtLWhpbnQgQSAtLWRyee+8iOaIliBzY3JpcHRzL3N0YXJ0LXR1aS5wczHvvIk=')
