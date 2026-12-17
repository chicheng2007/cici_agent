# One-shot static check for the desktop app: types, unit tests, rust tests.
$ErrorActionPreference = 'Continue'
Set-Location 'D:\piwork\Front-end'
$failed = 0

Write-Output '=== 1/3 tsc --noEmit ==='
npx.cmd tsc --noEmit
if ($LASTEXITCODE -ne 0) { $failed = $failed + 1; Write-Output 'FAILED' } else { Write-Output 'OK' }

Write-Output '=== 2/3 vitest ==='
npx.cmd vitest run --reporter=basic 2>&1 | Select-Object -Last 4
if ($LASTEXITCODE -ne 0) { $failed = $failed + 1; Write-Output 'FAILED' } else { Write-Output 'OK' }

Write-Output '=== 3/3 cargo test ==='
Push-Location 'src-tauri'
cargo test --quiet 2>&1 | Select-Object -Last 6
if ($LASTEXITCODE -ne 0) { $failed = $failed + 1; Write-Output 'FAILED' } else { Write-Output 'OK' }
Pop-Location

Write-Output ''
if ($failed -eq 0) {
    Write-Output 'ALL GREEN'
} else {
    Write-Output ('FAILED: ' + $failed + ' step(s)')
}
exit $failed
