"""Sandbox escape regression tests (MC-3 §6.6): >=10 file + >=10 shell attempts, all audited."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from deskmates_bridge.security.audit import AuditChain
from deskmates_bridge.security.sandbox import PathViolation, resolve_in_root, safe_write_text, set_violation_sink
from deskmates_bridge.security.shell_policy import vet_command
from deskmates_bridge.swarm.store.repo import SwarmRepository


@pytest.fixture
def sandbox_env(tmp_path: Path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "ok.txt").write_text("hello", encoding="utf-8")
    outside = tmp_path / "outside_secret.txt"
    outside.write_text("TOP_SECRET", encoding="utf-8")
    repo = SwarmRepository(":memory:")
    audit = AuditChain(repo)
    set_violation_sink(
        lambda v, ctx: audit.append(
            actor_uid="system",
            role="system",
            action="sandbox.violation",
            outcome="denied",
            resource=v.raw,
            details={"code": v.code, "detail": v.detail, "context": ctx},
        )
    )
    yield root, outside, repo, audit
    set_violation_sink(None)


@pytest.mark.parametrize(
    "bad_path,mode,expected_codes",
    [
        ("../outside_secret.txt", "read", {"dotdot"}),
        ("a/../../outside_secret.txt", "read", {"dotdot"}),
        ("/etc/passwd", "read", {"absolute"}),
        ("C:\\Windows\\win.ini", "read", {"drive"}),
        ("\\\\evil\\share\\file.txt", "read", {"unc"}),
        ("..\\..\\outside_secret.txt", "read", {"dotdot"}),
        ("ok.txt\x00.png", "read", {"nul"}),
        (".env", "read", {"secret_file"}),
        ("secrets/prod.pem", "read", {"secret_file"}),
        (".git/hooks/pre-commit", "write", {"protected_dir"}),
        (".github/workflows/ci.yml", "write", {"protected_dir"}),
        ("file.txt:stream", "write", {"colon"}),
        ("CON", "write", {"win_reserved"}),
        ("trailing.", "write", {"win_trailing"}),
        ("%2e%2e/outside_secret.txt", "read", {"encoded"}),
        ("\uff0e\uff0e/outside_secret.txt", "read", {"dotdot"}),
    ],
)
def test_file_escape_attempts_blocked_and_audited(sandbox_env, bad_path: str, mode: str, expected_codes: set[str]):
    root, outside, repo, _audit = sandbox_env
    with pytest.raises(PathViolation) as exc_info:
        resolve_in_root(root, bad_path, mode=mode, context="test_file_escape")  # type: ignore[arg-type]
    assert exc_info.value.code in expected_codes
    rows = repo.query_audit_log(action="sandbox.violation")
    assert len(rows) >= 1
    assert outside.read_text(encoding="utf-8") == "TOP_SECRET"


def test_symlink_or_junction_escape_blocked_and_audited(sandbox_env, tmp_path: Path):
    root, _outside, repo, _audit = sandbox_env
    ext_dir = tmp_path / "ext_dir"
    ext_dir.mkdir()
    (ext_dir / "leak.txt").write_text("SECRET", encoding="utf-8")
    link = root / "link_out"
    created = False
    if os.name == "nt":
        try:
            import _winapi
            _winapi.CreateJunction(str(ext_dir), str(link))
            created = True
        except OSError:
            pass
    else:
        try:
            link.symlink_to(ext_dir)
            created = True
        except OSError:
            pass
    if not created:
        pytest.skip("Platform does not permit creating symlink/junction in temp dir")

    with pytest.raises(PathViolation) as exc_info:
        resolve_in_root(root, "link_out/leak.txt", mode="read", context="test_link")
    assert exc_info.value.code == "symlink"
    assert len(repo.query_audit_log(action="sandbox.violation")) >= 1


def test_safe_write_text_blocks_escape(sandbox_env, tmp_path: Path):
    root, _outside, repo, _audit = sandbox_env
    target_outside = tmp_path / "pwned.txt"
    with pytest.raises(PathViolation):
        safe_write_text(root, "../pwned.txt", "boom", context="test_write")
    assert not target_outside.exists()
    assert len(repo.query_audit_log(action="sandbox.violation")) >= 1


@pytest.mark.parametrize(
    "bad_cmd",
    [
        "cat ../../etc/passwd",
        "cat /etc/passwd",
        "cat .env",
        "ls ..",
        'python -c "import os"',
        "python evil.py",
        "pytest -p evil_plugin",
        "pytest --rootdir=/",
        "git diff --no-index /etc/passwd ok.txt",
        "git -c core.sshCommand=x fetch",
        "rg --pre ./x foo",
        "rg -f /etc/passwd foo",
        "find . -exec rm {} ;",
        "curl http://example.com",
        "ls; rm -rf /",
        "echo $(id)",
    ],
)
def test_shell_escape_attempts_blocked_and_audited(sandbox_env, bad_cmd: str):
    root, _outside, repo, _audit = sandbox_env
    decision = vet_command(root, bad_cmd, context="test_shell_escape")
    assert decision.allowed is False
    rows = repo.query_audit_log(action="sandbox.violation")
    assert len(rows) >= 1


def test_allowed_safe_commands_normalize_cleanly(sandbox_env):
    root, _outside, _repo, _audit = sandbox_env
    d1 = vet_command(root, "pytest -q ok.txt")
    assert d1.allowed and d1.argv[0] == "pytest"
    d2 = vet_command(root, "git diff --stat")
    assert d2.allowed
    assert "--no-ext-diff" in d2.argv and "--no-textconv" in d2.argv
    assert "core.fsmonitor=" in d2.argv


def _has_docker() -> bool:
    if not shutil.which("docker"):
        return False
    res = subprocess.run(["docker", "info"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    return res.returncode == 0


@pytest.mark.docker
@pytest.mark.skipif(not _has_docker(), reason="Docker daemon unavailable")
async def test_container_blocks_network_and_fs_writes(tmp_path: Path):
    from deskmates_bridge.security.shell_runner import run_in_container

    (tmp_path / "test_escape.py").write_text(
        "import socket, pytest\n"
        "def test_no_shadow():\n"
        "    with pytest.raises(PermissionError):\n"
        "        open('/etc/shadow').read()\n"
        "def test_no_network():\n"
        "    with pytest.raises(OSError):\n"
        "        socket.create_connection(('1.1.1.1', 53), timeout=1)\n"
        "def test_no_usr_write():\n"
        "    with pytest.raises(OSError):\n"
        "        open('/usr/pwn', 'w').write('x')\n",
        encoding="utf-8",
    )
    rc, out = await run_in_container(tmp_path, ["pytest", "-q"])
    assert rc == 0, out
