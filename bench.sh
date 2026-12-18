#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

if [ -x "$ROOT/bridge/.venv/bin/python" ]; then
  PY="$ROOT/bridge/.venv/bin/python"
elif [ -x "$ROOT/bridge/.venv/Scripts/python.exe" ]; then
  PY="$ROOT/bridge/.venv/Scripts/python.exe"
else
  PY="python3"
fi

cmd="${1:-help}"
shift || true

case "$cmd" in
  setup)
    echo "[bench] setup starting..."
    if [ ! -d "$ROOT/bridge/.venv" ]; then
      "$PY" -m venv "$ROOT/bridge/.venv"
      PY="$ROOT/bridge/.venv/bin/python"
    fi
    "$PY" -m pip install -e "bridge[dev]"
    if [ -f "$ROOT/.env.example" ] && [ ! -f "$ROOT/.env" ]; then
      cp "$ROOT/.env.example" "$ROOT/.env"
      echo "[bench] created .env from .env.example (fill keys manually)"
    fi
    if [ -f "$ROOT/frontend/package.json" ] && command -v npm >/dev/null 2>&1; then
      npm --prefix "$ROOT/frontend" ci
    fi
    "$0" doctor
    ;;
  doctor)
    "$PY" -c "
import os, shutil, sys, platform
sys.path.insert(0, 'bridge')
from deskmates_bridge.settings import Settings, get_provider_api_key
Settings.from_env()
print('python:', platform.python_version())
print('git:', bool(shutil.which('git')))
print('node:', bool(shutil.which('node')))
print('docker:', bool(shutil.which('docker')))
free_gb = shutil.disk_usage('.').free / (1024**3)
print(f'disk_free_gb: {free_gb:.1f}')
for p in ('groq', 'openrouter', 'nvidia', 'google_ai_studio', 'go', 'xai'):
    print(f'key_{p}:', bool(get_provider_api_key(p)))
"
    "$PY" scripts/verify_models.py --check-live || true
    ;;
  validate)
    "$PY" bench/tools/validate_task.py "$@"
    ;;
  smoke)
    "$PY" bench/runner.py --suite smoke --arms A0 E3 --models "${BENCH_MODEL:-nvidia/minimaxai/minimax-m3.1-flash}" --budget-class B-small --k 1 "$@"
    ;;
  calibrate)
    "$PY" bench/runner.py --suite hard --arms A0 A1 --models "${BENCH_MODEL:-nvidia/minimaxai/minimax-m3.1-flash}" --budget-class B-med --k 1 "$@"
    ;;
  run)
    "$PY" bench/runner.py "$@"
    ;;
  report)
    RUN_ID="${1:?usage: ./bench.sh report <run_id>}"
    "$PY" bench/analysis/analyze.py "bench/results/$RUN_ID"
    ;;
  verify)
    RUN_ID="${1:?usage: ./bench.sh verify <run_id>}"
    "$PY" bench/tools/verify_run.py "bench/results/$RUN_ID" "${@:2}"
    ;;
  replay)
    RUN_ID="${1:?usage: ./bench.sh replay <run_id>}"
    "$PY" bench/analysis/analyze.py "bench/results/$RUN_ID"
    "$PY" bench/tools/verify_run.py "bench/results/$RUN_ID" --sample 0
    ;;
  perf)
    "$PY" bench/perf/run_perf.py "$@"
    ;;
  clean)
    find "$ROOT" -type d -name "__pycache__" -prune -exec rm -rf {} + 2>/dev/null || true
    echo "[bench] cleaned temporary caches (results preserved)."
    ;;
  *)
    echo "Usage: ./bench.sh {setup|doctor|validate|smoke|calibrate|run|report|verify|replay|perf|clean}"
    exit 1
    ;;
esac
