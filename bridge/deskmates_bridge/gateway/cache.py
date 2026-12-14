"""
Data-Class & Repo-State Partitioned Semantic Cache (#9):
Caches deterministic (temperature == 0) LLM responses using normalized dense vector
cosine similarity (`similarity >= 0.98` default) backed by SQLite (`semantic_cache`)
and an in-memory per-partition index.

Security invariant:
  partition_key = sha256(f"{data_class}|{privacy_mode}|{repo_state_hash}|{alias}")
  Class-R private prompts NEVER match Class-P entries, and repo state changes
  immediately invalidate stale code responses.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..swarm.store.repo import SwarmRepository


def _default_embed(text: str, dim: int = 256) -> List[float]:
    """
    Fast, offline, zero-dependency signed feature-hashing dense embedding over
    lowercased words and character 3-grams, L2-normalized.
    """
    clean = re.sub(r"[^a-z0-9_]+", " ", (text or "").lower()).strip()
    vec = [0.0] * dim
    if not clean:
        return vec
    words = clean.split()
    for w in words:
        h = int.from_bytes(hashlib.blake2b(w.encode("utf-8"), digest_size=8).digest(), "little")
        idx = h % dim
        sign = 1.0 if ((h >> 8) & 1) == 0 else -1.0
        vec[idx] += sign * 2.0
    padded = f" {clean} "
    for i in range(max(0, len(padded) - 2)):
        tri = padded[i : i + 3]
        h = int.from_bytes(hashlib.blake2b(tri.encode("utf-8"), digest_size=8).digest(), "little")
        idx = h % dim
        sign = 1.0 if ((h >> 8) & 1) == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [v / norm for v in vec]
    return vec


def cosine_similarity(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b))


@dataclass
class CacheHit:
    cache_id: str
    similarity: float
    content: str
    tokens_in: int
    tokens_out: int


class SemanticCache:
    def __init__(
        self,
        repo: Optional[SwarmRepository] = None,
        *,
        similarity_threshold: float = 0.98,
        embed_fn: Optional[Callable[[str], List[float]]] = None,
        max_entries_per_partition: int = 128,
    ) -> None:
        self.repo = repo
        self.similarity_threshold = similarity_threshold
        self.embed_fn = embed_fn or _default_embed
        self.max_entries_per_partition = max_entries_per_partition
        self._mem: Dict[str, List[Dict[str, Any]]] = {}

    @staticmethod
    def make_partition_key(
        *,
        data_class: str,
        privacy_mode: str,
        repo_state_hash: str,
        model_alias: str,
    ) -> str:
        raw = f"{data_class}|{privacy_mode}|{repo_state_hash}|{model_alias}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    @staticmethod
    def canonical_prompt(messages: List[Dict[str, Any]]) -> str:
        return "\n".join(f"{m.get('role', 'user')}:{m.get('content', '')}" for m in messages)

    def _load_partition(self, partition_key: str) -> List[Dict[str, Any]]:
        if partition_key in self._mem:
            return self._mem[partition_key]
        entries: List[Dict[str, Any]] = []
        if self.repo is not None:
            with self.repo._lock:
                cur = self.repo.conn.execute(
                    """
                    SELECT cache_id, prompt_text, embedding_json, response_json
                    FROM semantic_cache
                    WHERE partition_key = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (partition_key, self.max_entries_per_partition),
                )
                for row in cur.fetchall():
                    try:
                        entries.append({
                            "cache_id": row["cache_id"],
                            "prompt_text": row["prompt_text"],
                            "embedding": json.loads(row["embedding_json"]),
                            "response": json.loads(row["response_json"]),
                        })
                    except Exception:
                        continue
        self._mem[partition_key] = entries
        return entries

    def lookup(
        self,
        *,
        messages: List[Dict[str, Any]],
        data_class: str,
        privacy_mode: str,
        repo_state_hash: str,
        model_alias: str,
    ) -> Optional[CacheHit]:
        pkey = self.make_partition_key(
            data_class=data_class,
            privacy_mode=privacy_mode,
            repo_state_hash=repo_state_hash,
            model_alias=model_alias,
        )
        prompt_text = self.canonical_prompt(messages)
        q_vec = self.embed_fn(prompt_text)
        entries = self._load_partition(pkey)

        best_sim = -1.0
        best_entry: Optional[Dict[str, Any]] = None
        for entry in entries:
            sim = 1.0 if entry["prompt_text"] == prompt_text else cosine_similarity(q_vec, entry["embedding"])
            if sim > best_sim:
                best_sim = sim
                best_entry = entry

        if best_entry is not None and best_sim >= self.similarity_threshold:
            resp = best_entry["response"]
            if self.repo is not None:
                cid = best_entry["cache_id"]
                self.repo.enqueue_write(
                    lambda: self.repo.conn.execute(
                        "UPDATE semantic_cache SET hits = hits + 1 WHERE cache_id = ?",
                        (cid,),
                    )
                )
            return CacheHit(
                cache_id=best_entry["cache_id"],
                similarity=round(best_sim, 4),
                content=str(resp.get("content", "")),
                tokens_in=int(resp.get("tokens_in", 0)),
                tokens_out=int(resp.get("tokens_out", 0)),
            )
        return None

    def store(
        self,
        *,
        messages: List[Dict[str, Any]],
        data_class: str,
        privacy_mode: str,
        repo_state_hash: str,
        model_alias: str,
        content: str,
        tokens_in: int,
        tokens_out: int,
    ) -> str:
        pkey = self.make_partition_key(
            data_class=data_class,
            privacy_mode=privacy_mode,
            repo_state_hash=repo_state_hash,
            model_alias=model_alias,
        )
        prompt_text = self.canonical_prompt(messages)
        vec = self.embed_fn(prompt_text)
        cid = hashlib.sha256(f"{pkey}|{prompt_text}".encode("utf-8")).hexdigest()[:24]
        resp_obj = {"content": content, "tokens_in": tokens_in, "tokens_out": tokens_out}

        entries = self._load_partition(pkey)
        entries.insert(
            0,
            {
                "cache_id": cid,
                "prompt_text": prompt_text,
                "embedding": vec,
                "response": resp_obj,
            },
        )
        if len(entries) > self.max_entries_per_partition:
            del entries[self.max_entries_per_partition :]

        if self.repo is not None:
            vec_json = json.dumps(vec)
            resp_json = json.dumps(resp_obj)
            now = time.time()

            def _persist() -> None:
                with self.repo.conn:
                    self.repo.conn.execute(
                        """
                        INSERT OR REPLACE INTO semantic_cache
                        (cache_id, partition_key, data_class, privacy_mode, repo_state_hash, model_alias, prompt_text, embedding_json, response_json, tokens_saved, hits, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                        """,
                        (cid, pkey, data_class, privacy_mode, repo_state_hash, model_alias, prompt_text, vec_json, resp_json, tokens_in + tokens_out, now),
                    )

            self.repo.enqueue_write(_persist)
        return cid
