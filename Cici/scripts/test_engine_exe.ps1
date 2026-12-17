$ErrorActionPreference = 'Continue'
$engine = 'D:\piwork\Cici\dist\cici-engine.exe'
$env:CICI_ROOT = 'D:\piwork\Cici'
$env:PYTHONUTF8 = '1'

Write-Output '--- 1) --help ---'
& $engine --help 2>&1 | Select-Object -First 2

Write-Output '--- 2) bridge 启动（等 ready 行）---'
$in = Join-Path $env:TEMP 'eng-in.jsonl'
[System.IO.File]::WriteAllText($in,
    '{"type":"user","text":"说一句你好"}' + "`n" + '{"type":"exit"}' + "`n",
    [System.Text.UTF8Encoding]::new($false))

Get-Content $in -Encoding UTF8 | & $engine bridge --workdir 'D:\ccWorkspace' --tag eng-smoke2 2>&1 |
    Select-Object -First 4
