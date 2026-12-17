$ErrorActionPreference = 'Stop'
$exe = 'D:\piwork\Front-end\src-tauri\target\release\cici-desktop.exe'
if (-not (Test-Path $exe)) { Write-Output "MISSING $exe"; exit 1 }

$p = Start-Process -FilePath $exe -PassThru
Start-Sleep -Seconds 6

if ($p.HasExited) {
    Write-Output ("EXITED code=" + $p.ExitCode)
    exit 2
}

Write-Output ("RUNNING pid=" + $p.Id)
Start-Sleep -Seconds 2
Stop-Process -Id $p.Id -Force
Write-Output "stopped"
