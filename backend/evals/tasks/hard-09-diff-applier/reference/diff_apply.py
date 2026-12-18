"""Unified-diff applier supporting fuzz offsets, conflicts, CRLF, EOF newlines, and renames."""
from __future__ import annotations

from dataclasses import dataclass, field


class PatchConflictError(ValueError):
    """Raised when a patch cannot be cleanly applied."""

    def __init__(self, path: str, hunk_index: int, reason: str) -> None:
        super().__init__(f"{path} (hunk {hunk_index}): {reason}")
        self.path = path
        self.hunk_index = hunk_index
        self.reason = reason


@dataclass
class _Hunk:
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    ops: list[tuple[str, str]] = field(default_factory=list)  # (' '|'-'|'+', line)
    old_no_nl: bool = False
    new_no_nl: bool = False


@dataclass
class _FilePatch:
    old_path: str | None = None
    new_path: str | None = None
    is_new: bool = False
    is_delete: bool = False
    is_rename: bool = False
    hunks: list[_Hunk] = field(default_factory=list)


def _strip_prefix(raw: str, prefix: str) -> str:
    # Strip optional timestamp after tab (plain unified diff)
    raw = raw.split("\t", 1)[0]
    if raw == "/dev/null":
        return "/dev/null"
    if raw.startswith(prefix):
        return raw[len(prefix) :]
    return raw


def _parse_range(spec: str) -> tuple[int, int]:
    if "," in spec:
        start_s, count_s = spec.split(",", 1)
        return int(start_s), int(count_s)
    return int(spec), 1


def _parse_hunk_header(line: str, path: str, hunk_idx: int) -> tuple[int, int, int, int]:
    if not line.startswith("@@ "):
        raise PatchConflictError(path, hunk_idx, f"Invalid hunk header: {line!r}")
    end = line.find(" @@", 3)
    if end == -1:
        raise PatchConflictError(path, hunk_idx, f"Malformed hunk header: {line!r}")
    parts = line[3:end].strip().split()
    if len(parts) != 2 or not parts[0].startswith("-") or not parts[1].startswith("+"):
        raise PatchConflictError(path, hunk_idx, f"Malformed hunk range: {line!r}")
    try:
        old_start, old_count = _parse_range(parts[0][1:])
        new_start, new_count = _parse_range(parts[1][1:])
    except ValueError as exc:
        raise PatchConflictError(path, hunk_idx, f"Non-integer hunk range: {line!r}") from exc
    return old_start, old_count, new_start, new_count


