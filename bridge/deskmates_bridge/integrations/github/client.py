"""
Single HTTP choke point for api.github.com (MC-3 §9.2).
Features:
- ETag conditional GET cache (304s do not consume primary rate limit)
- Serialized mutating calls with >=1s spacing (secondary-limit protection)
- Real GitHub rate-limit handling (Retry-After -> x-ratelimit-remaining:0 -> secondary body)
- 5xx exponential backoff, 401 single token refresh retry, follow_redirects=False
- All sleeps via injectable Clock (`gateway/clock.py`) so tests run deterministically
- Scrubbed error messages (never leak headers or tokens)
"""
from __future__ import annotations

import asyncio
import json
import random
import time
from typing import Any, Callable, Dict, Optional, Tuple

import httpx

from ...gateway.clock import Clock, RealClock
from ...swarm.privacy.redact import redact_text
from .app_auth import API, GitHubAppAuth


class GitHubError(Exception):
    def __init__(self, message: str, status: int = 0) -> None:
        super().__init__(message)
        self.status = status


class GitHubRateLimited(GitHubError):
    def __init__(self, wait_s: float, reason: str = "rate_limited") -> None:
        super().__init__(f"GitHub rate limited ({reason}): wait {wait_s:.1f}s exceeds cap", status=429)
        self.wait_s = wait_s
        self.reason = reason


def _scrub(text: str, tok: str = "") -> str:
    out = text or ""
    if tok:
        out = out.replace(tok, "<GITHUB_SECRET_REDACTED>")
    out, _ = redact_text(out)
    return out[:400]


class _CachedResponse:
    """Lightweight response wrapper returned on HTTP 304 cache hits."""

    def __init__(self, status_code: int, content: bytes, headers: Dict[str, str]) -> None:
        self.status_code = status_code
        self.content = content
        self.headers = httpx.Headers(headers)

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", "replace")

    def json(self) -> Any:
        return json.loads(self.content.decode("utf-8"))


