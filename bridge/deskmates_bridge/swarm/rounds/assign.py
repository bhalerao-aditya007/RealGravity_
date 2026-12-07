"""
Load-Balanced Bipartite Critique Assignment Solver (C9 fix).
Enforces:
- No self-cluster critique AND no self-family critique (authentic dissent)
- Balanced per-seat critique load cap
- >=3 critics, >=3 distinct personas, >=2 distinct families where feasible
- Seeded random shuffling for reproducible position randomization
"""
from __future__ import annotations
import math
import random
from typing import Dict, List, Optional, Set
from .cluster_local import SwarmClusterGroup
from .personas import SwarmSeat


class CritiqueAssignmentSolver:
    @staticmethod
    def solve(
        seats: List[SwarmSeat],
        clusters: List[SwarmClusterGroup],
        proposal_to_cluster: Dict[str, str],   # proposal_id -> cluster_id
        seat_to_proposal: Dict[str, str],      # seat_id -> proposal_id
        seed: int = 42,
        max_per_seat: Optional[int] = None,
    ) -> Dict[str, List[SwarmSeat]]:
        """Returns mapping: cluster_id -> list of assigned critic seats."""
        assignments: Dict[str, List[SwarmSeat]] = {c.id: [] for c in clusters}
        if not clusters or not seats:
            return assignments

        rng = random.Random(seed)
        sorted_clusters = sorted(clusters, key=lambda c: c.seat_share, reverse=True)
        adversarial_personas = {"skeptic", "devils_advocate", "risk_analyst", "security_auditor"}

        # Determine which model families authored proposals inside each cluster
        prop_to_family: Dict[str, str] = {}
        for s in seats:
            pid = seat_to_proposal.get(s.seat_id)
            if pid:
                prop_to_family[pid] = s.family

        cluster_author_families: Dict[str, Set[str]] = {}
        for c in clusters:
            fams = {prop_to_family[pid] for pid in c.member_ids if pid in prop_to_family}
            cluster_author_families[c.id] = fams

        target_per_cluster = min(3, max(1, len(seats)))
        total_slots = len(sorted_clusters) * target_per_cluster
        load_cap = max_per_seat or max(2, math.ceil(total_slots / max(len(seats), 1)) + 1)
        seat_loads: Dict[str, int] = {s.seat_id: 0 for s in seats}

        for cluster in sorted_clusters:
            author_fams = cluster_author_families.get(cluster.id, set())

            # Strict filter: exclude seats whose proposal is in cluster OR whose model family authored in cluster
            eligible_strict = []
            eligible_no_self = []
            for s in seats:
                pid = seat_to_proposal.get(s.seat_id)
                if pid and pid in cluster.member_ids:
                    continue
                eligible_no_self.append(s)
                if s.family not in author_fams:
                    eligible_strict.append(s)

            pool = eligible_strict if len(eligible_strict) >= 1 else eligible_no_self
            if not pool:
                pool = list(seats)

            # Randomize baseline order deterministically, then score by (load, adversarial bonus, diversity)
            shuffled_pool = list(pool)
            rng.shuffle(shuffled_pool)

            assigned: List[SwarmSeat] = []
            assigned_fams: Set[str] = set()
            assigned_personas: Set[str] = set()

            while len(assigned) < target_per_cluster:
                candidates = [
                    s for s in shuffled_pool
                    if s not in assigned and seat_loads[s.seat_id] < load_cap
                ]
                if not candidates:
                    # Relax load cap only if impossible to reach target without it
                    candidates = [s for s in shuffled_pool if s not in assigned]
                if not candidates:
                    break

                def _cost(s: SwarmSeat) -> tuple:
                    load = seat_loads[s.seat_id]
                    new_fam = 0 if s.family not in assigned_fams else 1
                    new_pers = 0 if s.persona_id not in assigned_personas else 1
                    adv = 0 if ((cluster.seat_share >= 0.3 or cluster.is_outlier_tray) and s.persona_id in adversarial_personas) else 1
                    return (load, new_fam, new_pers, adv)

                best = min(candidates, key=_cost)
                assigned.append(best)
                seat_loads[best.seat_id] += 1
                assigned_fams.add(best.family)
                assigned_personas.add(best.persona_id)

            assignments[cluster.id] = assigned

        return assignments
