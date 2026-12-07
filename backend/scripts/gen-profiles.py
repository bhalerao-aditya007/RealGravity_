#!/usr/bin/env python3
"""
Generate Docker sandbox profile configs by combining profiles/base.json with
profiles/<p>.rules.json and routing ALL providers through http://llmproxy:8080 (S5 fix).
"""

import copy
import json
import os
import sys

DOCKER_PROXY_PATHS = {
    "groq": "http://llmproxy:8080/groq/v1",
    "nvidia": "http://llmproxy:8080/nvidia/v1",
    "openrouter": "http://llmproxy:8080/openrouter/v1",
    "go": "http://llmproxy:8080/zen/go/v1",
    "go-anthropic": "http://llmproxy:8080/zen/go/v1",
    "google_ai_studio": "http://llmproxy:8080/gemini/v1",
}


def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    root_dir = os.path.dirname(script_dir)
    build_dir = os.path.join(root_dir, "build")
    profiles_dir = os.path.join(root_dir, "profiles")
    base_file = os.path.join(profiles_dir, "base.json")

    if not os.path.isfile(base_file):
        print(f"[ERROR] base.json not found at {base_file}", file=sys.stderr)
        sys.exit(1)

    os.makedirs(build_dir, exist_ok=True)

    with open(base_file, "r", encoding="utf-8") as f:
        base_config = json.load(f)

    for profile in ["strict", "assist", "turbo"]:
        rules_file = os.path.join(profiles_dir, f"{profile}.rules.json")
        if not os.path.isfile(rules_file):
            print(f"[WARN] Rules file not found: {rules_file}")
            continue

        with open(rules_file, "r", encoding="utf-8") as f:
            rules = json.load(f)

        profile_config = copy.deepcopy(base_config)
        profile_config["permissions"] = rules
        for prov_name, prov_cfg in profile_config.get("providers", {}).items():
            if prov_name in DOCKER_PROXY_PATHS:
                prov_cfg.setdefault("settings", {})
                prov_cfg["settings"]["baseURL"] = DOCKER_PROXY_PATHS[prov_name]
                prov_cfg["settings"]["apiKey"] = "proxy-managed"

        out_file = os.path.join(build_dir, f"{profile}.json")
        with open(out_file, "w", encoding="utf-8") as f:
            json.dump(profile_config, f, indent=2)

        print(f"[OK] Generated Docker profile {out_file}")


if __name__ == "__main__":
    main()
