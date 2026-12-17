# 把 cici 引擎打成单文件 exe（PyInstaller onefile）。
$ErrorActionPreference = 'Stop'
Set-Location 'D:\piwork\agent'

if (Test-Path 'build') { Remove-Item -Recurse -Force 'build' }
if (Test-Path 'dist') { Remove-Item -Recurse -Force 'dist' }

$argsList = @(
    '-m', 'PyInstaller',
    '--onefile',
    '--name', 'cici-engine',
    '--add-data', 'skills;skills',
    '--hidden-import', 'yaml',
    '--noconfirm',
    '--clean',
    '--log-level', 'WARN',
    'engine_entry.py'
)

& python @argsList
if ($LASTEXITCODE -ne 0) { Write-Output 'BUILD FAILED'; exit 1 }

$exe = 'dist\cici-engine.exe'
if (-not (Test-Path $exe)) { Write-Output 'NO EXE'; exit 1 }
$size = [math]::Round((Get-Item $exe).Length / 1MB, 1)
Write-Output ("OK $exe ($size MB)")
