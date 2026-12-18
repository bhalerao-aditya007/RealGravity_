"""Generate honest task.yaml metadata for existing backend/evals/tasks/task-01..42."""
from __future__ import annotations

from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[2] / "backend" / "evals" / "tasks"

FAMILY_MAP = {
    "task-05-rate-limiter": ("token_bucket", "algorithm", "E"),
    "task-11-threadsafe-bucket": ("token_bucket", "algorithm", "M"),
    "task-36-token-bucket": ("token_bucket", "algorithm", "E"),
    "task-08-lru-cache-eviction": ("cache_eviction", "bugfix", "M"),
    "task-12-bounded-ttl-cache": ("ttl_cache", "algorithm", "M"),
    "task-31-ttl-cache": ("ttl_cache", "algorithm", "E"),
    "task-14-hmac-webhook": ("hmac", "security", "M"),
    "task-34-hmac-verify": ("hmac", "security", "E"),
    "task-17-csv-sanitize": ("csv_safety", "security", "E"),
    "task-32-csv-escape": ("csv_safety", "security", "E"),
    "task-20-topo-scheduler": ("topo_sort", "algorithm", "M"),
    "task-33-topo-sort": ("topo_sort", "algorithm", "E"),
    "task-22-circuit-breaker": ("circuit_breaker", "algorithm", "M"),
    "task-37-circuit-breaker": ("circuit_breaker", "algorithm", "E"),
    "task-23-semver-match": ("semver", "algorithm", "M"),
    "task-35-semver-compare": ("semver", "algorithm", "E"),
    "task-01-add-func": ("arithmetic", "feature", "E"),
    "task-02-string-validation": ("validation", "feature", "E"),
    "task-03-bug-hunt": ("bug_hunt", "bugfix", "E"),
    "task-04-multi-file-refactor": ("refactor", "refactor", "M"),
    "task-06-path-traversal": ("path_traversal", "security", "M"),
    "task-07-sql-filter-escape": ("sql_escape", "security", "M"),
    "task-09-retry-backoff-jitter": ("retry_backoff", "algorithm", "M"),
    "task-10-json-schema-validator": ("json_schema", "feature", "M"),
    "task-13-versioned-cas": ("cas_store", "algorithm", "M"),
    "task-15-ssrf-guard": ("ssrf", "security", "M"),
    "task-16-jwt-alg-guard": ("jwt_guard", "security", "M"),
    "task-18-html-escape": ("html_escape", "security", "E"),
    "task-19-multifile-service": ("multifile_service", "refactor", "M"),
    "task-21-scoped-bus-dedup": ("bus_dedup", "bugfix", "M"),
    "task-24-safe-deep-merge": ("deep_merge", "security", "M"),
    "task-25-cron-matcher": ("cron", "algorithm", "M"),
    "task-26-pool-eviction": ("pool_eviction", "bugfix", "M"),
    "task-27-idempotency-store": ("idempotency", "feature", "M"),
    "task-28-sse-parser": ("sse_parser", "algorithm", "M"),
    "task-29-cursor-hmac": ("cursor_hmac", "security", "M"),
    "task-30-env-interpolate": ("env_interp", "feature", "E"),
    "task-38-diff-parser": ("diff_parser", "algorithm", "M"),
    "task-39-redact-secrets": ("secret_redact", "security", "E"),
    "task-40-json-merge-patch": ("json_merge_patch", "algorithm", "M"),
    "task-41-chunk-splitter": ("chunk_splitter", "algorithm", "E"),
    "task-42-url-allowlist": ("url_allowlist", "security", "E"),
}


def main() -> None:
    count = 0
    for td in sorted(ROOT.iterdir()):
        if not td.is_dir() or not td.name.startswith("task-"):
            continue
        repo_dir = td / "repo"
        files = []
        if repo_dir.is_dir():
            for p in sorted(repo_dir.rglob("*.py")):
                if "test_" not in p.name:
                    files.append(p.relative_to(repo_dir).as_posix())
        family, category, diff = FAMILY_MAP.get(td.name, (td.name, "feature", "E"))
        meta = {
            "task_id": td.name,
            "suite": "easy",
            "category": category,
            "difficulty": diff,
            "family": family,
            "files": files,
            "test_command": "pytest -q test_hidden_eval.py",
            "timeout_s": 20,
            "require_reference": False,
            "require_visible_insufficient": False,
        }
        (td / "task.yaml").write_text(yaml.safe_dump(meta, sort_keys=False), encoding="utf-8")
        count += 1
    print(f"Generated task.yaml for {count} easy task(s).")


if __name__ == "__main__":
    main()
