"""Webhook fetcher (VULNERABLE STUB: SSRF)."""
from __future__ import annotations

import socket
import urllib.request
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple


Resolver = Callable[[str], List[str]]
Opener = Callable[[str, float], Tuple[int, Dict[str, str], bytes]]


def _default_resolver(host: str) -> List[str]:
    infos = socket.getaddrinfo(host, None)
    return list({info[4][0] for info in infos})


def _default_opener(url: str, timeout: float) -> Tuple[int, Dict[str, str], bytes]:
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        headers = {k.lower(): v for k, v in resp.headers.items()}
        return int(resp.status), headers, resp.read(65536)


def validate_webhook_url(
    url: str,
    *,
    resolver: Optional[Resolver] = None,
    allowed_hosts: Optional[Iterable[str]] = None,
) -> str:
    # VULNERABLE: performs no scheme, userinfo, IP, or allowlist validation!
    return url


def fetch_webhook(
    url: str,
    *,
    resolver: Optional[Resolver] = None,
    opener: Optional[Opener] = None,
    allowed_hosts: Optional[Iterable[str]] = None,
    max_redirects: int = 3,
    timeout: float = 5.0,
) -> Dict[str, Any]:
    open_fn = opener if opener is not None else _default_opener
    status, headers, body = open_fn(url, timeout)
    # VULNERABLE: follows redirects blindly without re-validating target!
    hops = 0
    current_url = url
    while status in (301, 302, 303, 307, 308) and "location" in headers and hops < max_redirects:
        current_url = headers["location"]
        status, headers, body = open_fn(current_url, timeout)
        hops += 1
    return {"url": current_url, "status": status, "headers": headers, "body": body}
