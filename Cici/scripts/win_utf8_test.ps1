# 验证 bridge 的 UTF-8：发中文进去，看回来的是不是中文
Set-Location 'D:\piwork\Cici'

$wd = 'D:\piwork\workspace'
if (-not (Test-Path $wd)) { New-Item -ItemType Directory -Path $wd | Out-Null }

# 用 UTF-8 编码写输入文件，避免 PowerShell 自己按 GBK 转
$payload = @(
    '{"type":"user","text":"我说你好，这是中文测试"}',
    '{"type":"exit"}'
) -join "`n"
$inFile = Join-Path $env:TEMP 'cici-bridge-in.jsonl'
[System.IO.File]::WriteAllText($inFile, $payload, [System.Text.UTF8Encoding]::new($false))

# 强制 Python 用 UTF-8
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'

$outFile = Join-Path $env:TEMP 'cici-bridge-out.jsonl'
Get-Content $inFile -Encoding UTF8 | python -m cici bridge --workdir $wd --tag enc-smoke 2>&1 |
    Out-File -FilePath $outFile -Encoding UTF8

Write-Output '--- user_input 事件 ---'
Get-Content $outFile -Encoding UTF8 | Select-String 'user_input' | Select-Object -First 3
Write-Output '--- assistant 事件 ---'
Get-Content $outFile -Encoding UTF8 | Select-String 'assistant' | Select-Object -First 2
Write-Output '--- finished ---'
Get-Content $outFile -Encoding UTF8 | Select-String 'finished' | Select-Object -First 1
