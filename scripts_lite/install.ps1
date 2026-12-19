# ctf_lite 的单行安装器：
#   powershell -c "irm https://raw.githubusercontent.com/chicheng2007/cici_agent/main/scripts_lite/install.ps1 | iex"
# 幂等：当前目录已是仓库就用它；否则 clone / 更新到 $env:CICI_DIR（默认 %USERPROFILE%\cici_agent）。
$ErrorActionPreference = 'Stop'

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

if (Test-Path 'ctf_lite\cici\__init__.py') {
    $Dir = (Get-Location).Path
} else {
    if ($env:CICI_DIR) { $Dir = $env:CICI_DIR } else { $Dir = Join-Path $env:USERPROFILE 'cici_agent' }
    if (Test-Path (Join-Path $Dir '.git')) {
        Write-Host "[*] 更新已有仓库：$Dir"
        & git -C $Dir pull --ff-only
        if ($LASTEXITCODE -ne 0) { Write-Host '[x] git pull 失败' -ForegroundColor Red; exit 1 }
    } elseif (Test-Path $Dir) {
        Write-Host "[x] $Dir 已存在但不是 git 仓库；请设置 CICI_DIR 指向别的目录" -ForegroundColor Red; exit 1
    } else {
        $parent = Split-Path -Parent $Dir
        if ($parent -and -not (Test-Path $parent)) { New-Item -ItemType Directory -Force $parent | Out-Null }
        & git clone --depth 1 https://github.com/chicheng2007/cici_agent.git $Dir
        if ($LASTEXITCODE -ne 0) { Write-Host '[x] git clone 失败（网络？）' -ForegroundColor Red; exit 1 }
    }
}

Set-Location $Dir
& (Join-Path $Dir 'scripts_lite\setup.ps1')
if ($LASTEXITCODE -ne 0) { exit 1 }
Write-Host '[ok] ctf_lite 就绪：scripts_lite\start-tui.ps1 起 TUI；cd ctf_lite; python -m cici run challenges\misc1 --hint A --dry'
