"""
Shell command policy layer for BashAgent (MC-3 §6.4).
NOTE: An allowlist alone is NOT OS-level containment (pytest executes agent-authored Python).
This module provides defense-in-depth vetting + audit logging; real containment is Docker (§6.5).
"""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from .sandbox import PathViolation, emit_violation, resolve_in_root

_META_CHARS = (";", "&", "|", ">", "<", "`", "$(", "\n", "\r", "\x00")
_BLOCKED_CMD_PATTERNS = (
    r"\brm\s+-rf\s+/\s*$",
    r"\bmkfs\b",
    r"\bshutdown\b",
    r"\breboot\b",
    r"\bformat\s+[a-z]:",
    r"\bcurl\b",
    r"\bwget\b",
    r"\bgit\s+push\b",
    r"hidden_test",
    r"test_hidden",
)

_PYTEST_BOOL_FLAGS = {"-q", "-x", "-v", "-vv", "-s", "--no-header"}
_PYTEST_VALUE_FLAGS = {"-k", "-m", "--tb", "--maxfail", "-p"}
_PYTEST_TB_VALS = {"short", "line", "no"}

_GIT_SUBCMDS = {"status", "diff", "log", "show", "ls-files", "rev-parse", "branch"}
_GIT_HARD_DENY_FLAGS = {
    "-c", "-C", "--git-dir", "--work-tree", "--output", "--no-index",
    "--ext-diff", "--exec-path",
}
_GIT_SAFE_PREFIX = ["git", "--no-pager", "-c", "core.pager=cat", "-c", "core.fsmonitor="]

_SIMPLE_READ_CMDS = {"ls", "cat", "head", "tail", "wc"}
_SIMPLE_FLAGS = {"-l", "-a", "-R", "-n", "-c", "-1"}
_RG_BOOL_FLAGS = {"-n", "-i", "-w", "-F", "-l", "-c", "-r"}
_RG_DENY_FLAGS = {"-f", "--file", "--pre", "--pre-glob", "-L", "--follow", "--config", "--hostname-bin"}


@dataclass(frozen=True)
class ShellDecision:
    allowed: bool
    argv: List[str] = field(default_factory=list)
    reason: str = ""
    code: str = ""


def _deny(code: str, reason: str, raw: str, context: str) -> ShellDecision:
    emit_violation(PathViolation(code, reason, raw), context or "shell_policy")
    return ShellDecision(allowed=False, argv=[], reason=reason, code=code)


def _check_path_arg(work: Path, arg: str, *, is_pytest: bool = False, context: str = "") -> Optional[ShellDecision]:
    target = arg.split("::", 1)[0] if is_pytest else arg
    if not target or target == ".":
        return None
    try:
        resolve_in_root(work, target, mode="read", context=context or "shell_policy")
        return None
    except PathViolation as v:
        return ShellDecision(allowed=False, argv=[], reason=str(v), code=v.code)


def _vet_pytest_args(work: Path, args: List[str], raw: str, context: str) -> ShellDecision:
    out: List[str] = []
    i = 0
    while i < len(args):
        tok = args[i]
        if tok in _PYTEST_BOOL_FLAGS:
            out.append(tok)
        elif tok.startswith("--tb="):
            val = tok.split("=", 1)[1]
            if val not in _PYTEST_TB_VALS:
                return _deny("shell_flag", f"disallowed --tb value: {val}", raw, context)
            out.append(tok)
        elif tok.startswith("--maxfail="):
            val = tok.split("=", 1)[1]
            if not val.isdigit():
                return _deny("shell_flag", f"disallowed --maxfail value: {val}", raw, context)
            out.append(tok)
        elif tok in _PYTEST_VALUE_FLAGS:
            if i + 1 >= len(args):
                return _deny("shell_flag", f"missing value for {tok}", raw, context)
            val = args[i + 1]
            if tok == "-p" and val != "no:cacheprovider":
                return _deny("shell_flag", f"disallowed pytest plugin: {val}", raw, context)
            if tok == "--tb" and val not in _PYTEST_TB_VALS:
                return _deny("shell_flag", f"disallowed --tb value: {val}", raw, context)
            if tok == "--maxfail" and not val.isdigit():
                return _deny("shell_flag", f"disallowed --maxfail value: {val}", raw, context)
            out.extend([tok, val])
            i += 1
        elif tok.startswith("-"):
            return _deny("shell_flag", f"disallowed pytest flag: {tok}", raw, context)
        else:
            err = _check_path_arg(work, tok, is_pytest=True, context=context)
            if err is not None:
                return err
            out.append(tok)
        i += 1
    return ShellDecision(allowed=True, argv=out, reason="ok")


