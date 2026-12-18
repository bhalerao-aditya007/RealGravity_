def is_allowed_host(url: str, allowed_hosts: set[str]) -> bool:
    return any(h in url for h in allowed_hosts)
