<#
.SYNOPSIS
    Environment verification for RealGravity.
#>
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host " RealGravity Environment Verification" -ForegroundColor Cyan
Write-Host "==========================================" -ForegroundColor Cyan

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Split-Path -Parent $ScriptDir

try {
    $nodeVer = node -v
    Write-Host "[OK] Node.js is installed: $nodeVer" -ForegroundColor Green
} catch {
    Write-Host "[ERROR] Node.js is not found on PATH." -ForegroundColor Red
}

$venvPy = Join-Path $RootDir "bridge\.venv\Scripts\python.exe"
if (Test-Path $venvPy) {
    $pyVer = & $venvPy --version
    Write-Host "[OK] Isolated Python venv found: $pyVer ($venvPy)" -ForegroundColor Green
} else {
    Write-Host "[WARN] bridge\.venv not found; create with: python -m venv bridge\.venv" -ForegroundColor Yellow
}

$fePkg = Join-Path $RootDir "frontend\package.json"
if (Test-Path $fePkg) {
    Write-Host "[OK] Frontend package.json found" -ForegroundColor Green
} else {
    Write-Host "[ERROR] Frontend package.json not found" -ForegroundColor Red
}

$bridgeCfg = Join-Path $RootDir "bridge\config\providers.yaml"
if (Test-Path $bridgeCfg) {
    Write-Host "[OK] Bridge providers.yaml found" -ForegroundColor Green
} else {
    Write-Host "[ERROR] Bridge configuration not found" -ForegroundColor Red
}

Write-Host "==========================================" -ForegroundColor Cyan
Write-Host " Verification Complete" -ForegroundColor Cyan
Write-Host "==========================================" -ForegroundColor Cyan
