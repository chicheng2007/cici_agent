# 单行安装器：
#   powershell -c "irm https://raw.githubusercontent.com/chicheng2007/cici_agent/main/scripts/install.ps1 | iex"
# 带测试：先 irm ... -OutFile install.ps1，再 powershell -File install.ps1 -Test
# 跳过桌面快捷方式：加 -NoShortcut（CI / 服务端）
# 同时拉 Cici-core v2.0.0：加 -WithCore
# 幂等：当前目录已是仓库就用它；否则 clone / 更新到 $env:CICI_DIR（默认 %USERPROFILE%\cici_agent）。
param([switch]$Test, [switch]$NoShortcut, [switch]$WithCore)
$ErrorActionPreference = 'Stop'

# 检查 git / Python >= 3.10
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Host '[x] 需要 git：https://git-scm.com/downloads' -ForegroundColor Red; exit 1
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
if (-not $py) { Write-Host '[x] 需要 Python >= 3.10（试过 python / py）' -ForegroundColor Red; exit 1 }

# 1) 找仓库：当前目录已是仓库就用当前目录；否则用/更新 CICI_DIR（默认 %USERPROFILE%\cici_agent）
if (Test-Path 'ctf\cici\__init__.py') {
    $Dir = (Get-Location).Path
} else {
    if ($env:CICI_DIR) { $Dir = $env:CICI_DIR } else { $Dir = Join-Path $env:USERPROFILE 'cici_agent' }
    if (Test-Path (Join-Path $Dir '.git')) {
        Write-Host "[*] 更新已有仓库：$Dir"
        & git -C $Dir pull --ff-only
        if ($LASTEXITCODE -ne 0) { Write-Host '[x] git pull 失败' -ForegroundColor Red; exit 1 }
        if ($WithCore) {
            & git -C $Dir config core.sparseCheckoutCone true 2>$null
            & git -C $Dir sparse-checkout add core/Cici-core-v2.0.0 2>$null
        }
    } elseif (Test-Path $Dir) {
        Write-Host "[x] $Dir 已存在但不是 git 仓库；请设置 CICI_DIR 指向别的目录" -ForegroundColor Red; exit 1
    } else {
        $parent = Split-Path -Parent $Dir
        if ($parent -and -not (Test-Path $parent)) { New-Item -ItemType Directory -Force $parent | Out-Null }
        & git clone --depth 1 --filter=blob:none --sparse https://github.com/chicheng2007/cici_agent.git $Dir
        if ($LASTEXITCODE -ne 0) { & git clone --depth 1 https://github.com/chicheng2007/cici_agent.git $Dir }
        if ($LASTEXITCODE -ne 0) { Write-Host '[x] git clone 失败（网络？）' -ForegroundColor Red; exit 1 }
        & git -C $Dir config core.sparseCheckoutCone true
        if ($WithCore) {
            & git -C $Dir sparse-checkout set ctf cici_agentui scripts core/Cici-core-v2.0.0
        } else {
            & git -C $Dir sparse-checkout set ctf cici_agentui scripts
        }
    }
}

# 2) 准备（.venv + 依赖 + ctf/.env）；-Test 透传给 setup
Set-Location $Dir
$setup = Join-Path $Dir 'scripts\setup.ps1'
if ($Test) { & $setup -Test -NoShortcut:$NoShortcut } else { & $setup -NoShortcut:$NoShortcut }
if ($LASTEXITCODE -ne 0) { exit 1 }

Write-Host '[ok] 下一步：填 ctf\.env 的 DEEPSEEK_API_KEY → 跑 python -m cici run challenges\misc1 --hint A --dry（或 scripts/start-tui.ps1）'
