<#
.SYNOPSIS
    RealGravity Primary Windows Launcher (wraps governed runtime & CLI commands).
#>
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BridgeRoot = Join-Path (Split-Path -Parent (Split-Path -Parent $ScriptDir)) "bridge"
$VenvPython = Join-Path $BridgeRoot ".venv\Scripts\python.exe"

if ($args.Count -ge 1 -and $args[0] -in @("verify", "ledger", "pr-gate")) {
    if (Test-Path $VenvPython) {
        & $VenvPython -m deskmates_bridge.cli @args
        exit $LASTEXITCODE
    }
    python -m deskmates_bridge.cli @args
    exit $LASTEXITCODE
}

& "$PSScriptRoot\pag.ps1" @args
