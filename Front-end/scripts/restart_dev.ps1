# Restart Tauri dev safely: kill only cici-desktop and vite/tauri node processes.
$ErrorActionPreference = 'Continue'
Set-Location 'D:\piwork\Front-end'

Write-Output '--- step 1: kill cici-desktop ---'
Get-Process cici-desktop -ErrorAction SilentlyContinue | ForEach-Object {
    Write-Output ('kill cici-desktop pid=' + $_.Id)
    Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue
}

Write-Output '--- step 2: kill vite/tauri node only ---'
$targets = Get-CimInstance Win32_Process -Filter "Name='node.exe'" | Where-Object {
    $_.CommandLine -and ($_.CommandLine -match 'vite' -or $_.CommandLine -match 'tauri')
}
foreach ($p in $targets) {
    Write-Output ('kill node pid=' + $p.ProcessId)
    Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
}

Write-Output '--- step 3: free port 5183 ---'
Get-NetTCPConnection -LocalPort 5183 -State Listen -ErrorAction SilentlyContinue | ForEach-Object {
    Write-Output ('kill port holder pid=' + $_.OwningProcess)
    Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue
}

Start-Sleep -Seconds 1

Write-Output '--- step 4: start tauri dev ---'
Start-Process -FilePath 'cmd.exe' -ArgumentList '/c','npx tauri dev > tauri-dev.log 2>&1' -WindowStyle Hidden

Write-Output '--- step 5: wait for window ---'
for ($i = 0; $i -lt 150; $i++) {
    Start-Sleep -Seconds 1
    $w = Get-Process cici-desktop -ErrorAction SilentlyContinue
    if ($w) {
        Write-Output ('WINDOW pid=' + $w.Id + ' title=' + $w.MainWindowTitle)
        exit 0
    }
}
Write-Output 'TIMEOUT'
exit 1
