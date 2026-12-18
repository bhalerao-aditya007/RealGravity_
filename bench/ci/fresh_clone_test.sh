#!/usr/bin/env bash
set -euo pipefail
# NFR-S1 fresh-clone smoke script (does not touch your active repo).
REPO_URL="${1:?usage: fresh_clone_test.sh <git_url_or_path>}"
TMP_DIR="$(mktemp -d /tmp/rg_fresh_XXXXXX)"
trap 'rm -rf "$TMP_DIR"' EXIT
T0="$(date +%s)"
git clone --depth 1 "$REPO_URL" "$TMP_DIR/repo"
T1="$(date +%s)"
cd "$TMP_DIR/repo"
./bench.sh setup
T2="$(date +%s)"
echo "{\"clone_s\": $((T1-T0)), \"setup_s\": $((T2-T1)), \"total_s\": $((T2-T0))}"
