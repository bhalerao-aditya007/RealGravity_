<#
.SYNOPSIS
    Starts the unified RealGravity Python Control Plane (:8000) and Frontend (:5173).
#>
$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Split-Path -Parent $ScriptDir
$FrontendDir = Join-Path $RootDir "frontend"
$BridgeDir = Join-Path $RootDir "bridge"
$VenvPython = Join-Path $BridgeDir ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Host "[RealGravity] Missing bridge\.venv. Create it and run: pip install -e ./bridge[dev]" -ForegroundColor Red
    exit 1
}

Write-Host "[RealGravity] Starting Python Control Plane on http://127.0.0.1:8000..." -ForegroundColor Green
$bridgeJob = Start-Job -ScriptBlock {
    param($py, $bdir)
    Set-Location $bdir
    & $py -m uvicorn deskmates_bridge.main:app --host 127.0.0.1 --port 8000
} -ArgumentList $VenvPython, $BridgeDir

Start-Sleep -Seconds 2

try {
    Set-Location $FrontendDir
    Write-Host "[RealGravity] Starting Frontend (Connected to Control Plane at http://localhost:8000)..." -ForegroundColor Green
    $env:VITE_USE_MOCK = "false"
    $env:VITE_API_URL = "http://localhost:8000"
    $env:NODE_OPTIONS = "--dns-result-order=ipv4first"
    npm run dev
}
finally {
    Write-Host "[RealGravity] Stopping Control Plane background job..." -ForegroundColor Yellow
    Stop-Job $bridgeJob -ErrorAction SilentlyContinue
    Remove-Job $bridgeJob -ErrorAction SilentlyContinue
}
