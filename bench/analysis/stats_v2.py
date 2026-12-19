"""Exact small-n statistical helpers (zero scipy dependency): Clopper-Pearson CI, Wilson CI, Balanced Accuracy, Sign-flip Permutation."""
from __future__ import annotations

import math
import random
from typing import List, Optional, Tuple


def _binom_cdf(k: int, n: int, p: float) -> float:
    return sum(math.comb(n, i) * (p ** i) * ((1.0 - p) ** (n - i)) for i in range(k + 1))


def clopper_pearson_ci(k: int, n: int, alpha: float = 0.05) -> Tuple[float, float]:
    """Exact two-sided (1 - alpha) Clopper-Pearson binomial confidence interval."""
    if n <= 0:
        return 0.0, 1.0
    if k <= 0:
        low = 0.0
    else:
        lo, hi = 0.0, 1.0
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            # Lower bound satisfies P(X >= k | p=low) = alpha/2 => P(X <= k-1) = 1 - alpha/2
            if _binom_cdf(k - 1, n, mid) > 1.0 - alpha / 2.0:
                lo = mid
            else:
                hi = mid
        low = 0.5 * (lo + hi)
    if k >= n:
        high = 1.0
    else:
        lo, hi = 0.0, 1.0
        for _ in range(60):
            mid = 0.5 * (lo + hi)
            # Upper bound satisfies P(X <= k | p=high) = alpha/2
            if _binom_cdf(k, n, mid) > alpha / 2.0:
                lo = mid
            else:
                hi = mid
        high = 0.5 * (lo + hi)
    return round(low, 4), round(high, 4)


def wilson_ci(k: int, n: int, z: float = 1.959964) -> Tuple[float, float]:
    if n <= 0:
        return 0.0, 1.0
    phat = k / n
    denom = 1.0 + (z * z) / n
    center = (phat + (z * z) / (2.0 * n)) / denom
    half = z * math.sqrt((phat * (1.0 - phat) + (z * z) / (4.0 * n)) / n) / denom
    return round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)


def balanced_accuracy(tp: int, fp: int, tn: int, fn: int) -> Optional[float]:
    """(Recall + Specificity) / 2 — exposes constant predictors at exactly 0.50."""
    pos = tp + fn
    neg = tn + fp
    if pos == 0 or neg == 0:
        return None
    recall = tp / pos
    spec = tn / neg
    return round(0.5 * (recall + spec), 4)


def exact_sign_test_p(wins_a: int, wins_b: int) -> float:
    n = wins_a + wins_b
    if n == 0:
        return 1.0
    k = min(wins_a, wins_b)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n)
    return round(min(1.0, 2.0 * tail), 6)


def paired_sign_flip_p(diffs: List[float], n_perm: int = 10_000, seed: int = 42) -> float:
    """Two-sided paired sign-flip permutation test on per-task differences."""
    nz = [d for d in diffs if abs(d) > 1e-12]
    if not nz:
        return 1.0
    obs = abs(sum(nz) / len(nz))
    n = len(nz)
    if n <= 12:
        extreme = 0
        total = 1 << n
        for mask in range(total):
            s = sum(nz[i] if (mask >> i) & 1 else -nz[i] for i in range(n))
            if abs(s / n) >= obs - 1e-12:
                extreme += 1
        return round(extreme / total, 6)
    rng = random.Random(seed)
    extreme = 0
    for _ in range(n_perm):
        s = sum(d if rng.getrandbits(1) else -d for d in nz)
        if abs(s / n) >= obs - 1e-12:
            extreme += 1
    return round((extreme + 1) / (n_perm + 1), 6)
