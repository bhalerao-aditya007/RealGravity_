#!/usr/bin/env python3
"""
Generate native OpenCode configuration from profiles/base.json without writing
plaintext API keys to disk (Invariant 1 / S2 fix: env-variable references only).
"""

import json
import os
import shutil
import sys


def main():
    profile = sys.argv[1] if len(sys.argv) > 1 else "assist"
    model_override = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else None

    if profile == "strict":
        print("[ERROR] Strict profile forbids unsandboxed Native mode. Use --docker.", file=sys.stderr)
        sys.exit(1)

    script_dir = os.path.dirname(os.path.abspath(__file__))
    pag_root = os.path.dirname(script_dir)
    base_file = os.path.join(pag_root, "profiles", "base.json")
    rules_file = os.path.join(pag_root, "profiles", f"{profile}.rules.json")

    with open(base_file, "r", encoding="utf-8") as f:
        config = json.load(f)

    # Use environment variable references instead of writing plaintext secrets to disk (S2 fix)
    endpoints = {
        "groq": ("https://api.groq.com/openai/v1", "{env:GROQ_API_KEY}"),
        "nvidia": ("https://integrate.api.nvidia.com/v1", "{env:NVIDIA_API_KEY}"),
        "openrouter": ("https://openrouter.ai/api/v1", "{env:OPENROUTER_API_KEY}"),
        "go": ("https://opencode.ai/zen/go/v1", "{env:GO_API_KEY}"),
        "go-anthropic": ("https://opencode.ai/zen/go/v1", "{env:GO_API_KEY}"),
        "google_ai_studio": ("https://generativelanguage.googleapis.com/v1beta/openai", "{env:GEMINI_API_KEY}"),
    }

    providers = config.get("providers", {})
    for p_name, (url, key_ref) in endpoints.items():
        if p_name in providers:
            providers[p_name]["settings"]["baseURL"] = url
            providers[p_name]["settings"]["apiKey"] = key_ref

    if os.path.isfile(rules_file):
        with open(rules_file, "r", encoding="utf-8") as f:
            config["permissions"] = json.load(f)

    if model_override:
        config["model"] = model_override
        if "agents" in config:
            for ag in ["build", "plan"]:
                if ag in config["agents"]:
                    config["agents"][ag]["model"] = model_override

    build_dir = os.path.join(pag_root, "build")
    os.makedirs(build_dir, exist_ok=True)
    native_build_file = os.path.join(build_dir, f"native-{profile}.json")
    with open(native_build_file, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)

    user_config_dir = os.environ.get("OPENCODE_CONFIG_DIR") or os.path.expanduser("~/.config/opencode")
    os.makedirs(user_config_dir, exist_ok=True)
    user_config_file = os.path.join(user_config_dir, "opencode.json")
    with open(user_config_file, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)

    agents_global = os.path.join(pag_root, "AGENTS.global.md")
    if os.path.isfile(agents_global):
        shutil.copy2(agents_global, os.path.join(user_config_dir, "AGENTS.md"))

    src_plugins = os.path.join(pag_root, "plugins")
    dst_plugins = os.path.join(user_config_dir, "plugins")
    if os.path.isdir(src_plugins):
        if os.path.exists(dst_plugins):
            shutil.rmtree(dst_plugins)
        shutil.copytree(src_plugins, dst_plugins)

    print(f"[OK] Native configuration generated (env-ref secrets only): {user_config_file}")


if __name__ == "__main__":
    main()
