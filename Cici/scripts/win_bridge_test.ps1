Set-Location 'D:\piwork\Cici'

$wd = 'D:\piwork\workspace'
if (-not (Test-Path $wd)) { New-Item -ItemType Directory -Path $wd | Out-Null }

# 造一个待观察的文件
'test content 123' | Set-Content -Path (Join-Path $wd 'hello.txt') -Encoding UTF8

$lines = @(
    '{"type":"user","text":"我说你好"}',
    '{"type":"user","text":"工作区里有什么文件？一句话"}',
    '{"type":"exit"}'
)

$lines | python -m cici bridge --workdir $wd --tag win-smoke --model deepseek-flash 2>&1 | ForEach-Object {
    $line = $_
    if ($line.Length -gt 150) { $line = $line.Substring(0, 150) }
    Write-Output $line
}
