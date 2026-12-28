# Start Cici Lite (REPL by default; -Tui uses optional Textual TUI)
# Usage: powershell -ExecutionPolicy Bypass -File scripts\start-lite.ps1 [-Tui] [-Workdir PATH] [-Model NAME]
param([switch]$Tui, [string]$Workdir = '.', [string]$Model = '')
$ErrorActionPreference = 'Stop'
# _u decodes UTF-8 text from base64 so this script stays pure ASCII (PS 5.1 / GBK safe)
function _u([string]$b64) { [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($b64)) }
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