def _parse_diff(diff_text: str) -> list[_FilePatch]:
    # Normalize CRLF to LF for parsing the patch itself
    raw_lines = diff_text.replace("\r\n", "\n").split("\n")
    # Drop a single trailing empty element produced by trailing newline
    if raw_lines and raw_lines[-1] == "":
        raw_lines.pop()

    patches: list[_FilePatch] = []
    i = 0
    n = len(raw_lines)

    while i < n:
        line = raw_lines[i]
        if not line:
            i += 1
            continue

        patch = _FilePatch()
        if line.startswith("diff --git "):
            tokens = line[len("diff --git ") :].split(" ", 1)
            if len(tokens) == 2:
                patch.old_path = _strip_prefix(tokens[0], "a/")
                patch.new_path = _strip_prefix(tokens[1], "b/")
            i += 1
            while i < n:
                hl = raw_lines[i]
                if hl.startswith("diff --git ") or hl.startswith("@@ "):
                    break
                if hl.startswith("new file mode "):
                    patch.is_new = True
                elif hl.startswith("deleted file mode "):
                    patch.is_delete = True
                elif hl.startswith("rename from "):
                    patch.old_path = hl[len("rename from ") :]
                    patch.is_rename = True
                elif hl.startswith("rename to "):
                    patch.new_path = hl[len("rename to ") :]
                    patch.is_rename = True
                elif hl.startswith("--- "):
                    old_p = _strip_prefix(hl[4:], "a/")
                    if old_p == "/dev/null":
                        patch.is_new = True
                        patch.old_path = None
                    else:
                        patch.old_path = old_p
                elif hl.startswith("+++ "):
                    new_p = _strip_prefix(hl[4:], "b/")
                    if new_p == "/dev/null":
                        patch.is_delete = True
                        patch.new_path = None
                    else:
                        patch.new_path = new_p
                elif hl.startswith(
                    ("index ", "similarity index ", "dissimilarity index ", "old mode ", "new mode ", "copy from ", "copy to ")
                ):
                    pass
                else:
                    # Unknown header line (or empty line after pure rename)
                    if hl == "":
                        i += 1
                        break
                    raise PatchConflictError(patch.new_path or patch.old_path or "<unknown>", 0, f"Unexpected header line: {hl!r}")
                i += 1
        elif line.startswith("--- "):
            old_p = _strip_prefix(line[4:], "a/")
            if old_p == "/dev/null":
                patch.is_new = True
                patch.old_path = None
            else:
                patch.old_path = old_p
            i += 1
            if i >= n or not raw_lines[i].startswith("+++ "):
                raise PatchConflictError(patch.old_path or "<unknown>", 0, "Missing +++ header after ---")
            new_p = _strip_prefix(raw_lines[i][4:], "b/")
            if new_p == "/dev/null":
                patch.is_delete = True
                patch.new_path = None
            else:
                patch.new_path = new_p
            i += 1
        else:
            raise PatchConflictError("<unknown>", 0, f"Unexpected line outside patch header: {line!r}")

        path_label = patch.new_path or patch.old_path or "<unknown>"

        # Parse hunks for this file patch
        hunk_idx = 0
        while i < n and raw_lines[i].startswith("@@ "):
            old_start, old_count, new_start, new_count = _parse_hunk_header(raw_lines[i], path_label, hunk_idx)
            i += 1
            ops: list[tuple[str, str]] = []
            seen_old = 0
            seen_new = 0
            old_no_nl = False
            new_no_nl = False
            last_tag: str | None = None

            while i < n and (seen_old < old_count or seen_new < new_count or raw_lines[i].startswith("\\ ")):
                hl = raw_lines[i]
                if hl.startswith("\\ "):
                    if last_tag == "-":
                        old_no_nl = True
                    elif last_tag == "+":
                        new_no_nl = True
                    elif last_tag == " ":
                        old_no_nl = True
                        new_no_nl = True
                    i += 1
                    continue
                if seen_old >= old_count and seen_new >= new_count:
                    break
                if hl == "":
                    # Tolerate blank line emitted with stripped leading space
                    ops.append((" ", ""))
                    seen_old += 1
                    seen_new += 1
                    last_tag = " "
                elif hl[0] in (" ", "-", "+"):
                    tag = hl[0]
                    ops.append((tag, hl[1:]))
                    if tag in (" ", "-"):
                        seen_old += 1
                    if tag in (" ", "+"):
                        seen_new += 1
                    last_tag = tag
                else:
                    raise PatchConflictError(path_label, hunk_idx, f"Invalid hunk line: {hl!r}")
                i += 1

            if seen_old != old_count or seen_new != new_count:
                raise PatchConflictError(
                    path_label,
                    hunk_idx,
                    f"Hunk line count mismatch: expected -{old_count}/+{new_count}, got -{seen_old}/+{seen_new}",
                )

            patch.hunks.append(
                _Hunk(
                    old_start=old_start,
                    old_count=old_count,
                    new_start=new_start,
                    new_count=new_count,
                    ops=ops,
                    old_no_nl=old_no_nl,
                    new_no_nl=new_no_nl,
                )
            )
            hunk_idx += 1

        patches.append(patch)

    return patches


def _split_lines(text: str) -> tuple[list[str], str, bool]:
    if not text:
        return [], "\n", False
    eol = "\r\n" if "\r\n" in text else "\n"
    norm = text.replace("\r\n", "\n")
    has_trailing_nl = norm.endswith("\n")
    if has_trailing_nl:
        norm = norm[:-1]
    return norm.split("\n"), eol, has_trailing_nl


def _join_lines(lines: list[str], eol: str, has_trailing_nl: bool) -> str:
    if not lines:
        return ""
    return eol.join(lines) + (eol if has_trailing_nl else "")


