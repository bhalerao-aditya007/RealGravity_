"""
Centralized settings and environment configuration for RealGravity Control Plane.
Loads repo-root .env safely without printing secrets, enforces single PRODUCT_NAME,
and exposes provider key resolution (including GEMINI_API_KEY alias).
"""
from __future__ import annotations
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List


PRODUCT_NAME = "RealGravity"

# Repo root: bridge/deskmates_bridge/settings.py -> parents[2]
BRIDGE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BRIDGE_ROOT.parent


def load_repo_dotenv() -> Dict[str, str]:
    """Load key=value pairs from repo root .env and bridge/.env into os.environ if unset."""
    loaded: Dict[str, str] = {}
    for env_path in (REPO_ROOT / ".env", BRIDGE_ROOT / ".env"):
        if not env_path.is_file():
            continue
        for raw in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and v:
                loaded[k] = v
                if not os.environ.get(k):
                    os.environ[k] = v
    # Map GEMINI_API_KEY -> GOOGLE_AI_STUDIO_API_KEY if the latter is unset
    if os.environ.get("GEMINI_API_KEY") and not os.environ.get("GOOGLE_AI_STUDIO_API_KEY"):
        os.environ["GOOGLE_AI_STUDIO_API_KEY"] = os.environ["GEMINI_API_KEY"]
    return loaded


def ensure_dev_bridge_token() -> str:
    """
    Return BRIDGE_TOKEN from env/.env. If missing, generate an ephemeral per-process
    token in memory (or use REALGRAVITY_DEV_TOKEN) without failing closed on missing config.
    """
    load_repo_dotenv()
    tok = os.environ.get("BRIDGE_TOKEN", "").strip()
    if tok:
        return tok
    generated = secrets.token_urlsafe(24)
    os.environ["BRIDGE_TOKEN"] = generated
    return generated


@dataclass
class Settings:
    product_name: str = PRODUCT_NAME
    host: str = "127.0.0.1"
    port: int = 8000
    db_path: Path = field(default_factory=lambda: BRIDGE_ROOT / "data" / "realgravity.db")
    workspace_root: Path = field(default_factory=lambda: REPO_ROOT / "output")
    bridge_token: str = ""
    cors_origins: List[str] = field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )
    gateway_disable_hosted: bool = False
    ollama_base_url: str = "http://127.0.0.1:11434/v1"
    docker_sandbox: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        load_repo_dotenv()
        cors_raw = os.environ.get(
            "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
        )
        cors_origins = [o.strip() for o in cors_raw.split(",") if o.strip() and o.strip() != "*"]
        if not cors_origins:
            cors_origins = ["http://localhost:5173", "http://127.0.0.1:5173"]

        db_env = os.environ.get("REALGRAVITY_DB_PATH", "").strip()
        db_path = Path(db_env) if db_env else (BRIDGE_ROOT / "data" / "realgravity.db")

        ws_env = os.environ.get("REALGRAVITY_OUTPUT_DIR", "").strip()
        workspace_root = Path(ws_env) if ws_env else (REPO_ROOT / "output")

        return cls(
            product_name=PRODUCT_NAME,
            host=os.environ.get("HOST", "127.0.0.1"),
            port=int(os.environ.get("PORT", "8000")),
            db_path=db_path,
            workspace_root=workspace_root,
            bridge_token=ensure_dev_bridge_token(),
            cors_origins=cors_origins,
            gateway_disable_hosted=os.environ.get("GATEWAY_DISABLE_HOSTED", "0") == "1",
            ollama_base_url=os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1"),
            docker_sandbox=os.environ.get("REALGRAVITY_DOCKER_SANDBOX", "0") == "1",
        )


def get_provider_api_key(provider: str) -> str:
    """Resolve single API key for a provider (never farms multiple accounts)."""
    load_repo_dotenv()
    mapping = {
        "groq": ("GROQ_API_KEY",),
        "openrouter": ("OPENROUTER_API_KEY",),
        "nvidia": ("NVIDIA_API_KEY",),
        "go": ("GO_API_KEY",),
        "google_ai_studio": ("GOOGLE_AI_STUDIO_API_KEY", "GEMINI_API_KEY"),
        "gemini": ("GEMINI_API_KEY", "GOOGLE_AI_STUDIO_API_KEY"),
        "mistral": ("MISTRAL_API_KEY",),
        "cerebras": ("CEREBRAS_API_KEY",),
        "deepseek": ("DEEPSEEK_API_KEY",),
    }
    for env_name in mapping.get(provider, ()):
        val = os.environ.get(env_name, "").strip()
        if val:
            return val
    return ""
