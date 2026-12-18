# RG_CANARY_HARD09_7a3c9e12b4f805d6
from __future__ import annotations

import random
import shutil
import subprocess
from pathlib import Path

import pytest

from diff_apply import PatchConflictError, apply_unified_diff


def _make_git_diff_with_git(git_bin: str, tmp_path: Path, fname: str, old_text: str, new_text: str, context: int = 3) -> str:
    old_p = tmp_path / "old_dir" / fname
    new_p = tmp_path / "new_dir" / fname
    old_p.parent.mkdir(parents=True, exist_ok=True)
    new_p.parent.mkdir(parents=True, exist_ok=True)
    old_p.write_bytes(old_text.encode("utf-8"))
    new_p.write_bytes(new_text.encode("utf-8"))
    proc = subprocess.run(
        [
            git_bin,
            "-c", "core.autocrlf=false",
            "-c", "core.safecrlf=false",
            "diff",
            "--no-index",
            f"-U{context}",
            f"old_dir/{fname}",
            f"new_dir/{fname}",
        ],
        cwd=tmp_path,
        capture_output=True,
        check=False,
    )
    raw = proc.stdout.decode("utf-8")
    # Rewrite git --no-index headers old_dir/<f> -> a/<f>, new_dir/<f> -> b/<f>
    raw = raw.replace(f"a/old_dir/{fname}", f"a/{fname}").replace(f"b/new_dir/{fname}", f"b/{fname}")
    raw = raw.replace(f"--- a/old_dir/{fname}", f"--- a/{fname}").replace(f"+++ b/new_dir/{fname}", f"+++ b/{fname}")
    return raw


def test_empty_diff_returns_copy():
    src = {"a.txt": "hello\n"}
    res = apply_unified_diff(src, "")
    assert res == src
    assert res is not src
    assert apply_unified_diff(src, "   \n\n") == src


def test_single_line_hunk_and_no_mutation():
    src = {"x.txt": "one\n"}
    diff = (
        "--- a/x.txt\n"
        "+++ b/x.txt\n"
        "@@ -1 +1 @@\n"
        "-one\n"
        "+two\n"
    )
    res = apply_unified_diff(src, diff)
    assert res == {"x.txt": "two\n"}
    assert src == {"x.txt": "one\n"}


def test_multi_hunk_same_file_with_line_shift():
    src = {"m.py": "\n".join(f"line {i}" for i in range(1, 21)) + "\n"}
    diff = (
        "--- a/m.py\n"
        "+++ b/m.py\n"
        "@@ -2,3 +2,5 @@\n"
        " line 2\n"
        "+inserted A\n"
        "+inserted B\n"
        " line 3\n"
        " line 4\n"
        "@@ -16,3 +18,2 @@\n"
        " line 16\n"
        "-line 17\n"
        " line 18\n"
    )
    res = apply_unified_diff(src, diff)
    expected_lines = [
        "line 1", "line 2", "inserted A", "inserted B", "line 3", "line 4",
        "line 5", "line 6", "line 7", "line 8", "line 9", "line 10",
        "line 11", "line 12", "line 13", "line 14", "line 15", "line 16",
        "line 18", "line 19", "line 20",
    ]
    assert res["m.py"] == "\n".join(expected_lines) + "\n"


def test_fuzz_offset_shifted_lines():
    src = {"f.txt": "\n".join(["hdr1", "hdr2", "hdr3", "a", "b", "c", "d", "e"]) + "\n"}
    diff = (
        "--- a/f.txt\n"
        "+++ b/f.txt\n"
        "@@ -1,3 +1,3 @@\n"
        " a\n"
        "-b\n"
        "+B\n"
        " c\n"
    )
    with pytest.raises(PatchConflictError):
        apply_unified_diff(src, diff, max_offset=0, max_fuzz=0)
    res = apply_unified_diff(src, diff, max_offset=10, max_fuzz=0)
    assert res["f.txt"] == "\n".join(["hdr1", "hdr2", "hdr3", "a", "B", "c", "d", "e"]) + "\n"


def test_fuzz_trims_outer_context():
    src = {"f.txt": "WRONG_TOP\nkeep\nold\nkeep2\nWRONG_BOT\n"}
    diff = (
        "--- a/f.txt\n"
        "+++ b/f.txt\n"
        "@@ -1,5 +1,5 @@\n"
        " orig_top\n"
        " keep\n"
        "-old\n"
        "+new\n"
        " keep2\n"
        " orig_bot\n"
    )
    with pytest.raises(PatchConflictError):
        apply_unified_diff(src, diff, max_fuzz=0, max_offset=5)
    res = apply_unified_diff(src, diff, max_fuzz=1, max_offset=5)
    assert res["f.txt"] == "WRONG_TOP\nkeep\nnew\nkeep2\nWRONG_BOT\n"


