"""
High-precision redaction of secrets and PII without corrupting git SHAs,
UUIDs, or version strings (C14 fix). Uses detect-secrets heuristics + allowlists.
"""
from __future__ import annotations
import math
import re
from typing import List, Tuple

UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
HEX_HASH_RE = re.compile(r"^[0-9a-fA-F]{32,128}$")
VERSION_CONTEXT_RE = re.compile(r"(?:^|[\s=vV@:])(\d+\.\d+\.\d+\.\d+)(?=$|[\s,;)\]])")

# Known secret prefixes and patterns
SECRET_PATTERNS = [
    (re.compile(r"gsk_[a-zA-Z0-9]{20,}", re.IGNORECASE), "<GROQ_KEY_REDACTED>"),
    (re.compile(r"nvapi-[a-zA-Z0-9_\-]{20,}", re.IGNORECASE), "<NVIDIA_KEY_REDACTED>"),
    (re.compile(r"sk-[a-zA-Z0-9_\-]{20,}", re.IGNORECASE), "<API_KEY_REDACTED>"),
    (re.compile(r"AIza[0-9A-Za-z_\-]{30,}", re.ASCII), "<GOOGLE_KEY_REDACTED>"),
    (re.compile(r"csk-[a-zA-Z0-9_\-]{20,}", re.IGNORECASE), "<CEREBRAS_KEY_REDACTED>"),
    (re.compile(r"AKIA[0-9A-Z]{16}", re.ASCII), "<AWS_KEY_REDACTED>"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"), "<GITHUB_SECRET_REDACTED>"),
    (re.compile(r"github_pat_[A-Za-z0-9_]{20,}"), "<GITHUB_SECRET_REDACTED>"),
    (re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"), "<JWT_SECRET_REDACTED>"),
    (
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----[^-]+-----END (?:RSA |EC |OPENSSH )?PRIVATE KEY-----", re.DOTALL),
        "<PRIVATE_KEY_REDACTED>",
    ),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "<EMAIL_REDACTED>"),
    # Redact IPv4 only when not written as a version literal like v1.2.3.4 or version=1.2.3.4
    (re.compile(r"(?<![vV=:])\b(?:\d{1,3}\.){3}\d{1,3}\b(?!\.\d)"), "<IP_REDACTED>"),
    (re.compile(r"(?:Bearer|Token)\s+[A-Za-z0-9_\-\.]{25,}", re.IGNORECASE), "<BEARER_TOKEN_REDACTED>"),
    (
        re.compile(r"(?:api[_-]?key|secret|password|token)\s*[:=]\s*['\"]([^'\"]{8,})['\"]", re.IGNORECASE),
        "<CONFIG_SECRET_REDACTED>",
    ),
]

ASSIGNED_VALUE_RE = re.compile(
    r"((?:api[_-]?key|secret|password|token|auth|credential)\s*[:=]\s*['\"]?)([A-Za-z0-9+/=_~-]{20,128})(['\"]?)",
    re.IGNORECASE,
)


def shannon_entropy(data: str) -> float:
    if not data:
        return 0.0
    entropy = 0.0
    for x in set(data):
        p_x = float(data.count(x)) / len(data)
        entropy += -p_x * math.log2(p_x)
    return entropy


def is_allowlisted_identifier(token: str) -> bool:
    """Never redact git SHAs, SHA-256 hashes, UUIDs, or placeholders."""
    if token.startswith("<") and token.endswith(">"):
        return True
    if UUID_RE.match(token) or HEX_HASH_RE.match(token):
        return True
    return False


def is_high_entropy_secret(token: str) -> bool:
    if len(token) < 20 or len(token) > 128:
        return False
    if is_allowlisted_identifier(token):
        return False
    if not re.match(r"^[A-Za-z0-9+/=_~-]+$", token):
        return False
    return shannon_entropy(token) > 4.2


def redact_text(text: str) -> Tuple[str, List[str]]:
    """Redacts secrets and PII from text while preserving SHAs, UUIDs, and version literals."""
    redactions: List[str] = []
    result = text

    # Temporarily protect version literals like "version 1.2.3.4" or "v1.2.3.4" or "==1.2.3.4"
    protected_versions: dict[str, str] = {}

    def _protect_ver(m: re.Match) -> str:
        full = m.group(0)
        # Only protect if preceded by version keyword or v/==
        prefix_ctx = result[max(0, m.start() - 12):m.start() + 1].lower()
        if any(k in prefix_ctx for k in ("version", "ver", "v", "==")):
            key = f"__RG_VER_{len(protected_versions)}__"
            protected_versions[key] = m.group(1)
            return full.replace(m.group(1), key)
        return full

    result = VERSION_CONTEXT_RE.sub(_protect_ver, result)

    for pattern, replacement in SECRET_PATTERNS:
        if pattern.search(result):
            redactions.append(replacement.strip("<>"))
            result = pattern.sub(replacement, result)

    # Entropy check ONLY on assignment-context secret values (C14 fix: leaves bare hashes/fixtures intact)
    def _redact_assigned_entropy(m: re.Match) -> str:
        prefix, val, suffix = m.group(1), m.group(2), m.group(3)
        if is_high_entropy_secret(val):
            redactions.append("HIGH_ENTROPY_SECRET")
            return f"{prefix}<HIGH_ENTROPY_SECRET_REDACTED>{suffix}"
        return m.group(0)

    result = ASSIGNED_VALUE_RE.sub(_redact_assigned_entropy, result)

    for key, orig in protected_versions.items():
        result = result.replace(key, orig)

    return result, sorted(set(redactions))
