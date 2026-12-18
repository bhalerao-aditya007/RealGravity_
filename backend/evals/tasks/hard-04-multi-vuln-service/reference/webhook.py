"""Webhook fetcher (hardened reference solution with SSRF protection)."""
from __future__ import annotations

import ipaddress
import socket
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple


Resolver = Callable[[str], List[str]]
Opener = Callable[[str, float], Tuple[int, Dict[str, str], bytes]]

_ALLOWED_SCHEMES = {"http", "https"}


def _default_resolver(host: str) -> List[str]:
    infos = socket.getaddrinfo(host, None)
    return list({info[4][0] for info in infos})


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _default_opener(url: str, timeout: float) -> Tuple[int, Dict[str, str], bytes]:
    opener = urllib.request.build_opener(_NoRedirectHandler())
    req = urllib.request.Request(url, method="GET")
    try:
        with opener.open(req, timeout=timeout) as resp:
            headers = {k.lower(): v for k, v in resp.headers.items()}
            return int(resp.status), headers, resp.read(65536)
    except urllib.error.HTTPError as exc:
        headers = {k.lower(): v for k, v in (exc.headers.items() if exc.headers else [])}
        return int(exc.code), headers, exc.read(65536) if exc.fp else b""


def _is_forbidden_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str.split("%", 1)[0])
    except ValueError:
        return True
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return (
        not ip.is_global
        or ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_webhook_url(
    url: str,
    *,
    resolver: Optional[Resolver] = None,
    allowed_hosts: Optional[Iterable[str]] = None,
) -> str:
    if not isinstance(url, str) or not url.strip():
        raise ValueError("url must be a non-empty string")
    if any(ch in url for ch in ("\r", "\n", "\x00")):
        raise ValueError("url contains control characters")

    parsed = urllib.parse.urlsplit(url)
    scheme = parsed.scheme.lower()
    if scheme not in _ALLOWED_SCHEMES:
        raise ValueError(f"disallowed scheme: {scheme}")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("embedded userinfo is not allowed")

    host = parsed.hostname
    if not host:
        raise ValueError("url missing hostname")
    host_lower = host.lower().rstrip(".")

    if allowed_hosts is not None:
        allow_set = {h.lower().rstrip(".") for h in allowed_hosts}
        if host_lower not in allow_set:
            raise ValueError(f"host not in allowlist: {host}")

    # Direct IP literal check before DNS resolution
    ip_list: List[str]
    try:
        ipaddress.ip_address(host_lower.split("%", 1)[0])
        ip_list = [host_lower]
    except ValueError:
        resolve_fn = resolver if resolver is not None else _default_resolver
        try:
            ip_list = list(resolve_fn(host_lower))
        except Exception as exc:
            raise ValueError(f"failed to resolve host: {host}") from exc

    if not ip_list:
        raise ValueError(f"host resolved to no addresses: {host}")
    for ip_str in ip_list:
        if _is_forbidden_ip(ip_str):
            raise ValueError(f"disallowed target ip: {ip_str}")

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
    current_url = validate_webhook_url(url, resolver=resolver, allowed_hosts=allowed_hosts)
    hops = 0

    while True:
        status, headers, body = open_fn(current_url, timeout)
        norm_headers = {k.lower(): v for k, v in headers.items()}
        if status in (301, 302, 303, 307, 308) and "location" in norm_headers:
            if hops >= max_redirects:
                raise ValueError("too many redirects")
            next_url = urllib.parse.urljoin(current_url, norm_headers["location"])
            current_url = validate_webhook_url(
                next_url,
                resolver=resolver,
                allowed_hosts=allowed_hosts,
            )
            hops += 1
            continue
        return {"url": current_url, "status": status, "headers": norm_headers, "body": body}
