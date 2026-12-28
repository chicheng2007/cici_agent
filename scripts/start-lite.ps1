# Start Cici Lite (REPL by default; -Tui uses optional Textual TUI)
# Usage: powershell -ExecutionPolicy Bypass -File scripts\start-lite.ps1 [-Tui] [-Workdir PATH] [-Model NAME]
param([switch]$Tui, [string]$Workdir = '.', [string]$Model = '', [switch]$NoPause)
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
$Root = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path "$Root\cici_lite\__init__.py")) {
    Write-Host (_u '57y65bCRIGNpY2lfbGl0ZS8g4oCU4oCUIOWFiOi/kOihjCBzY3JpcHRzXHNldHVwLnBzMSDmiJYgZ2l0IHNwYXJzZS1jaGVja291dCBhZGQgY2ljaV9saXRl') -ForegroundColor Red; exit 1
}
$py = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { $py = 'python' }
Set-Location $Root
$a = @('-m', 'cici_lite', '--workdir', $Workdir)
if ($Model) { $a += @('--model', $Model) }
if ($Tui) { $a += '--tui' }
& $py @a
exit $LASTEXITCODE

} catch {
    Write-Host ((_u 'W3hdIOWHuumUme+8mg==') + $_.Exception.Message) -ForegroundColor Red
    exit 1
} finally {
    Wait-IfExplorer
}
