"""
Effective Swarm Size (N_eff) & Correlated-Error Auditing (WP-15 / §9.4).
Implements Kish design effect: N_eff = N / (1 + (N - 1) * rho)
Enforces 30-task minimum sample rule before claiming a reliable estimate.
"""
from __future__ import annotations
import random
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
import numpy as np

MIN_TASKS_FOR_NEFF = 30


@dataclass
class NeffReport:
    n_nominal: int
    n_tasks: int
    status: str  # "ok" | "insufficient_data"
    rho: Optional[float]
    n_eff: Optional[float]
    ci_low: Optional[float]
    ci_high: Optional[float]


def estimate_pairwise_error_correlation(error_matrix: np.ndarray) -> float:
    """
    error_matrix shape: (n_tasks, n_seats), binary 1=error, 0=correct.
    Returns mean off-diagonal Pearson correlation clamped to [0.0, 1.0].
    """
    n_tasks, n_seats = error_matrix.shape
    if n_seats < 2 or n_tasks < 2:
        return 0.0
    corrs: List[float] = []
    for i in range(n_seats):
        for j in range(i + 1, n_seats):
            xi = error_matrix[:, i]
            xj = error_matrix[:, j]
            if np.std(xi) == 0.0 or np.std(xj) == 0.0:
                continue
            r = float(np.corrcoef(xi, xj)[0, 1])
            if not np.isnan(r):
                corrs.append(max(0.0, r))
    return float(np.mean(corrs)) if corrs else 0.0


def compute_n_eff(
    error_outcomes_by_seat: Dict[str, List[int]],
    *,
    min_tasks: int = MIN_TASKS_FOR_NEFF,
    bootstrap_iters: int = 200,
    seed: int = 42,
) -> NeffReport:
    seats = list(error_outcomes_by_seat.keys())
    n_nominal = len(seats)
    if not seats:
        return NeffReport(0, 0, "insufficient_data", None, None, None, None)

    n_tasks = min(len(v) for v in error_outcomes_by_seat.values())
    if n_tasks < min_tasks:
        return NeffReport(
            n_nominal=n_nominal,
            n_tasks=n_tasks,
            status="insufficient_data",
            rho=None,
            n_eff=None,
            ci_low=None,
            ci_high=None,
        )

    mat = np.asarray([error_outcomes_by_seat[s][:n_tasks] for s in seats], dtype=np.float64).T
    rho = estimate_pairwise_error_correlation(mat)
    n_eff = n_nominal / (1.0 + max(n_nominal - 1, 0) * rho)

    rng = random.Random(seed)
    boot_vals: List[float] = []
    for _ in range(bootstrap_iters):
        idx = [rng.randrange(n_tasks) for _ in range(n_tasks)]
        sub = mat[idx, :]
        r_b = estimate_pairwise_error_correlation(sub)
        boot_vals.append(n_nominal / (1.0 + max(n_nominal - 1, 0) * r_b))
    ci_low = float(np.percentile(boot_vals, 2.5))
    ci_high = float(np.percentile(boot_vals, 97.5))

    return NeffReport(
        n_nominal=n_nominal,
        n_tasks=n_tasks,
        status="ok",
        rho=round(rho, 4),
        n_eff=round(n_eff, 2),
        ci_low=round(ci_low, 2),
        ci_high=round(ci_high, 2),
    )
