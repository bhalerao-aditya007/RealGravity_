def deep_merge(base: dict, patch: dict) -> dict:
    base.update(patch)
    return base
