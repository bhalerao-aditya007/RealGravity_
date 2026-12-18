# Swarm Scheduler (`bridge/deskmates_bridge/swarm/scheduler`)

## What
The `scheduler` package enforces pre-flight capacity admission (`admission.py`), tracks per-provider/model rate buckets (`planner_capacity.py`), and profiles upstream endpoints (`profiler.py`) before a Swarm run launches.

## Why
Multi-agent runs fan out aggressively. Computing planned API calls (`3N + ceil(N/10) + 6` for deliberative protocols) against each provider's usable RPM/TPM capacity (90% safety margin in `CapacityBucket`) prevents launching workloads that exhaust free-tier quotas mid-run.

## Alternatives Rejected
- **`KeyringResolver` (`keyring.py`, removed in S0 Hygiene):** Previously offered an unused API-key rotation stub outside the unified gateway (`gateway/lane.py` + `.env` config). Cut because having two key-resolution paths causes drift and security-audit confusion.
- **Letting runs launch unchecked and fail on `429`:** Causes partial wasted runs and obscured verdicts instead of failing fast with `DOES_NOT_FIT` or `FITS_WITH_THROTTLE`.

## Failure Modes
- **Stale capacity metadata:** Static `rpm`/`tpm` defaults in `CapacityBucket` (`30.0` RPM / `6000.0` TPM) can misestimate if live headers aren't probed first via `CapacityProfiler.profile_bucket`.
- **Simulated probe fallback:** Calling `profile_bucket` with `probe_func=None` sets a synthetic `2.5s` `p50_latency_s`; production startup must supply a real `probe_func`.

## How to Test
```bash
pytest bridge/tests/swarm/test_admission_and_estimator.py bridge/tests/swarm/test_phase0a_hygiene.py -v
```
