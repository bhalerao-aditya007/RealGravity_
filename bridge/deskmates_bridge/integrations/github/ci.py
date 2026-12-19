"""
GitHub Actions check-run polling with quiescence + safe failed-job log fetching (MC-3 §9.4).
"""
from __future__ import annotations

import hashlib
import random
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlparse

import httpx

from ...gateway.clock import Clock
from ...swarm.privacy.redact import redact_text
from .client import GitHubClient, GitHubError

FAIL_CONCLUSIONS = {"failure", "timed_out", "cancelled", "action_required", "startup_failure", "stale"}
PASS_CONCLUSIONS = {"success", "neutral", "skipped"}
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z\s+")
_JOB_ID_RE = re.compile(r"/job/(\d+)")
_ALLOWED_LOG_HOST_SUFFIXES = (".githubusercontent.com", ".blob.core.windows.net")


@dataclass
class FailedJob:
    job_id: Optional[int]
    name: str
    conclusion: str
    details_url: str
    summary: str


@dataclass
class CiResult:
    conclusion: str  # success | failure | no_ci | timeout
    runs: List[Dict[str, Any]] = field(default_factory=list)
    failed_jobs: List[FailedJob] = field(default_factory=list)


def classify_check_runs(runs: List[Dict[str, Any]]) -> CiResult:
    if not runs:
        return CiResult("no_ci", [])
    failed: List[FailedJob] = []
    for c in runs:
        concl = str(c.get("conclusion") or "").lower()
        if concl in FAIL_CONCLUSIONS:
            url = str(c.get("details_url") or "")
            m = _JOB_ID_RE.search(url)
            jid = int(m.group(1)) if m else None
            out = c.get("output") or {}
            failed.append(
                FailedJob(
                    job_id=jid,
                    name=str(c.get("name") or "job"),
                    conclusion=concl,
                    details_url=url,
                    summary=str(out.get("summary") or out.get("title") or "")[:400],
                )
            )
    if failed:
        return CiResult("failure", runs, failed)
    if all(str(c.get("conclusion") or "").lower() in PASS_CONCLUSIONS for c in runs):
        return CiResult("success", runs, [])
    return CiResult("failure", runs, failed)


async def wait_for_ci(
    client: GitHubClient,
    repo: str,
    sha: str,
    *,
    clock: Clock,
    rng: Optional[random.Random] = None,
    grace_s: float = 75.0,
    timeout_s: float = 900.0,
    poll_min: float = 5.0,
    poll_max: float = 30.0,
    on_tick: Optional[Callable[[List[Dict[str, Any]]], None]] = None,
    run_id: Optional[str] = None,
) -> CiResult:
    """
    Poll check-runs until all GitHub Actions jobs complete across 2 consecutive identical
    snapshots (quiescence guard against late-registering matrix jobs).
    """
    rand = rng or random.Random()
    start = clock.now()
    interval = poll_min
    prev_sig: Optional[tuple[int, ...]] = None

    while True:
        r = await client.request(
            "GET",
            f"/repos/{repo}/commits/{sha}/check-runs",
            params={"per_page": 100, "filter": "latest"},
            etag_key=f"cr:{sha}",
            run_id=run_id,
        )
        data = r.json()
        raw_runs = data.get("check_runs") or []
        runs = [c for c in raw_runs if (c.get("app") or {}).get("slug") == "github-actions"]
        done = bool(runs) and all(c.get("status") == "completed" for c in runs)
        sig = tuple(sorted(int(c.get("id", 0)) for c in runs))

        if done and sig == prev_sig:
            return classify_check_runs(runs)
        prev_sig = sig if done else None

        elapsed = clock.now() - start
        if not runs and elapsed > grace_s:
            return CiResult("no_ci", runs)
        if elapsed > timeout_s:
            return CiResult("timeout", runs)

        if on_tick is not None:
            try:
                on_tick(runs)
            except Exception:
                pass

        await clock.sleep(interval * (0.85 + 0.3 * rand.random()))
        interval = min(poll_max, interval * 1.5)


def condense_log(text: str, max_chars: int = 6000) -> str:
    """Strip ANSI & leading timestamps, keep pytest summary + tail, redact secrets, cap size."""
    cleaned_lines: List[str] = []
    for raw in (text or "").splitlines():
        line = _ANSI_RE.sub("", raw)
        line = _TS_RE.sub("", line)
        cleaned_lines.append(line)

    summary_lines: List[str] = []
    in_summary = False
    for line in cleaned_lines:
        if "short test summary info" in line.lower():
            in_summary = True
            summary_lines.append(line)
            continue
        if in_summary:
            if line.startswith("=") and len(line) > 10 and "summary" not in line.lower():
                in_summary = False
                summary_lines.append(line)
            else:
                summary_lines.append(line)

    tail = cleaned_lines[-120:]
    if summary_lines:
        combined = "\n".join(summary_lines) + "\n---\n" + "\n".join(tail)
    else:
        combined = "\n".join(tail)
    redacted, _ = redact_text(combined)
    if len(redacted) > max_chars:
        return redacted[-max_chars:]
    return redacted


def failure_fingerprint(logs: List[str] | str) -> str:
    """Stable SHA-256 fingerprint over sorted FAILED/ERROR lines (fallback: last non-empty line)."""
    text = "\n".join(logs) if isinstance(logs, list) else (logs or "")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    key = sorted({ln for ln in lines if ln.startswith(("FAILED ", "ERROR "))})
    basis = "\n".join(key) if key else (lines[-1] if lines else "empty")
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()


def is_allowed_log_host(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(host.endswith(suf) for suf in _ALLOWED_LOG_HOST_SUFFIXES)


async def fetch_job_log(
    client: GitHubClient,
    repo: str,
    job_id: int,
    *,
    max_chars: int = 6000,
    plain_http: Optional[httpx.AsyncClient] = None,
    run_id: Optional[str] = None,
) -> str:
    """Fetch failed job log safely (SSRF host allowlist + NO Authorization header on redirect)."""
    r = await client.request(
        "GET",
        f"/repos/{repo}/actions/jobs/{job_id}/logs",
        ok=(200, 302),
        run_id=run_id,
    )
    if r.status_code == 302:
        loc = r.headers.get("location") or ""
        if not is_allowed_log_host(loc):
            raise GitHubError("unexpected log host", status=400)
        if plain_http is not None:
            resp = await plain_http.get(loc, follow_redirects=False)
            text = resp.text[:5_000_000]
        else:
            async with httpx.AsyncClient(timeout=20.0) as plain:
                resp = await plain.get(loc, follow_redirects=False)
                text = resp.text[:5_000_000]
    else:
        text = r.text[:5_000_000]
    return condense_log(text, max_chars=max_chars)
