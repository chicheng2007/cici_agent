# 用法: powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 [-Test] [-NoVenv] [-NoShortcut]
param([switch]$Test, [switch]$NoVenv, [switch]$NoShortcut)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot          # scripts/ 的上一级 = 仓库根

# 1) 找 Python >= 3.10（先 python 再 py）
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

# 2) .venv
if ($NoVenv) { $run = $py }
else {
    if (-not (Test-Path "$Root\.venv\Scripts\python.exe")) { & $py -m venv "$Root\.venv" }
    $run = "$Root\.venv\Scripts\python.exe"
}

# 3) 依赖
& $run -m pip install -q -r "$Root\ctf\requirements.txt" -r "$Root\cici_agentui\requirements.txt" pytest
if ($LASTEXITCODE -ne 0) { exit 1 }

# 4) ctf\.env
if (-not (Test-Path "$Root\ctf\.env")) {
    Copy-Item "$Root\ctf\.env.example" "$Root\ctf\.env"
    Write-Host '[*] 已生成 ctf\.env —— 填 DEEPSEEK_API_KEY（DeepSeek 官方）或 QWEN_API_KEY（百炼）；见 ctf/README.md「API key 设置」' -ForegroundColor Yellow
}

# 5) -Test：三套测试（Windows 上 PTY 类会 skip，只用 exit code 判定，别写死条数）
if ($Test) {
    if (-not (Test-Path "$Root\tests\ctf\unit")) {
        & git -C $Root rev-parse --is-inside-work-tree 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { & git -C $Root sparse-checkout add tests 2>$null | Out-Null }
    }
    if (Test-Path "$Root\tests\ctf\unit") {
        Push-Location "$Root\ctf";            & $run -m unittest discover -s ..\tests\ctf\unit; $a = $LASTEXITCODE; Pop-Location
        Push-Location $Root;                  & $run -m pytest tests\ctf\legacy -q;             $b = $LASTEXITCODE; Pop-Location
        Push-Location "$Root\cici_agentui";   & $run -m pytest tests -q;                        $c = $LASTEXITCODE; Pop-Location
        if ($a -or $b -or $c) { Write-Host '[x] 有测试失败' -ForegroundColor Red; exit 1 }
        Write-Host '[ok] 测试全过' -ForegroundColor Green
    } else {
        Write-Host '[*] 没找到 tests\（安装默认不含测试）—— 要跑测试先：git sparse-checkout add tests' -ForegroundColor DarkGray
    }
}
# 6) 桌面快捷方式（带 cici 图标；-NoShortcut 跳过）
if (-not $NoShortcut) {
    $icon = Join-Path $Root 'cici_agentui\assets\cici-icon.ico'
    $lnkPath = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Cici TUI.lnk'
    $ws = New-Object -ComObject WScript.Shell
    $lnk = $ws.CreateShortcut($lnkPath)
    $lnk.TargetPath = 'powershell.exe'
    $lnk.Arguments = "-ExecutionPolicy Bypass -NoProfile -File `"$Root\scripts\start-tui.ps1`""
    $lnk.WorkingDirectory = $Root
    $lnk.Description = 'Cici TUI'
    if (Test-Path $icon) { $lnk.IconLocation = "$icon,0" }
    $lnk.Save()
    Write-Host "[ok] 桌面快捷方式：$lnkPath"
    Write-Host '[*] 旧的桌面 Cici TUI.bat 可删，用新的 Cici TUI.lnk' -ForegroundColor DarkGray
}
Write-Host "`n下一步：1) 填 ctf\.env 的 DEEPSEEK_API_KEY  2) scripts\start-tui.ps1  3) cd ctf; $run -m cici run challenges\misc1 --hint A"