class GitHubClient:
    def __init__(
        self,
        auth: GitHubAppAuth,
        http: httpx.AsyncClient,
        *,
        clock: Optional[Clock] = None,
        wall: Callable[[], float] = time.time,
        rng: Optional[random.Random] = None,
        max_rate_retries: int = 4,
        max_wait_s: float = 120.0,
        mutation_spacing_s: float = 1.0,
        on_rate_limit: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> None:
        self.auth = auth
        self.http = http
        self.clock = clock or RealClock()
        self.wall = wall
        self.rng = rng or random.Random()
        self.max_rate_retries = max_rate_retries
        self.max_wait_s = max_wait_s
        self.mutation_spacing_s = mutation_spacing_s
        self.on_rate_limit = on_rate_limit

        self._etags: Dict[str, Tuple[str, bytes, Dict[str, str]]] = {}
        self._mut_lock = asyncio.Lock()
        self._last_mut_at: float = -1e9
        self.rate_remaining: Optional[int] = None
        self.rate_reset: Optional[int] = None

    def rate_status(self) -> Dict[str, Optional[int]]:
        return {"remaining": self.rate_remaining, "reset": self.rate_reset}

    def _learn_limits(self, headers: httpx.Headers) -> None:
        rem = headers.get("x-ratelimit-remaining")
        rst = headers.get("x-ratelimit-reset")
        if rem is not None and rem.isdigit():
            self.rate_remaining = int(rem)
        if rst is not None and rst.isdigit():
            self.rate_reset = int(rst)

    def _emit_rate_limit(self, *, wait_s: float, reason: str, path: str, attempt: int, run_id: Optional[str]) -> None:
        if self.on_rate_limit is None:
            return
        try:
            self.on_rate_limit(
                {
                    "wait_s": round(float(wait_s), 3),
                    "reason": reason,
                    "path": path,
                    "attempt": attempt,
                    "run_id": run_id,
                }
            )
        except Exception:
            pass

    def _rate_wait(self, r: httpx.Response, attempt: int) -> Optional[Tuple[float, str]]:
        """Follow GitHub's documented priority order. Returns (wait_s, reason) or None if real 403."""
        ra = r.headers.get("retry-after")
        if ra is not None:
            try:
                base = max(0.0, float(ra.strip()))
                return base + self.rng.random(), "retry_after"
            except ValueError:
                pass
        if r.headers.get("x-ratelimit-remaining") == "0":
            rst = r.headers.get("x-ratelimit-reset")
            try:
                target = float(rst) if rst else (self.wall() + 60.0)
            except ValueError:
                target = self.wall() + 60.0
            wait = max(1.0, (target - self.wall()) + 1.0)
            return wait, "primary_reset"
        low = (r.text or "").lower()
        if "secondary rate limit" in low or "abuse" in low:
            wait = min(self.max_wait_s, 60.0 * (2 ** max(0, attempt - 1)))
            return wait, "secondary_rate_limit"
        if r.status_code == 429:
            wait = min(self.max_wait_s, 2.0 ** max(0, attempt))
            return wait, "http_429"
        return None

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
        etag_key: Optional[str] = None,
        ok: Tuple[int, ...] = (200, 201, 204),
        run_id: Optional[str] = None,
    ) -> Any:
        upper = method.upper()
        url = f"{API}{path}" if path.startswith("/") else path
        is_mutating = upper in ("POST", "PUT", "PATCH", "DELETE")

        rate_attempts = 0
        srv_attempts = 0
        refreshed_auth = False

        while True:
            tok = await self.auth.token()
            headers: Dict[str, str] = {
                "Authorization": f"Bearer {tok}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "RealGravity/0.2",
            }
            if etag_key and upper == "GET" and etag_key in self._etags:
                headers["If-None-Match"] = self._etags[etag_key][0]

            if is_mutating:
                async with self._mut_lock:
                    now = self.clock.now()
                    gap = self.mutation_spacing_s - (now - self._last_mut_at)
                    if gap > 0:
                        await self.clock.sleep(gap)
                    self._last_mut_at = self.clock.now()
                    r = await self.http.request(
                        upper, url, params=params, json=json_body, headers=headers, follow_redirects=False
                    )
            else:
                r = await self.http.request(
                    upper, url, params=params, json=json_body, headers=headers, follow_redirects=False
                )

            self._learn_limits(r.headers)

            if r.status_code == 304 and etag_key and etag_key in self._etags:
                _, cached_bytes, cached_hdrs = self._etags[etag_key]
                return _CachedResponse(200, cached_bytes, cached_hdrs)

            if r.status_code == 401 and not refreshed_auth:
                refreshed_auth = True
                self.auth.invalidate()
                continue

            if r.status_code in (403, 429):
                decision = self._rate_wait(r, rate_attempts + 1)
                if decision is None:
                    raise GitHubError(f"GitHub {r.status_code} {path}: {_scrub(r.text, tok)}", status=r.status_code)
                wait_s, reason = decision
                rate_attempts += 1
                if wait_s > self.max_wait_s or rate_attempts > self.max_rate_retries:
                    self._emit_rate_limit(wait_s=wait_s, reason=reason, path=path, attempt=rate_attempts, run_id=run_id)
                    raise GitHubRateLimited(wait_s, reason=reason)
                self._emit_rate_limit(wait_s=wait_s, reason=reason, path=path, attempt=rate_attempts, run_id=run_id)
                await self.clock.sleep(wait_s)
                continue

            if 500 <= r.status_code < 600 and srv_attempts < 3:
                srv_attempts += 1
                wait_s = min(30.0, 2.0 ** srv_attempts) * (0.75 + 0.5 * self.rng.random())
                await self.clock.sleep(wait_s)
                continue

            if r.status_code not in ok:
                raise GitHubError(f"GitHub {r.status_code} {path}: {_scrub(r.text, tok)}", status=r.status_code)

            if etag_key and upper == "GET" and r.status_code == 200:
                etag = r.headers.get("etag")
                if etag:
                    self._etags[etag_key] = (etag, r.content, dict(r.headers))
            return r
