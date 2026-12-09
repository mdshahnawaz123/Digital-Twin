<#
.SYNOPSIS
    Runs all Masterplan Twin test suites: pytest, vitest, and Playwright e2e.
.DESCRIPTION
    Executes each suite, logs output, and prints a unified summary table.
#>

$repoRoot = (Resolve-Path "$PSScriptRoot\..").Path
Set-Location $repoRoot

$pythonExe = Join-Path $repoRoot "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $pythonExe)) {
    $pythonExe = "python"
}

Write-Host "=======================================================" -ForegroundColor Cyan
Write-Host "     Masterplan Twin - Unified Test Suite Runner       " -ForegroundColor Cyan
Write-Host "=======================================================" -ForegroundColor Cyan

$results = [ordered]@{}

# 1. Pytest
Write-Host "`n[1/3] Running Pytest Backend Suite..." -ForegroundColor Yellow
$pyStart = Get-Date
& $pythonExe -m pytest backend -v
$pyExit = $LASTEXITCODE
$pyDuration = [math]::Round(((Get-Date) - $pyStart).TotalSeconds, 1)
$results["Pytest (Backend)"] = @{ ExitCode = $pyExit; Duration = "${pyDuration}s" }

# 2. Vitest
Write-Host "`n[2/3] Running Vitest Frontend Suite..." -ForegroundColor Yellow
$viStart = Get-Date
$webDir = Join-Path $repoRoot "web"
cmd.exe /c "cd /d `"$webDir`" && npm run test"
$viExit = $LASTEXITCODE
$viDuration = [math]::Round(((Get-Date) - $viStart).TotalSeconds, 1)
$results["Vitest (Frontend)"] = @{ ExitCode = $viExit; Duration = "${viDuration}s" }

# 3. Playwright E2E
Write-Host "`n[3/3] Running Playwright E2E Suite..." -ForegroundColor Yellow
$e2eStart = Get-Date
$e2eDir = Join-Path $repoRoot "tests\e2e"
cmd.exe /c "cd /d `"$e2eDir`" && npx playwright test"
$e2eExit = $LASTEXITCODE
$e2eDuration = [math]::Round(((Get-Date) - $e2eStart).TotalSeconds, 1)
$results["Playwright (E2E)"] = @{ ExitCode = $e2eExit; Duration = "${e2eDuration}s" }

# Summary Report
Write-Host "`n=======================================================" -ForegroundColor Cyan
Write-Host "                 TEST EXECUTION SUMMARY                " -ForegroundColor Cyan
Write-Host "=======================================================" -ForegroundColor Cyan

$anyFailed = $false
foreach ($name in $results.Keys) {
    $info = $results[$name]
    if ($info.ExitCode -eq 0) {
        $statusStr = "PASS"
        $color = "Green"
    } else {
        $statusStr = "FAIL (code $($info.ExitCode))"
        $color = "Red"
        $anyFailed = $true
    }
    Write-Host ("{0,-25} : {1,-15} ({2})" -f $name, $statusStr, $info.Duration) -ForegroundColor $color
}
Write-Host "=======================================================" -ForegroundColor Cyan

if ($anyFailed) {
    Write-Host "OVERALL RESULT: SOME SUITES FAILED" -ForegroundColor Red
    exit 1
} else {
    Write-Host "OVERALL RESULT: ALL SUITES PASSED" -ForegroundColor Green
    exit 0
}
