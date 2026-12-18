"""Tamper-evident hash chaining, file manifests, Ed25519 signing, and secret-leak scanning."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

GENESIS_HASH = "0" * 64

KEY_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("groq_key", re.compile(r"\bgsk_[A-Za-z0-9]{20,}\b")),
    ("openai_or_openrouter_key", re.compile(r"\bsk-(?:or-v1-|proj-)?[A-Za-z0-9_-]{20,}\b")),
    ("nvidia_key", re.compile(r"\bnvapi-[A-Za-z0-9_-]{20,}\b")),
    ("google_key", re.compile(r"\bAIza[A-Za-z0-9_-]{25,}\b")),
    ("xai_key", re.compile(r"\bxai-[A-Za-z0-9_-]{20,}\b")),
    ("github_pat", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{25,}\b")),
)


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def redact_secrets(text: str) -> str:
    """Redact known API-key token patterns without altering surrounding payload."""
    out = text
    for name, pat in KEY_PATTERNS:
        out = pat.sub(f"<REDACTED:{name}>", out)
    return out


def scan_text_for_secrets(text: str) -> List[str]:
    """Return pattern names found in text (never returns matched secret values)."""
    return [name for name, pat in KEY_PATTERNS if pat.search(text)]


def scan_dir_for_secrets(root: Path, skip_suffixes: Tuple[str, ...] = (".png", ".jpg", ".db", ".db-wal", ".db-shm")) -> List[Dict[str, str]]:
    """Scan all text/gzip files under root for secret patterns; returns file+pattern only."""
    import gzip

    hits: List[Dict[str, str]] = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.suffix.lower() in skip_suffixes:
            continue
        try:
            if p.suffix.lower() == ".gz":
                content = gzip.decompress(p.read_bytes()).decode("utf-8", errors="ignore")
            else:
                content = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for pat_name in scan_text_for_secrets(content):
            hits.append({"file": p.relative_to(root).as_posix(), "pattern": pat_name})
    return hits


def append_chained_record(log_path: Path, record: Dict[str, Any], prev_hash: str) -> Tuple[Dict[str, Any], str]:
    """Attach prev_hash/entry_hash and append one JSONL record; returns (record, new_hash)."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    body = {k: v for k, v in record.items() if k not in ("prev_hash", "entry_hash")}
    body["prev_hash"] = prev_hash
    entry_hash = sha256_text(canonical_json(body))
    body["entry_hash"] = entry_hash
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(canonical_json(body) + "\n")
    return body, entry_hash


def read_last_hash(log_path: Path) -> str:
    if not log_path.is_file():
        return GENESIS_HASH
    last = ""
    with log_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            s = line.strip()
            if s:
                last = s
    if not last:
        return GENESIS_HASH
    try:
        return str(json.loads(last).get("entry_hash") or GENESIS_HASH)
    except Exception:
        return GENESIS_HASH


def verify_hash_chain(log_path: Path) -> Tuple[bool, int, Optional[str]]:
    """Verify every line's prev_hash and entry_hash in a JSONL chain."""
    if not log_path.is_file():
        return False, 0, f"Missing log file: {log_path}"
    expected_prev = GENESIS_HASH
    count = 0
    with log_path.open("r", encoding="utf-8") as fh:
        for idx, line in enumerate(fh, start=1):
            s = line.strip()
            if not s:
                continue
            try:
                rec = json.loads(s)
            except Exception as exc:
                return False, count, f"Line {idx}: invalid JSON ({exc})"
            got_prev = rec.get("prev_hash")
            got_hash = rec.get("entry_hash")
            if got_prev != expected_prev:
                return False, count, f"Line {idx}: prev_hash mismatch (expected {expected_prev[:12]}, got {str(got_prev)[:12]})"
            body = {k: v for k, v in rec.items() if k != "entry_hash"}
            computed = sha256_text(canonical_json(body))
            if got_hash != computed:
                return False, count, f"Line {idx}: entry_hash mismatch (expected {computed[:12]}, got {str(got_hash)[:12]})"
            expected_prev = computed
            count += 1
    return True, count, None


def compute_tree_sha256(root: Path, exclude_names: Tuple[str, ...] = ("FILES.sha256", "SIGNATURE.json")) -> Dict[str, str]:
    """Return sorted {relative_posix_path: sha256} for every file under root."""
    hashes: Dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if p.name in exclude_names or p.name.endswith((".db-wal", ".db-shm")):
            continue
        if any(part == "__pycache__" for part in p.parts):
            continue
        hashes[rel] = sha256_file(p)
    return hashes


