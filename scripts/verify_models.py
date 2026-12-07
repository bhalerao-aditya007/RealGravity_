#!/usr/bin/env python3
"""
Verify and optionally sync bridge/config/models.yaml against live provider /models
endpoints using keys configured in .env (never prints keys).
Usage:
  python scripts/verify_models.py [--check-live]
"""
from __future__ import annotations
import argparse
import sys
from pathlib import Path
import yaml

BRIDGE_DIR = Path(__file__).resolve().parents[1] / "bridge"
sys.path.insert(0, str(BRIDGE_DIR))

from deskmates_bridge.settings import get_provider_api_key, load_repo_dotenv  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify RealGravity models.yaml against providers.yaml")
    parser.add_argument("--check-live", action="store_true", help="Query live provider /models endpoints")
    args = parser.parse_args()

    load_repo_dotenv()
    cfg_dir = BRIDGE_DIR / "config"
    models_data = yaml.safe_load((cfg_dir / "models.yaml").read_text(encoding="utf-8")) or {}
    providers_data = yaml.safe_load((cfg_dir / "providers.yaml").read_text(encoding="utf-8")) or {}

    models = models_data.get("models", [])
    aliases = models_data.get("aliases", {})
    model_ids = {m["id"] for m in models}

    errors = []
    for alias, chain in aliases.items():
        for mid in chain:
            if mid not in model_ids:
                errors.append(f"Alias {alias!r} references missing model {mid!r}")

    for m in models:
        prov = m.get("provider")
        if prov not in providers_data:
            errors.append(f"Model {m['id']!r} references unknown provider {prov!r}")

    if errors:
        for e in errors:
            print(f"[ERROR] {e}", file=sys.stderr)
        return 1

    print(f"[OK] Static registry valid: {len(models)} models, {len(aliases)} role aliases.")

    if args.check_live:
        import httpx
        for prov_name, prov_cfg in providers_data.items():
            if prov_name == "global" or not isinstance(prov_cfg, dict):
                continue
            base_url = prov_cfg.get("base_url", "").rstrip("/")
            key = "" if prov_cfg.get("local_only") else get_provider_api_key(prov_name)
            if not prov_cfg.get("local_only") and not key:
                print(f"[SKIP] {prov_name}: no API key configured")
                continue
            is_local = bool(prov_cfg.get("local_only"))
            headers = {"Authorization": f"Bearer {key}"} if key else {}
            try:
                with httpx.Client(timeout=10.0, trust_env=(not is_local)) as client:
                    resp = client.get(f"{base_url}/models", headers=headers)
                if resp.status_code == 200:
                    data = resp.json().get("data", [])
                    live_ids = {item.get("id") for item in data if isinstance(item, dict)}
                    configured = [m for m in models if m["provider"] == prov_name]
                    missing = [m["upstream_id"] for m in configured if m["upstream_id"] not in live_ids]
                    print(f"[LIVE] {prov_name}: {len(live_ids)} upstream models; configured missing={missing}")
                elif is_local:
                    print(f"[SKIP] {prov_name}: local service not active (HTTP {resp.status_code})")
                else:
                    print(f"[WARN] {prov_name}: HTTP {resp.status_code} from /models")
            except Exception as exc:
                if is_local:
                    print(f"[SKIP] {prov_name}: not running locally ({exc})")
                else:
                    print(f"[WARN] {prov_name}: unreachable ({exc})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
