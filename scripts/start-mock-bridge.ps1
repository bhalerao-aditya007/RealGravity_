<#
.SYNOPSIS
    Starts the frozen SIMULATION-only Node Mock Bridge Server (Port 8000).
    For real live execution, use .\scripts\start-all.ps1 (Python Control Plane).
#>
$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Split-Path -Parent $ScriptDir
$FrontendDir = Join-Path $RootDir "frontend"

Set-Location $FrontendDir
$env:NODE_OPTIONS = "--dns-result-order=ipv4first"

Write-Host "[RealGravity] Starting SIMULATION-only Mock Bridge Server on http://localhost:8000..." -ForegroundColor Yellow
npm run bridge:mock
