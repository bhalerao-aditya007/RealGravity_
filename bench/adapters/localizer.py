"""Shared BM25 + symbol-grep localizer used identically by all RealGravity arms (P0-2)."""
from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path
from typing import Dict, List, Tuple

_SKIP_PARTS = {".git", "node_modules", ".venv", "__pycache__", "dist", "build", ".pytest_cache"}
_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{1,}")


def _tokenize(text: str) -> List[str]:
    out: List[str] = []
    for tok in _TOKEN_RE.findall(text):
        low = tok.lower()
        out.append(low)
        # Split snake_case and CamelCase parts for better symbol matching.
        parts = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", tok).lower().split("_")
        if len(parts) > 1:
            out.extend(p for p in parts if len(p) > 1)
    return out


def localize_files(repo_root: Path, query: str, top_k: int = 8, include_tests: bool = False) -> List[Tuple[str, float]]:
    """Rank repository source files by BM25 + path/symbol match against query."""
    docs: Dict[str, List[str]] = {}
    for p in sorted(repo_root.rglob("*")):
        if not p.is_file() or any(part in _SKIP_PARTS for part in p.parts):
            continue
        if p.suffix not in (".py", ".ts", ".tsx", ".js", ".yaml", ".yml", ".json", ".toml", ".md"):
            continue
        if not include_tests and (p.name.startswith("test_") or "hidden_tests" in p.name):
            continue
        rel = p.relative_to(repo_root).as_posix()
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")[:80_000]
        except Exception:
            continue
        docs[rel] = _tokenize(rel + "\n" + text)

    if not docs:
        return []

    q_tokens = _tokenize(query)
    if not q_tokens:
        return [(k, 0.0) for k in sorted(docs.keys())[:top_k]]

    n_docs = len(docs)
    avgdl = sum(len(toks) for toks in docs.values()) / max(n_docs, 1)
    df: Counter[str] = Counter()
    for toks in docs.values():
        for t in set(toks):
            df[t] += 1

    k1 = 1.5
    b = 0.75
    q_set = set(q_tokens)
    scored: List[Tuple[str, float]] = []
    for rel, toks in docs.items():
        tf = Counter(toks)
        dl = len(toks)
        score = 0.0
        for qt in q_tokens:
            if qt not in tf:
                continue
            idf = math.log(1.0 + (n_docs - df[qt] + 0.5) / (df[qt] + 0.5))
            num = tf[qt] * (k1 + 1.0)
            den = tf[qt] + k1 * (1.0 - b + b * dl / max(avgdl, 1.0))
            score += idf * (num / den)
        # Boost direct filename matches.
        stem_tokens = set(_tokenize(Path(rel).stem))
        overlap = len(stem_tokens & q_set)
        score += 1.2 * overlap
        scored.append((rel, round(score, 4)))

    scored.sort(key=lambda item: (-item[1], item[0]))
    return scored[:top_k]
