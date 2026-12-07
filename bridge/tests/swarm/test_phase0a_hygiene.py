"""Phase 0A honesty, config, and launcher security unit tests (WP-01..WP-04)."""
from __future__ import annotations
import json
import subprocess
import sys
from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_claims_and_honesty_gate():
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "check_claims.py")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"check_claims failed:\n{proc.stdout}\n{proc.stderr}"


def test_models_registry_static_validation():
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "verify_models.py")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"verify_models failed:\n{proc.stdout}\n{proc.stderr}"


def test_gen_native_config_writes_zero_plaintext_secrets(tmp_path, monkeypatch):
    # Ensure gen-native-config.py emits {env:...} references rather than real keys
    import os
    env = dict(os.environ)
    env["OPENCODE_CONFIG_DIR"] = str(tmp_path)
    gen_script = REPO_ROOT / "backend" / "scripts" / "gen-native-config.py"
    proc = subprocess.run(
        [sys.executable, str(gen_script), "assist"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    native_cfg = json.loads(
        (REPO_ROOT / "backend" / "build" / "native-assist.json").read_text(encoding="utf-8")
    )
    for prov_name, prov_cfg in native_cfg.get("providers", {}).items():
        api_key = prov_cfg.get("settings", {}).get("apiKey", "")
        assert api_key.startswith("{env:") or api_key == "proxy-managed", (
            f"Provider {prov_name} has non-env apiKey: {api_key!r}"
        )


def test_gen_native_config_refuses_strict_profile():
    gen_script = REPO_ROOT / "backend" / "scripts" / "gen-native-config.py"
    proc = subprocess.run(
        [sys.executable, str(gen_script), "strict"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0


def test_gen_docker_profiles_route_through_llmproxy():
    gen_profiles = REPO_ROOT / "backend" / "scripts" / "gen-profiles.py"
    proc = subprocess.run(
        [sys.executable, str(gen_profiles)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    strict_cfg = json.loads(
        (REPO_ROOT / "backend" / "build" / "strict.json").read_text(encoding="utf-8")
    )
    for prov_name, prov_cfg in strict_cfg.get("providers", {}).items():
        base_url = prov_cfg.get("settings", {}).get("baseURL", "")
        assert base_url.startswith("http://llmproxy:8080/"), (
            f"Docker profile {prov_name} bypasses llmproxy: {base_url!r}"
        )


def test_docker_allowlist_excludes_llm_provider_domains():
    allowlist = (REPO_ROOT / "backend" / "docker" / "allowlist.txt").read_text(encoding="utf-8")
    for domain in ("api.groq.com", "openrouter.ai", "integrate.api.nvidia.com", "opencode.ai"):
        assert domain not in allowlist


def test_setup_docker_storage_is_disabled_for_wsl_safety():
    script = REPO_ROOT / "backend" / "scripts" / "setup-docker-storage.sh"
    text = script.read_text(encoding="utf-8")
    assert "exit 1" in text
    assert "DISABLED FOR HOST SAFETY" in text


def test_duplicate_frontend_bridge_removed():
    assert not (REPO_ROOT / "frontend" / "bridge").exists()
