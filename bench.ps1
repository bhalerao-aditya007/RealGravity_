param(
    [Parameter(Position = 0)]
    [string]$Command = "help",
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Rest
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$Py = Join-Path $Root "bridge\.venv\Scripts\python.exe"
if (-not (Test-Path $Py)) {
    $Py = "python"
}

switch ($Command) {
    "doctor" {
        & $Py -c "import shutil, sys, platform; sys.path.insert(0, 'bridge'); from deskmates_bridge.settings import Settings, get_provider_api_key; Settings.from_env(); print('python:', platform.python_version()); print('git:', bool(shutil.which('git'))); print('node:', bool(shutil.which('node'))); print('docker_host:', bool(shutil.which('docker'))); print(f'disk_free_gb: {shutil.disk_usage(\".\").free / (1024**3):.1f}'); [print(f'key_{p}:', bool(get_provider_api_key(p))) for p in ('groq','openrouter','nvidia','google_ai_studio','go','xai')]"
        & $Py scripts/verify_models.py --check-live
    }
    "validate" { & $Py bench/tools/validate_task.py @Rest }
    "smoke"    { & $Py bench/runner.py --suite smoke --arms A0 E3 --models "nvidia/minimaxai/minimax-m3.1-flash" --budget-class B-small --k 1 @Rest }
    "calibrate"{ & $Py bench/runner.py --suite hard --arms A0 A1 --models "nvidia/minimaxai/minimax-m3.1-flash" --budget-class B-med --k 1 @Rest }
    "run"      { & $Py bench/runner.py @Rest }
    "report"   { & $Py bench/analysis/analyze.py (Join-Path "bench/results" $Rest[0]) }
    "verify"   { & $Py bench/tools/verify_run.py (Join-Path "bench/results" $Rest[0]) @($Rest | Select-Object -Skip 1) }
    "replay"   {
        & $Py bench/analysis/analyze.py (Join-Path "bench/results" $Rest[0])
        & $Py bench/tools/verify_run.py (Join-Path "bench/results" $Rest[0]) --sample 0
    }
    "perf"     { & $Py bench/perf/run_perf.py @Rest }
    "setup"    {
        wsl -d Ubuntu -- bash -c "cd '$(wslpath -u "$Root")' && ./bench.sh setup"
    }
    "clean"    { Write-Output "[bench] keep bench/results intact; nothing destructive removed." }
    default    { Write-Output "Usage: .\bench.ps1 {setup|doctor|validate|smoke|calibrate|run|report|verify|replay|perf|clean}" }
}
