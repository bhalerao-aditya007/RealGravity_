# Benchmark Corpus (`backend/evals`)

## What
`backend/evals/tasks/` holds the isolated benchmark coding tasks (`task-01` through `task-42`). Each task directory contains:
- `prompt.txt`: Problem statement given to the candidate solver / swarm.
- `repo/`: Seed repository files exposed to the agent workspace.
- `hidden_tests.py`: Independent pytest verification suite held outside the agent's write prompt and evaluated after candidate generation.

## Why
Phase-2 benchmarking (R1 & R2) requires unique, unambiguous task identifiers (`task-01`..`task-42`) so manifests, per-task scores, and baseline-vs-swarm comparisons never collide on numeric prefixes (`task-11`..`task-22` previously had duplicate IDs across two task batches and were renumbered cleanly to `task-31`..`task-42` in S0 Hygiene).

## Alternatives Rejected
- **Suffixing duplicate IDs (e.g., `task-11a`/`task-11b`):** Breaks numeric sorting and regex checks expecting `task-NN`.
- **Deleting the 12 colliding tasks:** Shrinks the corpus back below 30 tasks, breaking statistical power (`N >= 30`).

## Failure Modes
- **Duplicate `task-NN` prefixes:** Enforced by `test_s0_eval_task_ids_unique_and_non_empty` in `bridge/tests/swarm/test_phase0a_hygiene.py`.
- **Hidden test leakage:** If `hidden_tests.py` were copied into the agent workspace before generation, candidate agents could overfit directly to hidden assertions (addressed separately in S2 eval isolation).

## How to Test
```bash
pytest bridge/tests/swarm/test_phase0a_hygiene.py bridge/tests/swarm/test_eval_pareto_and_finops.py -v
```
