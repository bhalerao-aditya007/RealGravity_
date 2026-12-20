<#
.SYNOPSIS
    Starts the unified RealGravity Python Control Plane (:8000) and Frontend (:5173).
.PARAMETER ReplayDb
    Optional path to a SQLite run_events database (e.g., bench\results\decision_v5_nvidia\swarm_db\realgravity.db).
.PARAMETER LatestReplay
    Automatically load the latest verified benchmark Swarm replay database (decision_v5_nvidia).
#>
param(
    [string]$ReplayDb = "",
    [switch]$LatestReplay
)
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

if ($LatestReplay -and -not $ReplayDb) {
    $candidates = @(
        (Join-Path $RootDir "bench\results\decision_v7_550b_e2fast\swarm_db\realgravity.db"),
        (Join-Path $RootDir "bench\results\decision_v5_nvidia\swarm_db\realgravity.db"),
        (Join-Path $RootDir "bench\results\decision_v4_nvidia\swarm_db\realgravity.db")
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { $ReplayDb = $c; break }
    }
}

$ResolvedDb = ""
if ($ReplayDb) {
    $ResolvedDb = (Resolve-Path $ReplayDb).Path
    Write-Host "[RealGravity] Replay DB: $ResolvedDb" -ForegroundColor Cyan
}

Write-Host "[RealGravity] Starting Python Control Plane on http://127.0.0.1:8000..." -ForegroundColor Green
$bridgeJob = Start-Job -ScriptBlock {
    param($py, $bdir, $dbPath)
    Set-Location $bdir
    if ($dbPath) { $env:REALGRAVITY_DB_PATH = $dbPath }
    & $py -m uvicorn deskmates_bridge.main:app --host 127.0.0.1 --port 8000
} -ArgumentList $VenvPython, $BridgeDir, $ResolvedDb

Start-Sleep -Seconds 2

try {
    Set-Location $FrontendDir
    Write-Host "[RealGravity] Starting Frontend (Connected to Control Plane at http://localhost:8000)..." -ForegroundColor Green
    $env:VITE_USE_MOCK = "false"
    $env:VITE_API_URL = "http://localhost:8000"
    $env:NODE_OPTIONS = "--dns-result-order=ipv4first"
    npm.cmd run dev
}
finally {
    Write-Host "[RealGravity] Stopping Control Plane background job..." -ForegroundColor Yellow
    Stop-Job $bridgeJob -ErrorAction SilentlyContinue
    Remove-Job $bridgeJob -ErrorAction SilentlyContinue
}