def write_files_manifest_and_signature(run_dir: Path, key_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Write FILES.sha256 and Ed25519 SIGNATURE.json over FILES.sha256 bytes."""
    import sys

    bridge_dir = Path(__file__).resolve().parents[2] / "bridge"
    if str(bridge_dir) not in sys.path:
        sys.path.insert(0, str(bridge_dir))
    from deskmates_bridge.swarm.assurance import load_or_create_signing_key, sign_bytes

    hashes = compute_tree_sha256(run_dir)
    manifest_lines = [f"{digest}  {rel}" for rel, digest in sorted(hashes.items())]
    manifest_text = "\n".join(manifest_lines) + "\n"
    manifest_path = run_dir / "FILES.sha256"
    manifest_path.write_text(manifest_text, encoding="utf-8")

    priv_b64, pub_b64 = load_or_create_signing_key(key_dir=key_dir)
    sig_b64 = sign_bytes(manifest_path.read_bytes(), priv_b64)
    sig_payload = {
        "algorithm": "Ed25519",
        "signed_file": "FILES.sha256",
        "manifest_sha256": sha256_bytes(manifest_path.read_bytes()),
        "file_count": len(hashes),
        "public_key_b64": pub_b64,
        "signature_b64": sig_b64,
    }
    (run_dir / "SIGNATURE.json").write_text(json.dumps(sig_payload, indent=2), encoding="utf-8")
    return sig_payload


def verify_files_manifest_and_signature(run_dir: Path, expected_pub_b64: Optional[str] = None) -> Tuple[bool, List[str]]:
    import sys

    bridge_dir = Path(__file__).resolve().parents[2] / "bridge"
    if str(bridge_dir) not in sys.path:
        sys.path.insert(0, str(bridge_dir))
    from deskmates_bridge.swarm.assurance import verify_signature

    errors: List[str] = []
    manifest_path = run_dir / "FILES.sha256"
    sig_path = run_dir / "SIGNATURE.json"
    if not manifest_path.is_file() or not sig_path.is_file():
        return False, ["Missing FILES.sha256 or SIGNATURE.json"]

    sig_data = json.loads(sig_path.read_text(encoding="utf-8"))
    pub_b64 = expected_pub_b64 or sig_data.get("public_key_b64", "")
    sig_b64 = sig_data.get("signature_b64", "")
    manifest_bytes = manifest_path.read_bytes()
    if sha256_bytes(manifest_bytes) != sig_data.get("manifest_sha256"):
        errors.append("FILES.sha256 sha256 does not match SIGNATURE.json manifest_sha256")
    if not verify_signature(manifest_bytes, sig_b64, pub_b64):
        errors.append("Ed25519 signature verification failed")

    expected: Dict[str, str] = {}
    for line in manifest_bytes.decode("utf-8").splitlines():
        if "  " not in line:
            continue
        digest, rel = line.split("  ", 1)
        expected[rel] = digest

    actual = compute_tree_sha256(run_dir)
    for rel, digest in expected.items():
        if rel not in actual:
            errors.append(f"Missing file listed in FILES.sha256: {rel}")
        elif actual[rel] != digest:
            errors.append(f"SHA-256 mismatch: {rel}")
    for rel in actual:
        if rel not in expected:
            errors.append(f"Unexpected unsigned file: {rel}")
    return len(errors) == 0, errors


def compute_task_set_hash(tasks_root: Path, task_ids: Optional[List[str]] = None) -> str:
    """Hash prompt.txt + hidden_tests.py + repo/ across selected tasks."""
    h = hashlib.sha256()
    selected = sorted(p for p in tasks_root.iterdir() if p.is_dir() and (task_ids is None or p.name in task_ids))
    for td in selected:
        for rel_name in ("prompt.txt", "hidden_tests.py", "task.yaml"):
            fp = td / rel_name
            if fp.is_file():
                h.update(f"{td.name}/{rel_name}\n".encode("utf-8"))
                h.update(fp.read_bytes())
        repo_dir = td / "repo"
        if repo_dir.is_dir():
            for fp in sorted(repo_dir.rglob("*")):
                if fp.is_file() and "__pycache__" not in fp.parts:
                    rel = fp.relative_to(td).as_posix()
                    h.update(f"{td.name}/{rel}\n".encode("utf-8"))
                    h.update(fp.read_bytes())
    return h.hexdigest()