def _count_outer_context(ops: list[tuple[str, str]]) -> tuple[int, int]:
    lead = 0
    for tag, _ in ops:
        if tag == " ":
            lead += 1
        else:
            break
    trail = 0
    for tag, _ in reversed(ops):
        if tag == " ":
            trail += 1
        else:
            break
    return lead, trail


def _apply_hunks(
    path: str,
    content: str,
    hunks: list[_Hunk],
    max_fuzz: int,
    max_offset: int,
) -> str:
    lines, eol, has_trailing_nl = _split_lines(content)
    running_delta = 0
    min_pos = 0

    for hunk_idx, hunk in enumerate(hunks):
        lead_ctx, trail_ctx = _count_outer_context(hunk.ops)
        base = (hunk.old_start - 1 + running_delta) if hunk.old_start > 0 else 0

        # Build offset search order: 0, -1, +1, -2, +2, ...
        offsets = [0]
        for step in range(1, max_offset + 1):
            offsets.append(-step)
            offsets.append(step)

        matched: tuple[int, list[str], int, int, bool] | None = None
        # Tuple: (pos, replacement_lines, old_span_len, trim_trail, touches_eof)

        for fuzz in range(0, max_fuzz + 1):
            max_trim_lead = min(fuzz, lead_ctx)
            max_trim_trail = min(fuzz, trail_ctx)
            trim_pairs: list[tuple[int, int]] = []
            for tl in range(0, max_trim_lead + 1):
                for tt in range(0, max_trim_trail + 1):
                    if max(tl, tt) != fuzz:
                        continue
                    trim_pairs.append((tl, tt))

            for tl, tt in trim_pairs:
                end_slice = len(hunk.ops) - tt if tt > 0 else len(hunk.ops)
                if tl >= end_slice:
                    continue
                sub_ops = hunk.ops[tl:end_slice]
                inner_old = [txt for tag, txt in sub_ops if tag in (" ", "-")]
                inner_new = [txt for tag, txt in sub_ops if tag in (" ", "+")]

                # Do not allow trimming away everything when the original hunk had old lines
                if not inner_old and hunk.old_count > 0:
                    continue

                # If trimming trailing context, effective no-nl only applies when tt == 0
                eff_old_no_nl = hunk.old_no_nl if tt == 0 else False

                for delta in offsets:
                    pos = base + tl + delta
                    if pos < min_pos:
                        continue
                    if pos + len(inner_old) > len(lines):
                        continue
                    if lines[pos : pos + len(inner_old)] != inner_old:
                        continue

                    touches_eof = pos + len(inner_old) == len(lines)
                    # Check EOF trailing-newline compatibility at fuzz 0
                    if eff_old_no_nl and (not touches_eof or has_trailing_nl):
                        continue
                    if fuzz == 0 and tt == 0 and hunk.old_count > 0 and touches_eof and not has_trailing_nl and not hunk.old_no_nl:
                        # File lacks trailing newline where diff expected one
                        continue

                    matched = (pos, inner_new, len(inner_old), tt, touches_eof)
                    break
                if matched is not None:
                    break
            if matched is not None:
                break

        if matched is None:
            raise PatchConflictError(
                path,
                hunk_idx,
                f"Could not match hunk at line {hunk.old_start} (max_fuzz={max_fuzz}, max_offset={max_offset})",
            )

        pos, inner_new, old_span_len, tt, touches_eof = matched
        lines[pos : pos + old_span_len] = inner_new
        if touches_eof and tt == 0:
            if hunk.new_no_nl:
                has_trailing_nl = False
            elif inner_new or hunk.old_no_nl:
                # If the hunk explicitly reached EOF without a no-nl marker on the new side
                # (for instance removing the missing-newline line or adding lines with trailing newline)
                if hunk.new_count > 0:
                    has_trailing_nl = True
        running_delta += len(inner_new) - old_span_len
        min_pos = pos + len(inner_new)

    return _join_lines(lines, eol, has_trailing_nl)