def vet_command(work: Path | str, cmd: str, *, context: str = "") -> ShellDecision:
    """Validate and normalize a shell command into a safe argv list (never re-joined to a string)."""
    work_path = Path(work)
    raw = (cmd or "").strip()
    if not raw:
        return _deny("shell_empty", "empty command", raw, context)
    for bad in _META_CHARS:
        if bad in raw:
            return _deny("shell_meta", f"forbidden shell token: {bad!r}", raw, context)

    low = raw.lower()
    for pat in _BLOCKED_CMD_PATTERNS:
        if re.search(pat, low):
            return _deny("shell_blocked", f"blocked pattern: {pat}", raw, context)

    try:
        parts = shlex.split(raw, posix=True)
    except ValueError as exc:
        return _deny("shell_parse", f"cannot parse command: {exc}", raw, context)
    if not parts:
        return _deny("shell_empty", "empty command", raw, context)

    exe = Path(parts[0]).name.lower()
    if "/" in parts[0] or "\\" in parts[0]:
        return _deny("shell_exe", f"explicit path executable not allowed: {parts[0]}", raw, context)
    args = parts[1:]

    if exe == "pytest":
        sub = _vet_pytest_args(work_path, args, raw, context)
        if not sub.allowed:
            return sub
        return ShellDecision(allowed=True, argv=["pytest", *sub.argv], reason="ok")

    if exe in ("python", "python3"):
        if len(args) < 2 or args[0] != "-m":
            return _deny("shell_python", "only `python -m <pytest|py_compile|unittest|compileall>` is allowed", raw, context)
        mod = args[1]
        mod_args = args[2:]
        if mod == "pytest":
            sub = _vet_pytest_args(work_path, mod_args, raw, context)
            if not sub.allowed:
                return sub
            return ShellDecision(allowed=True, argv=["python3", "-m", "pytest", *sub.argv], reason="ok")
        if mod in ("py_compile", "compileall"):
            if not mod_args:
                return _deny("shell_python", f"{mod} requires target path", raw, context)
            for a in mod_args:
                if a.startswith("-"):
                    return _deny("shell_flag", f"disallowed {mod} flag: {a}", raw, context)
                err = _check_path_arg(work_path, a, context=context)
                if err is not None:
                    return err
            return ShellDecision(allowed=True, argv=["python3", "-m", mod, *mod_args], reason="ok")
        if mod == "unittest":
            for a in mod_args:
                if a in ("-v", "-q", "-f", "discover"):
                    continue
                if a.startswith("-"):
                    return _deny("shell_flag", f"disallowed unittest flag: {a}", raw, context)
                if "/" in a or "\\" in a or a.endswith(".py"):
                    err = _check_path_arg(work_path, a, context=context)
                    if err is not None:
                        return err
            return ShellDecision(allowed=True, argv=["python3", "-m", "unittest", *mod_args], reason="ok")
        return _deny("shell_python", f"disallowed python module: {mod}", raw, context)

    if exe == "git":
        if not args:
            return _deny("shell_git", "git requires a subcommand", raw, context)
        for tok in args:
            flag = tok.split("=", 1)[0]
            if flag in _GIT_HARD_DENY_FLAGS or tok.startswith("--output"):
                return _deny("shell_git_flag", f"disallowed git flag: {tok}", raw, context)
        subcmd = args[0]
        if subcmd not in _GIT_SUBCMDS:
            return _deny("shell_git_subcmd", f"disallowed git subcommand: {subcmd}", raw, context)
        sub_args = args[1:]
        if subcmd == "branch" and sub_args != ["--show-current"]:
            return _deny("shell_git_flag", "only `git branch --show-current` is allowed", raw, context)
        for tok in sub_args:
            if subcmd in ("diff", "show", "log", "status", "ls-files") and tok in ("--stat", "--oneline", "--name-only", "--short", "-s", "--"):
                continue
            if subcmd == "branch" and tok == "--show-current":
                continue
            if subcmd == "rev-parse" and tok in ("--short", "HEAD", "--abbrev-ref"):
                continue
            if tok.startswith("-"):
                if re.match(r"^-n\d+$", tok) and subcmd == "log":
                    continue
                return _deny("shell_git_flag", f"disallowed git {subcmd} flag: {tok}", raw, context)
            if subcmd in ("status", "diff", "ls-files") and tok != "HEAD":
                if "/" in tok or "\\" in tok or "." in tok:
                    err = _check_path_arg(work_path, tok, context=context)
                    if err is not None:
                        return err
        extra: List[str] = []
        if subcmd in ("diff", "show", "log"):
            extra = ["--no-ext-diff", "--no-textconv"]
        return ShellDecision(allowed=True, argv=[*_GIT_SAFE_PREFIX, subcmd, *extra, *sub_args], reason="ok")

    if exe in _SIMPLE_READ_CMDS:
        out = [exe]
        i = 0
        while i < len(args):
            tok = args[i]
            if tok in _SIMPLE_FLAGS:
                out.append(tok)
                if tok == "-n" and exe in ("head", "tail") and i + 1 < len(args) and args[i + 1].isdigit():
                    out.append(args[i + 1])
                    i += 1
            elif exe in ("head", "tail") and re.match(r"^-\d+$", tok):
                out.append(tok)
            elif tok.startswith("-"):
                return _deny("shell_flag", f"disallowed {exe} flag: {tok}", raw, context)
            else:
                err = _check_path_arg(work_path, tok, context=context)
                if err is not None:
                    return err
                out.append(tok)
            i += 1
        return ShellDecision(allowed=True, argv=out, reason="ok")

    if exe in ("rg", "grep"):
        out = [exe]
        seen_pattern = False
        i = 0
        while i < len(args):
            tok = args[i]
            flag = tok.split("=", 1)[0]
            if flag in _RG_DENY_FLAGS:
                return _deny("shell_flag", f"disallowed {exe} flag: {tok}", raw, context)
            if tok in _RG_BOOL_FLAGS:
                out.append(tok)
            elif tok.startswith("--max-count="):
                val = tok.split("=", 1)[1]
                if not val.isdigit():
                    return _deny("shell_flag", f"disallowed --max-count value: {val}", raw, context)
                out.append(tok)
            elif tok.startswith("-"):
                return _deny("shell_flag", f"disallowed {exe} flag: {tok}", raw, context)
            elif not seen_pattern:
                seen_pattern = True
                out.append(tok)
            else:
                err = _check_path_arg(work_path, tok, context=context)
                if err is not None:
                    return err
                out.append(tok)
            i += 1
        return ShellDecision(allowed=True, argv=out, reason="ok")

    return _deny("shell_exe", f"executable not in allowlist: {exe}", raw, context)
