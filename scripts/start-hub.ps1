# Start Cici Hub daemon (if not running) and open AgentUI via --adapter hub
# Usage: powershell -ExecutionPolicy Bypass -File scripts\start-hub.ps1 [-Port 8787] [-Token T] [-Session ID] [-NoTui] [-Workdir PATH]
param([int]$Port = 8787, [string]$Token = '', [string]$Session = '', [switch]$NoTui, [string]$Workdir = '.', [switch]$NoPause)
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
$py = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { $py = 'python' }
$base = "http://127.0.0.1:$Port"
$headers = @{}
if ($Token) { $headers['Authorization'] = "Bearer $Token" }
function Get-HubHealth {
    try {
        if ($Token) { $r = Invoke-WebRequest -UseBasicParsing -Uri "$base/api/health" -Headers $headers -TimeoutSec 2 }
        else { $r = Invoke-WebRequest -UseBasicParsing -Uri "$base/api/health" -TimeoutSec 2 }
        if ($r.StatusCode -ne 200) { return $null }
        return ($r.Content | ConvertFrom-Json)
    } catch { return $null }
}
function Get-LocalHubVersion {
    try {
        Push-Location $Root
        $v = & $py -c "import cici_hub; print(cici_hub.__version__)" 2>$null
        Pop-Location
        if ($v) { return "$v".Trim() }
    } catch { }
    return ''
}
$localVer = Get-LocalHubVersion
$h = Get-HubHealth
# existing daemon version != local code version (e.g. upgraded from v0.2): stop the old one, start new
if ($h -and $localVer -and ("$($h.version)" -ne $localVer)) {
    Write-Host ((_u '5qOA5rWL5Yiw5pen54mIIGh1YiBkYWVtb24gdg==') + $h.version + (_u '77yI5pys5ZywIHY=') + $localVer + (_u '77yJ4oaSIOmHjeWQryBkYWVtb24=')) -ForegroundColor Yellow
    try { Stop-Process -Id ([int]$h.pid) -Force -ErrorAction SilentlyContinue } catch { }
    for ($i = 0; $i -lt 20; $i++) { Start-Sleep -Milliseconds 200; if (-not (Get-HubHealth)) { break } }
    $h = $null
}
if (-not $h) {
    Write-Host (_u '5q2j5Zyo5ZCv5YqoIENpY2kgSHViIOKApg==') -ForegroundColor DarkGray
    $hubArgs = @('-m', 'cici_hub', 'serve', '--port', "$Port")
    if ($Token) { $hubArgs += @('--token', $Token) }
    Start-Process -FilePath $py -ArgumentList $hubArgs -WorkingDirectory $Root -WindowStyle Hidden | Out-Null
    for ($i = 0; $i -lt 30; $i++) { Start-Sleep -Milliseconds 400; $h = Get-HubHealth; if ($h) { break } }
    if (-not $h) { Write-Host (_u 'Q2ljaSBIdWIg5pyq5bCx57uq77yI5ZCv5Yqo5aSx6LSl77yJ4oCU4oCUIOajgOafpSBQeXRob24gLyDnq6/lj6PmmK/lkKbooqvljaDnlKg=') -ForegroundColor Red; exit 1 }
}
$verTxt = if ($h -and $h.version) { " v$($h.version)" } else { '' }
Write-Host ((_u 'Q2ljaSBIdWIg5bey5bCx57uq77ya') + $base + $verTxt) -ForegroundColor Green
if (-not $NoTui) {
    $tui = @('-m', 'hub_tui', '--hub', $base, '--workspace', $Workdir)
    if ($Token) { $tui += @('--hub-token', $Token) }
    if ($Session) { $tui += @('--session', $Session) }
    Set-Location (Join-Path $Root 'cici_agentui')
    & $py @tui
    exit $LASTEXITCODE
}
Write-Host (_u '5o+Q56S677ya5YqgIC1Ob1R1aSDlj6rotbcgZGFlbW9u77ybLVRva2VuIOS4jiBodWIgdG9rZW4g5LiA6Ie0') -ForegroundColor DarkGray

} catch {
    Write-Host ((_u 'W3hdIOWHuumUme+8mg==') + $_.Exception.Message) -ForegroundColor Red
    exit 1
} finally {
    Wait-IfExplorer
}
