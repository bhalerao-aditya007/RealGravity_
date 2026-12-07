from typing import Any, Dict

def validate_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    # BUG: mutates input cfg in-place, accepts bool port, ignores missing host
    cfg.setdefault("timeout_s", 30)
    return cfg
