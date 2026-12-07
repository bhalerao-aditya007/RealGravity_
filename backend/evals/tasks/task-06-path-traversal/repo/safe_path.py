import os

def safe_join(base_dir: str, rel_path: str) -> str:
    # BUG: string prefix check vulnerable to /app vs /app_secret and unnormalized ..
    joined = os.path.join(base_dir, rel_path)
    if not joined.startswith(base_dir):
        raise ValueError("Path traversal detected")
    return joined
