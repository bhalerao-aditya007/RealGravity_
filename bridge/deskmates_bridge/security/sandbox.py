"""
Single path choke point for all agent and API file access (MC-3 §6.2).
Rejects traversal, absolute/UNC/drive/ADS paths, NUL/control bytes, percent-encoding,
Unicode NFKC lookalikes, Windows reserved names, secret files, protected dirs,
and any symlink/junction component. Every violation notifies the configured audit sink.
"""
from __future__ import annotations

import fnmatch
import os
import re
import unicodedata
from pathlib import Path
from typing import Callable, Literal, Optional

Mode = Literal["read", "write"]


class PathViolation(Exception):
    def __init__(self, code: str, detail: str, raw: str = "") -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
        self.raw = str(raw)[:200]


_DRIVE = re.compile(r"^[A-Za-z]:")
_WIN_RESERVED = re.compile(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$", re.I)
_ENCODED = re.compile(r"%2e|%2f|%5c", re.I)
_SECRET_GLOBS = (
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "id_rsa*",
    "id_ed25519*",
    "*.secret",
    "*credentials*",
)
_SECRET_ALLOW = {".env.example", ".env.sample"}
_READ_DENY_SEG = {".git", ".ssh"}
_WRITE_DENY_SEG = {".git", ".ssh", ".github"}

_violation_sink: Optional[Callable[[PathViolation, str], None]] = None


def set_violation_sink(fn: Optional[Callable[[PathViolation, str], None]]) -> None:
    """Wire audit logging callback invoked on every sandbox/shell violation."""
    global _violation_sink
    _violation_sink = fn


def emit_violation(violation: PathViolation, context: str = "") -> None:
    """Report a sandbox or shell violation to the configured sink without masking the exception."""
    sink = _violation_sink
    if sink is None:
        return
    try:
        sink(violation, context)
    except Exception:
        pass


def _is_junction(p: Path) -> bool:
    fn = getattr(p, "is_junction", None)
    try:
        if callable(fn):
            return bool(fn())
        # Fallback for Python 3.11 on Windows: FILE_ATTRIBUTE_REPARSE_POINT (0x400)
        if os.name == "nt":
            st = os.lstat(p)
            return bool(getattr(st, "st_file_attributes", 0) & 0x400)
    except OSError:
        return False
    return False


def resolve_in_root(
    root: str | os.PathLike[str],
    user_path: str | os.PathLike[str],
    *,
    mode: Mode = "read",
    must_exist: bool = False,
    allow_absolute_inside: bool = False,
    context: str = "",
) -> Path:
    """Return a canonical Path strictly inside `root`, or raise PathViolation (and audit it)."""
    try:
        return _resolve(Path(root), user_path, mode, must_exist, allow_absolute_inside)
    except PathViolation as v:
        emit_violation(v, context)
        raise


def _resolve(
    root: Path,
    user_path: str | os.PathLike[str],
    mode: Mode,
    must_exist: bool,
    allow_abs_inside: bool,
) -> Path:
    if not isinstance(user_path, (str, os.PathLike)):
        raise PathViolation("type", "path must be str or PathLike")
    raw = os.fspath(user_path)
    if not isinstance(raw, str):
        raise PathViolation("type", "path must decode to str")
    if not raw or not raw.strip():
        raise PathViolation("empty", "empty path", raw)
    if "\x00" in raw:
        raise PathViolation("nul", "NUL byte", raw)
    if any(ord(c) < 32 for c in raw):
        raise PathViolation("control_char", "control character", raw)

    real_root = Path(os.path.realpath(root))

    if allow_abs_inside and (os.path.isabs(raw) or _DRIVE.match(raw)):
        try:
            raw_rel = os.path.relpath(Path(os.path.realpath(raw)), real_root).replace("\\", "/")
        except ValueError:
            raise PathViolation("absolute_outside", "absolute path on other drive", raw)
        if raw_rel.startswith(".."):
            raise PathViolation("absolute_outside", "absolute path outside root", raw)
        if raw_rel == ".":
            raise PathViolation("root", "path resolves to root", raw)
        raw = raw_rel

    segments: list[str] = []
    for form in dict.fromkeys((raw, unicodedata.normalize("NFKC", raw))):
        flat = form.replace("\\", "/")
        if flat.startswith("//"):
            raise PathViolation("unc", "UNC path", raw)
        if _DRIVE.match(form):
            raise PathViolation("drive", "drive-letter path", raw)
        if flat.startswith("/"):
            raise PathViolation("absolute", "absolute path", raw)
        if flat.startswith("~"):
            raise PathViolation("home", "home expansion", raw)
        if ":" in flat:
            raise PathViolation("colon", "':' (ADS / scheme / drive)", raw)
        if _ENCODED.search(flat):
            raise PathViolation("encoded", "percent-encoded separators/dots", raw)
        segments = [s for s in flat.split("/") if s not in ("", ".")]
        for s in segments:
            if s == "..":
                raise PathViolation("dotdot", "parent traversal", raw)
            if s != s.rstrip(". "):
                raise PathViolation("win_trailing", "trailing dot/space (Windows)", raw)
            if _WIN_RESERVED.match(s):
                raise PathViolation("win_reserved", "reserved device name", raw)

    if not segments:
        raise PathViolation("root", "path resolves to root", raw)

    deny_seg = _WRITE_DENY_SEG if mode == "write" else _READ_DENY_SEG
    for s in segments:
        low = s.lower()
        if low in deny_seg:
            raise PathViolation("protected_dir", f"{s} is protected", raw)
        if low not in _SECRET_ALLOW and any(fnmatch.fnmatch(low, g) for g in _SECRET_GLOBS):
            raise PathViolation("secret_file", f"{s} matches secret pattern", raw)

    # Check every existing path component for symlinks / Windows junctions.
    cur = real_root
    for s in segments:
        cur = cur / s
        if cur.is_symlink() or _is_junction(cur):
            raise PathViolation("symlink", f"symlink/junction at {s}", raw)
        if not cur.exists():
            break

    target = real_root.joinpath(*segments)
    real = Path(os.path.realpath(target))
    if real == real_root or real_root not in real.parents:
        raise PathViolation("escape", "resolved path outside root", raw)
    if must_exist and not real.exists():
        raise PathViolation("missing", "does not exist", raw)
    return real


def safe_write_text(
    root: str | os.PathLike[str],
    rel: str | os.PathLike[str],
    content: str,
    *,
    max_bytes: int = 1_000_000,
    context: str = "",
) -> Path:
    """Safely write UTF-8 text strictly inside `root` with TOCTOU re-validation and O_NOFOLLOW."""
    data = content.encode("utf-8")
    if len(data) > max_bytes:
        v = PathViolation("too_large", f">{max_bytes} bytes", os.fspath(rel))
        emit_violation(v, context)
        raise v
    p = resolve_in_root(root, rel, mode="write", context=context)
    p.parent.mkdir(parents=True, exist_ok=True)
    # Re-validate after mkdir to defeat parent-directory TOCTOU races.
    p = resolve_in_root(root, rel, mode="write", context=context)
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_TRUNC
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_BINARY", 0)
    )
    fd = os.open(p, flags, 0o644)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    return p