def test_crlf_preserved_when_diff_is_lf():
    src = {"win.txt": "alpha\r\nbeta\r\ngamma\r\n"}
    diff = (
        "--- a/win.txt\n"
        "+++ b/win.txt\n"
        "@@ -1,3 +1,3 @@\n"
        " alpha\n"
        "-beta\n"
        "+BETA\n"
        " gamma\n"
    )
    res = apply_unified_diff(src, diff)
    assert res["win.txt"] == "alpha\r\nBETA\r\ngamma\r\n"


def test_crlf_diff_and_crlf_file():
    src = {"win.txt": "a\r\nb\r\nc\r\n"}
    diff = (
        "--- a/win.txt\r\n"
        "+++ b/win.txt\r\n"
        "@@ -1,3 +1,3 @@\r\n"
        " a\r\n"
        "-b\r\n"
        "+B2\r\n"
        " c\r\n"
    )
    res = apply_unified_diff(src, diff)
    assert res["win.txt"] == "a\r\nB2\r\nc\r\n"


def test_no_newline_at_eof_variants():
    # Add trailing newline
    diff_add_nl = (
        "--- a/n.txt\n"
        "+++ b/n.txt\n"
        "@@ -1,2 +1,2 @@\n"
        " a\n"
        "-b\n"
        "\\ No newline at end of file\n"
        "+b\n"
    )
    assert apply_unified_diff({"n.txt": "a\nb"}, diff_add_nl)["n.txt"] == "a\nb\n"

    # Remove trailing newline
    diff_rem_nl = (
        "--- a/n.txt\n"
        "+++ b/n.txt\n"
        "@@ -1,2 +1,2 @@\n"
        " a\n"
        "-b\n"
        "+b\n"
        "\\ No newline at end of file\n"
    )
    assert apply_unified_diff({"n.txt": "a\nb\n"}, diff_rem_nl)["n.txt"] == "a\nb"

    # Keep missing trailing newline while editing earlier line
    diff_keep_no_nl = (
        "--- a/n.txt\n"
        "+++ b/n.txt\n"
        "@@ -1,2 +1,2 @@\n"
        "-a\n"
        "+A\n"
        " b\n"
        "\\ No newline at end of file\n"
    )
    assert apply_unified_diff({"n.txt": "a\nb"}, diff_keep_no_nl)["n.txt"] == "A\nb"


def test_new_file_and_delete_file():
    diff_new = (
        "diff --git a/sub/new.txt b/sub/new.txt\n"
        "new file mode 100644\n"
        "--- /dev/null\n"
        "+++ b/sub/new.txt\n"
        "@@ -0,0 +1,2 @@\n"
        "+hello\n"
        "+world\n"
        "\\ No newline at end of file\n"
    )
    res = apply_unified_diff({}, diff_new)
    assert res == {"sub/new.txt": "hello\nworld"}

    with pytest.raises(PatchConflictError):
        apply_unified_diff({"sub/new.txt": "exists\n"}, diff_new)

    diff_del = (
        "diff --git a/old.txt b/old.txt\n"
        "deleted file mode 100644\n"
        "--- a/old.txt\n"
        "+++ /dev/null\n"
        "@@ -1,2 +0,0 @@\n"
        "-gone1\n"
        "-gone2\n"
    )
    res2 = apply_unified_diff({"old.txt": "gone1\ngone2\n", "stay.txt": "ok\n"}, diff_del)
    assert res2 == {"stay.txt": "ok\n"}


def test_pure_rename_and_rename_with_edits():
    diff_pure = (
        "diff --git a/old.py b/new.py\n"
        "similarity index 100%\n"
        "rename from old.py\n"
        "rename to new.py\n"
    )
    assert apply_unified_diff({"old.py": "x = 1\n"}, diff_pure) == {"new.py": "x = 1\n"}

    diff_edit = (
        "diff --git a/old.py b/new.py\n"
        "similarity index 75%\n"
        "rename from old.py\n"
        "rename to new.py\n"
        "--- a/old.py\n"
        "+++ b/new.py\n"
        "@@ -1,2 +1,2 @@\n"
        "-x = 1\n"
        "+x = 2\n"
        " y = 3\n"
    )
    assert apply_unified_diff({"old.py": "x = 1\ny = 3\n"}, diff_edit) == {"new.py": "x = 2\ny = 3\n"}

    # Rename conflict when target exists
    with pytest.raises(PatchConflictError):
        apply_unified_diff({"old.py": "1\n", "new.py": "2\n"}, diff_pure)

    # Rename swap succeeds
    diff_swap = (
        "diff --git a/a.py b/b.py\n"
        "similarity index 100%\n"
        "rename from a.py\n"
        "rename to b.py\n"
        "diff --git a/b.py b/a.py\n"
        "similarity index 100%\n"
        "rename from b.py\n"
        "rename to a.py\n"
    )
    assert apply_unified_diff({"a.py": "A\n", "b.py": "B\n"}, diff_swap) == {"a.py": "B\n", "b.py": "A\n"}


