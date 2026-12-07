"""
In-memory token-boundary-aware reversible pseudonymization and de-pseudonymization (C13 fix).
Keeps identifier mappings strictly in local RAM per run.
"""
from __future__ import annotations
import re
from typing import Dict, Tuple

EMAIL_RE = re.compile(r"(?<![A-Za-z0-9_.-])([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})(?![A-Za-z0-9_.-])")
HOST_RE = re.compile(
    r"(?<![A-Za-z0-9_.-])(?:https?://)?([a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*\.(?:corp|internal|local|com|org|net|io|ai|dev))(?![A-Za-z0-9_.-])"
)
PROVIDER_HOSTS = (
    "groq.com",
    "cerebras.ai",
    "nvidia.com",
    "openrouter.ai",
    "mistral.ai",
    "googleapis.com",
    "opencode.ai",
)


class Pseudonymizer:
    def __init__(self) -> None:
        self._fwd_map: Dict[str, str] = {}
        self._rev_map: Dict[str, str] = {}
        self._counts: Dict[str, int] = {}

    def _next_placeholder(self, category: str) -> str:
        idx = self._counts.get(category, 0) + 1
        self._counts[category] = idx
        return f"<{category.upper()}_{idx}>"

    def _get_or_create(self, raw_token: str, category: str) -> str:
        if raw_token not in self._fwd_map:
            placeholder = self._next_placeholder(category)
            self._fwd_map[raw_token] = placeholder
            self._rev_map[placeholder] = raw_token
        return self._fwd_map[raw_token]

    def pseudonymize(self, text: str) -> Tuple[str, Dict[str, str]]:
        """Replaces identifiable tokens on token boundaries (never corrupts substrings like a.io in data.io)."""
        def _sub_email(m: re.Match) -> str:
            tok = m.group(1)
            return self._get_or_create(tok, "EMAIL")

        result = EMAIL_RE.sub(_sub_email, text)

        def _sub_host(m: re.Match) -> str:
            host = m.group(1)
            if any(host == p or host.endswith(f".{p}") for p in PROVIDER_HOSTS):
                return m.group(0)
            placeholder = self._get_or_create(host, "HOST")
            return m.group(0).replace(host, placeholder)

        result = HOST_RE.sub(_sub_host, result)
        return result, dict(self._fwd_map)

    def de_pseudonymize(self, text: str) -> str:
        """Restores original tokens from placeholders in model output."""
        result = text
        for placeholder, original in self._rev_map.items():
            result = result.replace(placeholder, original)
        return result
