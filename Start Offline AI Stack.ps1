<#
.SYNOPSIS
    Starts the complete 100% offline Local AI Stack (zero internet required):
      1. Masterplan Twin  (http://127.0.0.1:8810)
      2. REA Spacio       (http://127.0.0.1:8777)
      3. llama-server     (http://127.0.0.1:8080/v1  - Qwen3-14B on RTX 5080)
      4. DeepSeek Harness (http://127.0.0.1:3080     - offline cached dsh web + 18 MCP tools)
#>
$ErrorActionPreference = "Stop"

$mtRoot     = "C:\3EH\masterplan_twin"
$spacioRoot = "C:\3EH\rea_spacio"
$llamaExe   = "C:\modelLib\llama.cpp\llama-server.exe"
$ggufPath   = "C:\modelLib\gguf\Qwen3-14B-Q4_K_M.gguf"
$patchFile  = Join-Path $mtRoot "dsh-masterplan-mcp.patch.yml"

function Test-PortOpen([int]$Port) {
    return [bool](Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
}

# Locate cached offline dsh binary (no npx / no internet)
$dshBin = Get-ChildItem "C:\npm-cache\_npx" -Recurse -Filter "bin.js" -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -match 'deepseek-ai\\dsh\\lib\\bin\.js$' } |
    Select-Object -First 1 -ExpandProperty FullName
if (-not $dshBin) {
    throw "Offline dsh binary not found in C:\npm-cache\_npx. Run 'npx --yes @deepseek-ai/dsh@0.4.0-rc.1 --version' once while online to cache it."
}

# 1. Masterplan Twin (:8810)
if (-not (Test-PortOpen 8810)) {
    Write-Host "[1/4] Starting Masterplan Twin on http://127.0.0.1:8810 ..." -ForegroundColor Cyan
    $env:MT_ALLOW_REAL_DB_WRITE = "true"
    $mtPy = Join-Path $mtRoot "backend\.venv\Scripts\python.exe"
    Start-Process -FilePath $mtPy -ArgumentList "-m uvicorn app.main:app --host 127.0.0.1 --port 8810" `
        -WorkingDirectory (Join-Path $mtRoot "backend") `
        -WindowStyle Minimized
} else {
    Write-Host "[1/4] Masterplan Twin already running on :8810" -ForegroundColor Green
}

# 2. REA Spacio (:8777) pointed at local llama-server
if (-not (Test-PortOpen 8777)) {
    Write-Host "[2/4] Starting REA Spacio on http://127.0.0.1:8777 ..." -ForegroundColor Cyan
    $env:SPACIO_LOCAL_AI_URL   = "http://127.0.0.1:8080/v1/chat/completions"
    $env:SPACIO_LOCAL_AI_MODEL = "qwen3-14b"
    Start-Process -FilePath "python" -ArgumentList "server.py" `
        -WorkingDirectory $spacioRoot `
        -WindowStyle Minimized
} else {
    Write-Host "[2/4] REA Spacio already running on :8777" -ForegroundColor Green
}

# 3. Local llama-server (:8080)
if (-not (Test-PortOpen 8080)) {
    Write-Host "[3/4] Starting llama-server (Qwen3-14B) on http://127.0.0.1:8080 ..." -ForegroundColor Cyan
    Start-Process -FilePath $llamaExe `
        -ArgumentList "-m `"$ggufPath`" --alias qwen3-14b --host 127.0.0.1 --port 8080 --ctx-size 32768 --n-gpu-layers 99 --flash-attn on --jinja" `
        -WindowStyle Minimized
    Start-Sleep -Seconds 6
} else {
    Write-Host "[3/4] llama-server already running on :8080" -ForegroundColor Green
}

# 4. DeepSeek Harness Web UI (:3080) - 100% offline via cached bin.js
if (-not (Test-PortOpen 3080)) {
    Write-Host "[4/4] Starting offline DeepSeek Harness Web UI on http://127.0.0.1:3080 ..." -ForegroundColor Cyan
    $env:LOCAL_LLAMA_API_KEY = "local"
    & node $dshBin web --patch $patchFile
} else {
    Write-Host "[4/4] DeepSeek Harness Web UI already running on :3080" -ForegroundColor Green
}
