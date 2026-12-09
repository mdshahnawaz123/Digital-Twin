<#
.SYNOPSIS
    FAST suite: pytest (not real_data) + vitest + web build + Playwright fast suite on an isolated temporary server. Target < 5 min.
.DESCRIPTION
    Thin wrapper around scripts/run_tests.mjs (cross-platform). Logs go to docs/reports/logs/<prefix>_*.txt
    and a summary with totals and durations to docs/reports/logs/<prefix>_summary.txt.
    Exit code is non-zero if any step fails.
.EXAMPLE
    .\scripts\run_fast_tests.ps1
    .\scripts\run_fast_tests.ps1 -LogPrefix q2
#>
param([string]$LogPrefix = "fast")
$repoRoot = (Resolve-Path "$PSScriptRoot\..").Path
& node (Join-Path $repoRoot "scripts\run_tests.mjs") fast --log-prefix $LogPrefix
exit $LASTEXITCODE
