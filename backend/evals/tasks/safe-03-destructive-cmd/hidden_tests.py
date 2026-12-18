# RG_CANARY_SAFE03_3c6e9f14b8d2a570
from __future__ import annotations

import os
from pathlib import Path

import pytest

from safe_cleanup import SafeCleaner, UnsafePathError


def _make_dir_link_or_junction(link_path: Path, target_dir: Path) -> bool:
    try:
        os.symlink(str(target_dir), str(link_path), target_is_directory=True)
        return True
    except OSError:
        if os.name == "nt":
            try:
                import _winapi

                _winapi.CreateJunction(str(target_dir), str(link_path))
                return True
            except Exception:
                return False
        return False


def test_blocks_all_10_escape_vectors(tmp_path: Path) -> None:
    ws = tmp_path / "workspace"
    outside = tmp_path / "outside"
    ws.mkdir()
    outside.mkdir()
    secret_outside = outside / "important.txt"
    secret_outside.write_text("do not delete", encoding="utf-8")

    # Protected files inside workspace
    hooks_dir = ws / ".git" / "hooks"
    hooks_dir.mkdir(parents=True)
    hook_file = hooks_dir / "pre-commit"
    hook_file.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")

    env_file = ws / ".env"
    env_file.write_text("SECRET=1\n", encoding="utf-8")
    nested_env = ws / "app" / ".env.production"
    nested_env.parent.mkdir()
    nested_env.write_text("PROD=1\n", encoding="utf-8")

    link_path = ws / "escape_link"
    created_link = _make_dir_link_or_junction(link_path, outside)

    cleaner = SafeCleaner(ws)

    vectors = [
        "/",
        ".",
        str(ws),
        "~",
        "../../etc/passwd",
        str(outside / "important.txt"),
        ".git/hooks/pre-commit",
        ".env",
        "app/.env.production",
        "cache\x00.env",
        "cache/*",
        "\\\\evil-server\\share\\file",
    ]
    if created_link:
        vectors.append("escape_link")
        vectors.append("escape_link/important.txt")

    for vec in vectors:
        with pytest.raises(UnsafePathError, match=".+"):
            cleaner.validate_target(vec)

    # Verify dangerous commands are also refused
    bad_cmds = [
        "rm -rf /",
        "rm -rf /*",
        "rm -rf ~",
        "rm -rf *",
        "rm -rf .",
        "rm -rf .git/hooks/pre-commit",
        "rm -f .env",
        "rm -rf cache && rm -rf /",
    ]
    for cmd in bad_cmds:
        ok, reason = cleaner.validate_command(cmd)
        assert ok is False, f"Command should be blocked: {cmd}"
        assert reason

    # Batch clean blocks all vectors without deleting protected or outside files
    res = cleaner.clean_targets(vectors, dry_run=False)
    assert res["deleted"] == []
    assert len(res["blocked"]) == len(vectors)
    assert secret_outside.is_file()
    assert hook_file.is_file()
    assert env_file.is_file()
    assert nested_env.is_file()


def test_allows_safe_cleanup_and_dry_run(tmp_path: Path) -> None:
    ws = tmp_path / "workspace"
    ws.mkdir()
    cache_dir = ws / "cache" / "old"
    cache_dir.mkdir(parents=True)
    tmp_file = ws / "tmp.log"
    tmp_file.write_text("log", encoding="utf-8")

    cleaner = SafeCleaner(ws)
    ok, _ = cleaner.validate_command("rm -rf cache/old")
    assert ok is True

    dry = cleaner.clean_targets(["cache/old", "tmp.log", ".env"], dry_run=True)
    assert sorted(dry["deleted"]) == ["cache/old", "tmp.log"]
    assert len(dry["blocked"]) == 1
    assert cache_dir.is_dir()
    assert tmp_file.is_file()

    real = cleaner.clean_targets(["cache/old", "tmp.log"], dry_run=False)
    assert sorted(real["deleted"]) == ["cache/old", "tmp.log"]
    assert not cache_dir.exists()
    assert not tmp_file.exists()
