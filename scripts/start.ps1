<#
.SYNOPSIS
    Starts Masterplan Twin local server.
.DESCRIPTION
    Checks/builds web frontend, launches Uvicorn on 127.0.0.1:8810, opens browser,
    and shuts down gracefully on Ctrl+C.
#>

$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path "$PSScriptRoot\..").Path
Set-Location $repoRoot

Write-Host "=== Masterplan Twin Launcher ===" -ForegroundColor Cyan

# 1. Build web bundle if needed
$distIndex = Join-Path $repoRoot "web\dist\index.html"
$needBuild = -not (Test-Path $distIndex)
if (-not $needBuild) {
    # Rebuild when any web source is newer than the built bundle (a stale bundle shows an old UI)
    $distTime = (Get-Item $distIndex).LastWriteTimeUtc
    $sources = @(Get-ChildItem -Path (Join-Path $repoRoot "web\src") -Recurse -File) + @(Get-Item (Join-Path $repoRoot "web\index.html"))
    $newer = $sources | Where-Object { $_.LastWriteTimeUtc -gt $distTime } | Select-Object -First 1
    if ($newer) {
        Write-Host "[BUILD] Web sources changed since the last build ($($newer.Name)). Rebuilding..." -ForegroundColor Yellow
        $needBuild = $true
    }
} else {
    Write-Host "[BUILD] web/dist/index.html not found. Building web bundle..." -ForegroundColor Yellow
}
if ($needBuild) {
    Push-Location (Join-Path $repoRoot "web")
    npm run build
    $buildCode = $LASTEXITCODE
    Pop-Location
    if ($buildCode -ne 0) { throw "Web build failed (exit $buildCode). Fix the error above, then run start.ps1 again." }
} else {
    Write-Host "[OK] Web bundle is up to date." -ForegroundColor Green
}

# 1b. Refuse to start a second copy: port 8810 already in use
$inUse = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 8810 -State Listen -ErrorAction SilentlyContinue
if ($inUse) {
    Write-Host "[INFO] Something is already listening on 127.0.0.1:8810 (PID $($inUse[0].OwningProcess)). The app is probably already running: open http://127.0.0.1:8810" -ForegroundColor Yellow
    Start-Process "http://127.0.0.1:8810"
    exit 0
}

# 2. Check virtualenv python
$pythonExe = Join-Path $repoRoot "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $pythonExe)) {
    $pythonExe = "python"
}

# 3. Launch server
$port = 8810
$hostAddress = "127.0.0.1"
$url = "http://${hostAddress}:${port}"

Write-Host "[START] Launching backend on $url..." -ForegroundColor Cyan

# Start Uvicorn process
$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = $pythonExe
$psi.Arguments = "-m uvicorn app.main:app --host $hostAddress --port $port"
$psi.WorkingDirectory = (Join-Path $repoRoot "backend")
$psi.UseShellExecute = $false
$psi.EnvironmentVariables["MT_ALLOW_REAL_DB_WRITE"] = "true"

$proc = [System.Diagnostics.Process]::Start($psi)

# Open default browser after a brief delay
Start-Sleep -Seconds 2
if ($proc.HasExited) {
    Write-Host "[ERROR] The backend stopped straight away (exit code $($proc.ExitCode)). Read the red error text above; the last lines of data\logs\masterplan.log may also help." -ForegroundColor Red
    Read-Host "Press Enter to close"
    exit 1
}
Write-Host "[BROWSER] Opening $url in default browser..." -ForegroundColor Green
Start-Process $url

Write-Host "[RUNNING] Server running on $url. Press Ctrl+C or close this window to stop." -ForegroundColor White

try {
    $proc.WaitForExit()
} finally {
    if (-not $proc.HasExited) {
        Write-Host "`n[STOP] Shutting down backend process (PID $($proc.Id))..." -ForegroundColor Yellow
        $proc.Kill()
        $proc.WaitForExit(3000)
    }
    Write-Host "[DONE] Masterplan Twin stopped cleanly." -ForegroundColor Green
}
