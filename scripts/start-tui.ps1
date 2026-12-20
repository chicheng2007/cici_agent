# 用法: powershell -ExecutionPolicy Bypass -File scripts\start-tui.ps1 [-Model deepseek-flash] [-Workdir <目录>] [-Multi <N>] [-NoWt]
param(
    [string]$Model = 'deepseek-flash',
    [string]$Workdir = (Join-Path $env:USERPROFILE 'cici-workspace'),
    [int]$Multi = 0,
    [switch]$NoWt
)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot

# 没在 Windows Terminal 里且 wt.exe 可用 → 用 wt 重开自己；拉起失败就原地降级继续跑
if (-not $NoWt -and -not $env:WT_SESSION -and -not $env:CICI_NO_WT) {
    $wt = Join-Path $env:LOCALAPPDATA 'Microsoft\WindowsApps\wt.exe'
    if (Test-Path $wt) {
        try {
            $argList = @('powershell.exe', '-ExecutionPolicy', 'Bypass', '-NoProfile',
                         '-File', $PSCommandPath,
                         '-Model', $Model, '-Workdir', $Workdir)
            if ($Multi -gt 0) { $argList += @('-Multi', "$Multi") }
            & $wt @argList
            if ($LASTEXITCODE -eq 0) { exit 0 }   # wt 已接手 → 当前经典窗口直接关掉
        } catch { }
        # wt 拉不起来（不存在 / 抛异常 / 非 0）→ 继续在当前窗口跑，不弹错
    }
}

# python：优先 .venv，其次系统
$py = "$Root\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = 'python' }

New-Item -ItemType Directory -Force $Workdir | Out-Null
# shlex.split 会吃反斜杠 → 传给 --backend 的路径一律正斜杠 + 引号
$wd  = $Workdir -replace '\\', '/'
$pyA = $py -replace '\\', '/'
$backend = "`"$pyA`" -m cici bridge --workdir `"$wd`" --model $Model"
if ($Multi -gt 0) { $backend += " --multi $Multi" }

Push-Location "$Root\cici_agentui"
& $py -m agentui --adapter cici --backend $backend
$code = $LASTEXITCODE
Pop-Location
if ($code -ne 0) { pause }
