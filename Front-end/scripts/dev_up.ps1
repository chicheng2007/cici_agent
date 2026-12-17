# 起 Vite dev server（后台），等它就绪，打印端口
$ErrorActionPreference = 'Stop'
Set-Location 'D:\piwork\Front-end'

$p = Start-Process -FilePath 'npx.cmd' -ArgumentList 'vite','--port','5183','--strictPort' `
  -PassThru -WindowStyle Hidden -RedirectStandardOutput 'D:\piwork\Front-end\vite-dev.log' `
  -RedirectStandardError 'D:\piwork\Front-end\vite-dev.err.log'

for ($i = 0; $i -lt 30; $i++) {
  Start-Sleep -Milliseconds 500
  try {
    $r = Invoke-WebRequest -Uri 'http://localhost:5183/' -UseBasicParsing -TimeoutSec 2
    if ($r.StatusCode -eq 200) {
      Write-Output ("READY pid=" + $p.Id)
      exit 0
    }
  } catch { }
}
Write-Output ("TIMEOUT pid=" + $p.Id)
exit 1
