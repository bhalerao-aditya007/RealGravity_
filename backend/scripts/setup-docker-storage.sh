#!/usr/bin/env bash
set -euo pipefail

echo "[DISABLED FOR HOST SAFETY] This script previously modified host /etc/docker/daemon.json and restarted Docker/WSL." >&2
echo "To protect your WSL2 and Docker Desktop installation, host daemon storage modification is permanently disabled." >&2
exit 1
