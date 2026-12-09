<#
.SYNOPSIS
    Stops any Masterplan Twin process listening on port 8810.
#>

$port = 8810
Write-Host "=== Stopping Masterplan Twin (Port $port) ===" -ForegroundColor Cyan

$connections = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue

if (-not $connections) {
    Write-Host "[OK] No process currently listening on port $port." -ForegroundColor Green
    exit 0
}

$stoppedCount = 0
foreach ($conn in $connections) {
    $procId = $conn.OwningProcess
    if ($procId -gt 0) {
        $p = Get-Process -Id $procId -ErrorAction SilentlyContinue
        if ($p) {
            Write-Host "[KILL] Stopping process '$($p.ProcessName)' (PID $procId)..." -ForegroundColor Yellow
            try {
                Stop-Process -Id $procId -Force -ErrorAction Stop
                $stoppedCount++
                Write-Host "[OK] Process $procId terminated." -ForegroundColor Green
            } catch {
                Write-Warning "Could not stop PID $procId: $_"
            }
        }
    }
}

if ($stoppedCount -gt 0) {
    Write-Host "[DONE] Stopped $stoppedCount process(es) on port $port." -ForegroundColor Green
} else {
    Write-Host "[OK] Port $port is clear." -ForegroundColor Green
}