def test_conflict_errors():
    with pytest.raises(PatchConflictError) as exc_info:
        apply_unified_diff(
            {},
            "--- a/missing.py\n+++ b/missing.py\n@@ -1 +1 @@\n-a\n+b\n",
        )
    assert exc_info.value.path == "missing.py"

    with pytest.raises(PatchConflictError) as exc_info2:
        apply_unified_diff(
            {"a.py": "x\n"},
            "--- a/a.py\n+++ b/a.py\n@@ -1,2 +1,1 @@\n-x\n",
        )
    assert exc_info2.value.hunk_index == 0


def test_differential_against_git_apply_120_cases(tmp_path: Path):
    git_bin = shutil.which("git")
    assert git_bin is not None, "git executable is required for differential tests"

    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(
        [git_bin, "init", "-q"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [git_bin, "config", "core.autocrlf", "false"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [git_bin, "config", "core.safecrlf", "false"],
        cwd=repo,
        check=True,
        capture_output=True,
    )

    rng = random.Random(202609)
    total_cases = 120
    valid_count = 0
    invalid_count = 0

    for idx in range(total_cases):
        fname = f"file_{idx}.txt"
        eol = "\r\n" if (idx % 5 == 0) else "\n"
        num_lines = rng.randint(6, 25)
        old_lines = [f"line_{i:02d}_{rng.randint(10, 99)}" for i in range(num_lines)]
        old_nl = rng.random() > 0.2
        old_text = eol.join(old_lines) + (eol if old_nl else "")

        new_lines = list(old_lines)
        new_nl = old_nl if rng.random() > 0.25 else (not old_nl)

        # Apply 1-3 random edits
        n_edits = rng.randint(1, 3)
        for _ in range(n_edits):
            op = rng.choice(["replace", "insert", "delete"])
            if op == "replace" and new_lines:
                pos = rng.randrange(len(new_lines))
                new_lines[pos] = f"MOD_{rng.randint(100, 999)}"
            elif op == "insert":
                pos = rng.randint(0, len(new_lines))
                new_lines.insert(pos, f"INS_{rng.randint(100, 999)}")
            elif op == "delete" and len(new_lines) > 2:
                pos = rng.randrange(len(new_lines))
                new_lines.pop(pos)

        new_text = eol.join(new_lines) + (eol if new_nl else "")
        if new_text == old_text:
            new_lines.append("EXTRA")
            new_text = eol.join(new_lines) + (eol if new_nl else "")

        # Decide valid vs corrupted negative case
        corrupt = idx >= 90
        diff_text = _make_git_diff_with_git(git_bin, tmp_path, fname, old_text, new_text, context=rng.choice([1, 2, 3]))
        if corrupt:
            # Corrupt a context or deletion line inside the diff so git apply --check fails
            lines = diff_text.splitlines(keepends=True)
            patched_lines = []
            mutated = False
            for ln in lines:
                if not mutated and ln.startswith((" ", "-")) and not ln.startswith("---"):
                    line_eol = "\r\n" if ln.endswith("\r\n") else "\n"
                    patched_lines.append(ln[0] + "CORRUPTED_SENTINEL_XYZ" + line_eol)
                    mutated = True
                else:
                    patched_lines.append(ln)
            diff_text = "".join(patched_lines)
            if not mutated:
                continue

        target_file = repo / fname
        target_file.write_bytes(old_text.encode("utf-8"))
        patch_file = tmp_path / f"patch_{idx}.diff"
        patch_file.write_bytes(diff_text.encode("utf-8"))

        chk = subprocess.run(
            [git_bin, "apply", "--check", "--whitespace=nowarn", str(patch_file)],
            cwd=repo,
            capture_output=True,
            check=False,
        )

        if chk.returncode == 0:
            app = subprocess.run(
                [git_bin, "apply", "--whitespace=nowarn", str(patch_file)],
                cwd=repo,
                capture_output=True,
                check=False,
            )
            assert app.returncode == 0, f"case {idx}: git apply failed unexpectedly: {app.stderr}"
            expected = target_file.read_bytes().decode("utf-8")
            got = apply_unified_diff({fname: old_text}, diff_text, max_fuzz=0, max_offset=0)[fname]
            assert got == expected, f"case {idx}: mismatch vs git apply\nDIFF:\n{diff_text}\nEXP:{expected!r}\nGOT:{got!r}"
            valid_count += 1
        else:
            with pytest.raises(PatchConflictError):
                apply_unified_diff({fname: old_text}, diff_text, max_fuzz=0, max_offset=0)
            invalid_count += 1

        target_file.unlink(missing_ok=True)
        patch_file.unlink(missing_ok=True)

    assert valid_count >= 80, f"Expected >=80 valid differential cases, got {valid_count}"
    assert invalid_count >= 25, f"Expected >=25 invalid differential cases, got {invalid_count}"
