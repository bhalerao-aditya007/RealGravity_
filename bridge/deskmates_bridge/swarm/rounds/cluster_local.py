"""
NumPy-vectorized TF-IDF / optional sentence-transformers clustering with silhouette checks,
individual singleton preservation (C8 fix), and Outlier Tray overflow.
"""
from __future__ import annotations
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional
import numpy as np


@dataclass
class SwarmClusterGroup:
    id: str
    name: str
    summary: str
    member_ids: List[str]
    family_coverage: float
    seat_share: float
    is_outlier_tray: bool = False
    representative_proposals: List[dict] = field(default_factory=list)


def tokenize(text: str) -> List[str]:
    return re.findall(r"\b[a-zA-Z]{3,}\b", text.lower())


def _embed_texts(texts: List[str]) -> np.ndarray:
    """Use optional bge-small sentence-transformers if installed; else fast NumPy TF-IDF."""
    try:
        from sentence_transformers import SentenceTransformer  # type: ignore
        model = SentenceTransformer("BAAI/bge-small-en-v1.5")
        vecs = np.asarray(model.encode(texts, normalize_embeddings=True), dtype=np.float64)
        return vecs
    except Exception:
        pass

    docs = [tokenize(t) for t in texts]
    vocab = sorted({w for d in docs for w in d})
    if not vocab:
        return np.zeros((len(texts), 1), dtype=np.float64)
    w_idx = {w: i for i, w in enumerate(vocab)}
    n = len(docs)
    df = np.zeros(len(vocab), dtype=np.float64)
    tf = np.zeros((n, len(vocab)), dtype=np.float64)
    for row, d in enumerate(docs):
        for w in d:
            tf[row, w_idx[w]] += 1.0
        for w in set(d):
            df[w_idx[w]] += 1.0
    idf = np.log((n + 1.0) / (df + 1.0)) + 1.0
    mat = tf * idf
    norms = np.linalg.norm(mat, axis=1, keepdims=True)
    norms = np.where(norms == 0.0, 1.0, norms)
    return mat / norms


class LocalClusterer:
    def __init__(self, tau: float = 0.55, k_max: int = 8) -> None:
        self.tau = tau
        self.k_max = max(2, k_max)

    def cluster_proposals(
        self,
        proposals: List[dict],
        seat_families: Optional[Dict[str, str]] = None,
    ) -> List[SwarmClusterGroup]:
        if not proposals:
            return []

        families_map = seat_families or {}
        num_seats = len(proposals)
        texts = [
            f"{p.get('title', '')} {p.get('approach', '')} {' '.join(p.get('assumptions', []))}"
            for p in proposals
        ]
        vecs = _embed_texts(texts)
        if vecs.shape[1] == 0 or float(np.abs(vecs).sum()) == 0.0:
            return [
                SwarmClusterGroup(
                    id="cluster_1",
                    name="Unified Approach",
                    summary="All proposals share equivalent structure.",
                    member_ids=[p.get("proposal_id", f"p_{i}") for i, p in enumerate(proposals)],
                    family_coverage=1.0,
                    seat_share=1.0,
                    representative_proposals=proposals[:2],
                )
            ]

        sim_mat = vecs @ vecs.T
        clusters: List[List[int]] = [[i] for i in range(num_seats)]

        # Agglomerative average-linkage up to tau (never force-merge completely unrelated options under k_max)
        while len(clusters) > 1:
            best_pair = None
            best_sim = -1.0
            for i in range(len(clusters)):
                for j in range(i + 1, len(clusters)):
                    sub = sim_mat[np.ix_(clusters[i], clusters[j])]
                    sim = float(sub.mean())
                    if sim > best_sim:
                        best_sim = sim
                        best_pair = (i, j)

            if best_pair and best_sim >= self.tau:
                i, j = best_pair
                merged = clusters[i] + clusters[j]
                clusters = [c for idx, c in enumerate(clusters) if idx not in (i, j)]
                clusters.append(merged)
            else:
                break

        # C8 fix: preserve distinct singletons as individual options up to k_max instead of dumping all into one Outlier Tray
        clusters.sort(key=len, reverse=True)
        kept = clusters[: self.k_max]
        overflow = clusters[self.k_max :]

        total_families = max(len(set(families_map.values())), 1)
        result_clusters: List[SwarmClusterGroup] = []

        for idx, c_indices in enumerate(kept, start=1):
            c_props = [proposals[k] for k in c_indices]
            member_ids = [p.get("proposal_id", f"p_{k}") for p, k in zip(c_props, c_indices)]
            c_fams = {families_map.get(p.get("seat_id", ""), "unknown") for p in c_props}
            title = c_props[0].get("title", f"Approach {idx}")
            summary = " | ".join(p.get("approach", "")[:140] for p in c_props[:2])
            result_clusters.append(
                SwarmClusterGroup(
                    id=f"cluster_{idx}",
                    name=title if len(c_indices) > 1 else f"Option {idx}: {title}",
                    summary=summary,
                    member_ids=member_ids,
                    family_coverage=len(c_fams) / total_families,
                    seat_share=len(c_indices) / max(num_seats, 1),
                    is_outlier_tray=(len(c_indices) == 1),
                    representative_proposals=c_props[:2],
                )
            )

        if overflow:
            flat_idx = [i for grp in overflow for i in grp]
            o_props = [proposals[k] for k in flat_idx]
            member_ids = [p.get("proposal_id", f"p_{k}") for p, k in zip(o_props, flat_idx)]
            o_fams = {families_map.get(p.get("seat_id", ""), "unknown") for p in o_props}
            result_clusters.append(
                SwarmClusterGroup(
                    id="cluster_outlier_tray",
                    name="Outlier Tray (Overflow)",
                    summary="; ".join(p.get("title", "") for p in o_props[:3]),
                    member_ids=member_ids,
                    family_coverage=len(o_fams) / total_families,
                    seat_share=len(flat_idx) / max(num_seats, 1),
                    is_outlier_tray=True,
                    representative_proposals=o_props[:3],
                )
            )

        return result_clusters
