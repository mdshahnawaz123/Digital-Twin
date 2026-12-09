<#
.SYNOPSIS
    FAST suite, then REAL-DATA suite (start the app first with scripts\start.ps1).
.DESCRIPTION
    Thin wrapper around scripts/run_tests.mjs (cross-platform). Logs go to docs/reports/logs/<prefix>_*.txt
    and a summary with totals and durations to docs/reports/logs/<prefix>_summary.txt.
    Exit code is non-zero if any step fails.
.EXAMPLE
    .\scripts\run_all_tests.ps1
    .\scripts\run_all_tests.ps1 -LogPrefix q2
#>
param([string]$LogPrefix = "all")
$repoRoot = (Resolve-Path "$PSScriptRoot\..").Path
& node (Join-Path $repoRoot "scripts\run_tests.mjs") all --log-prefix $LogPrefix
exit $LASTEXITCODE