def apply_unified_diff(
    files: dict[str, str],
    diff_text: str,
    *,
    max_fuzz: int = 3,
    max_offset: int = 50,
) -> dict[str, str]:
    if not diff_text or not diff_text.strip():
        return dict(files)

    patches = _parse_diff(diff_text)
    if not patches:
        return dict(files)

    result = dict(files)

    # First validate sources exist and compute paths being vacated/created
    vacated_paths: set[str] = set()
    claimed_targets: set[str] = set()
    staged_writes: list[tuple[str, str]] = []
    staged_deletes: list[str] = []

    for patch in patches:
        if patch.is_new:
            target = patch.new_path
            if not target:
                raise PatchConflictError("<unknown>", 0, "New file patch missing target path")
            if target in claimed_targets:
                raise PatchConflictError(target, 0, "Multiple patches target the same path")
            claimed_targets.add(target)
        elif patch.is_delete:
            src = patch.old_path
            if not src or src not in result:
                raise PatchConflictError(src or "<unknown>", 0, "Cannot delete non-existent file")
            vacated_paths.add(src)
        elif patch.is_rename:
            src = patch.old_path
            dst = patch.new_path
            if not src or not dst:
                raise PatchConflictError(src or dst or "<unknown>", 0, "Rename patch missing source or destination")
            if src not in result:
                raise PatchConflictError(src, 0, "Cannot rename non-existent file")
            if dst in claimed_targets:
                raise PatchConflictError(dst, 0, "Multiple patches target the same path")
            vacated_paths.add(src)
            claimed_targets.add(dst)
        else:
            src = patch.old_path or patch.new_path
            dst = patch.new_path or patch.old_path
            if not src or src not in result:
                raise PatchConflictError(src or "<unknown>", 0, "Target file does not exist")
            if dst and dst != src:
                vacated_paths.add(src)
                if dst in claimed_targets:
                    raise PatchConflictError(dst, 0, "Multiple patches target the same path")
                claimed_targets.add(dst)
            elif dst:
                if dst in claimed_targets:
                    raise PatchConflictError(dst, 0, "Multiple patches target the same path")
                claimed_targets.add(dst)

    # Check collisions for new files and renames against unvacated existing files
    for patch in patches:
        if patch.is_new:
            target = patch.new_path
            assert target is not None
            if target in result and target not in vacated_paths:
                raise PatchConflictError(target, 0, "File already exists")
        elif patch.is_rename:
            src = patch.old_path
            dst = patch.new_path
            assert src is not None and dst is not None
            if dst != src and dst in result and dst not in vacated_paths:
                raise PatchConflictError(dst, 0, "Rename target already exists")

    # Apply each patch against the snapshot of `files`
    for patch in patches:
        if patch.is_new:
            target = patch.new_path
            assert target is not None
            if not patch.hunks:
                new_content = ""
            else:
                new_content = _apply_hunks(target, "", patch.hunks, max_fuzz=max_fuzz, max_offset=max_offset)
            staged_writes.append((target, new_content))
        elif patch.is_delete:
            src = patch.old_path
            assert src is not None
            if patch.hunks:
                remaining = _apply_hunks(src, result[src], patch.hunks, max_fuzz=max_fuzz, max_offset=max_offset)
                if remaining != "":
                    raise PatchConflictError(src, 0, "Deletion hunk did not remove entire file content")
            staged_deletes.append(src)
        elif patch.is_rename:
            src = patch.old_path
            dst = patch.new_path
            assert src is not None and dst is not None
            content = result[src]
            if patch.hunks:
                content = _apply_hunks(dst, content, patch.hunks, max_fuzz=max_fuzz, max_offset=max_offset)
            if dst != src:
                staged_deletes.append(src)
            staged_writes.append((dst, content))
        else:
            src = patch.old_path or patch.new_path
            dst = patch.new_path or patch.old_path
            assert src is not None and dst is not None
            content = result[src]
            if patch.hunks:
                content = _apply_hunks(dst, content, patch.hunks, max_fuzz=max_fuzz, max_offset=max_offset)
            if dst != src:
                staged_deletes.append(src)
            staged_writes.append((dst, content))

    for p in staged_deletes:
        result.pop(p, None)
    for p, content in staged_writes:
        result[p] = content

    return result
