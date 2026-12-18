"""Backtracking SemVer 2.0.0 dependency resolver."""
from __future__ import annotations

import functools
import re
from typing import Callable

_SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-((?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)"
    r"(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?"
    r"(?:\+([0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?$"
)

_TOKEN_RE = re.compile(r"(?:(==|!=|>=|<=|>|<|=|\^|~)\s*)?([^\s,]+)")

ParsedVersion = tuple[int, int, int, tuple[str | int, ...], str]


class ResolutionError(ValueError):
    """Raised when dependencies cannot be satisfied."""

    def __init__(
        self,
        package: str,
        conflicting_constraints: tuple[tuple[str, str], ...],
        message: str | None = None,
    ) -> None:
        self.package = package
        self.conflicting_constraints = conflicting_constraints
        if message is None:
            parts = ", ".join(f"{req} requires {spec!r}" for req, spec in conflicting_constraints)
            message = f"Cannot resolve {package}: {parts}"
        super().__init__(message)


def parse_version(version: str) -> ParsedVersion:
    if not isinstance(version, str):
        raise ValueError(f"Version must be a string, got {type(version).__name__}")
    m = _SEMVER_RE.match(version)
    if not m:
        raise ValueError(f"Invalid SemVer 2.0.0 version: {version!r}")
    major, minor, patch = int(m.group(1)), int(m.group(2)), int(m.group(3))
    pre_raw = m.group(4)
    build = m.group(5) or ""
    if pre_raw is None:
        pre: tuple[str | int, ...] = ()
    else:
        parts: list[str | int] = []
        for ident in pre_raw.split("."):
            if ident.isdigit():
                parts.append(int(ident))
            else:
                parts.append(ident)
        pre = tuple(parts)
    return (major, minor, patch, pre, build)


def _cmp_parsed(a: ParsedVersion, b: ParsedVersion) -> int:
    core_a = a[:3]
    core_b = b[:3]
    if core_a != core_b:
        return -1 if core_a < core_b else 1

    pre_a, pre_b = a[3], b[3]
    if pre_a == pre_b:
        return 0
    if not pre_a:
        return 1  # release > prerelease
    if not pre_b:
        return -1  # prerelease < release

    for ia, ib in zip(pre_a, pre_b):
        if ia == ib:
            continue
        a_num = isinstance(ia, int)
        b_num = isinstance(ib, int)
        if a_num and b_num:
            return -1 if ia < ib else 1  # type: ignore[operator]
        if a_num:
            return -1  # numeric < non-numeric
        if b_num:
            return 1
        return -1 if str(ia) < str(ib) else 1

    if len(pre_a) != len(pre_b):
        return -1 if len(pre_a) < len(pre_b) else 1
    return 0


def compare_versions(a: str, b: str) -> int:
    return _cmp_parsed(parse_version(a), parse_version(b))


def _compile_spec(spec: str) -> tuple[list[Callable[[ParsedVersion], bool]], set[tuple[int, int, int]]]:
    s = spec.strip()
    if not s or s == "*":
        return [], set()

    # Split on commas or whitespace, while keeping operator attached to version token
    normalized = s.replace(",", " ")
    # Normalize spaces between operator and version, e.g. ">= 1.0.0" -> ">=1.0.0"
    tokens = list(_TOKEN_RE.finditer(normalized))
    if not tokens:
        raise ValueError(f"Invalid constraint spec: {spec!r}")

    checks: list[Callable[[ParsedVersion], bool]] = []
    pre_tuples: set[tuple[int, int, int]] = set()

    for m in tokens:
        op = m.group(1) or "=="
        ver_str = m.group(2)
        if ver_str == "*" and op in ("==", "="):
            continue
        target = parse_version(ver_str)
        if target[3] and op != "!=":
            pre_tuples.add(target[:3])

        if op in ("==", "="):
            checks.append(lambda v, t=target: _cmp_parsed(v, t) == 0)
        elif op == "!=":
            checks.append(lambda v, t=target: _cmp_parsed(v, t) != 0)
        elif op == ">=":
            checks.append(lambda v, t=target: _cmp_parsed(v, t) >= 0)
        elif op == ">":
            checks.append(lambda v, t=target: _cmp_parsed(v, t) > 0)
        elif op == "<=":
            checks.append(lambda v, t=target: _cmp_parsed(v, t) <= 0)
        elif op == "<":
            checks.append(lambda v, t=target: _cmp_parsed(v, t) < 0)
        elif op == "^":
            maj, min_, pat = target[:3]
            if maj > 0:
                upper: ParsedVersion = (maj + 1, 0, 0, (), "")
            elif min_ > 0:
                upper = (0, min_ + 1, 0, (), "")
            else:
                upper = (0, 0, pat + 1, (), "")
            checks.append(lambda v, t=target, u=upper: _cmp_parsed(v, t) >= 0 and _cmp_parsed(v, u) < 0)
        elif op == "~":
            maj, min_, _ = target[:3]
            upper = (maj, min_ + 1, 0, (), "")
            checks.append(lambda v, t=target, u=upper: _cmp_parsed(v, t) >= 0 and _cmp_parsed(v, u) < 0)
        else:
            raise ValueError(f"Unsupported operator {op!r} in spec {spec!r}")

    return checks, pre_tuples


def matches_constraint(version: str, spec: str) -> bool:
    pv = parse_version(version)
    checks, pre_tuples = _compile_spec(spec)
    if pv[3] and pv[:3] not in pre_tuples:
        return False
    return all(chk(pv) for chk in checks)


def _explain_conflict(
    package: str,
    versions: list[str],
    pkg_constraints: list[tuple[str, str]],
) -> tuple[tuple[str, str], ...]:
    if not versions:
        return (pkg_constraints[0],)

    # Cache individual matching version sets
    sets = [frozenset(v for v in versions if matches_constraint(v, spec)) for _, spec in pkg_constraints]

    # Single unsatisfiable constraint
    for (req, spec), s in zip(pkg_constraints, sets):
        if not s:
            return ((req, spec),)

    # Minimal conflicting pair
    for i in range(len(pkg_constraints)):
        for j in range(i + 1, len(pkg_constraints)):
            if not (sets[i] & sets[j]):
                return (pkg_constraints[i], pkg_constraints[j])

    # Fallback: minimal unsatisfiable subset
    return tuple(pkg_constraints)


def _sort_versions_desc(versions: list[str]) -> list[str]:
    return sorted(
        versions,
        key=functools.cmp_to_key(lambda a, b: -compare_versions(a, b)),
    )


def resolve(
    registry: dict[str, dict[str, dict[str, str]]],
    requirements: dict[str, str],
) -> dict[str, str]:
    if not requirements:
        return {}

    sorted_reg: dict[str, list[str]] = {
        pkg: _sort_versions_desc(list(ver_map.keys())) for pkg, ver_map in registry.items()
    }

    init_constraints: dict[str, list[tuple[str, str]]] = {
        pkg: [("<root>", spec)] for pkg, spec in requirements.items()
    }

    # Check root packages exist and have at least one valid candidate immediately
    for pkg, clist in init_constraints.items():
        if pkg not in sorted_reg:
            raise ResolutionError(pkg, tuple(clist), f"Package {pkg!r} not found in registry")
        if not any(matches_constraint(v, clist[0][1]) for v in sorted_reg[pkg]):
            raise ResolutionError(pkg, tuple(clist))

    best_conflict: list[tuple[int, str, tuple[tuple[str, str], ...]]] = []

    def _record_conflict(pkg: str, conflict: tuple[tuple[str, str], ...], depth: int) -> None:
        # Prefer pair conflicts (len == 2), then single (len == 1), breaking ties by depth
        priority = 2 if len(conflict) == 2 else (1 if len(conflict) == 1 else 0)
        best_conflict.append((priority * 1000 + depth, pkg, conflict))

    def _backtrack(
        chosen: dict[str, str],
        constraints: dict[str, list[tuple[str, str]]],
        depth: int,
    ) -> dict[str, str] | None:
        unresolved = [pkg for pkg in constraints if pkg not in chosen]
        if not unresolved:
            return dict(chosen)

        # Pick unresolved package with fewest matching versions (MRV)
        best_pkg = None
        best_cands: list[str] | None = None
        for pkg in unresolved:
            if pkg not in sorted_reg:
                _record_conflict(pkg, (constraints[pkg][0],), depth)
                return None
            clist = constraints[pkg]
            cands = [v for v in sorted_reg[pkg] if all(matches_constraint(v, spec) for _, spec in clist)]
            if not cands:
                _record_conflict(pkg, _explain_conflict(pkg, sorted_reg[pkg], clist), depth)
                return None
            if best_cands is None or len(cands) < len(best_cands):
                best_pkg = pkg
                best_cands = cands

        assert best_pkg is not None and best_cands is not None

        for ver in best_cands:
            deps = registry[best_pkg][ver]
            next_chosen = dict(chosen)
            next_chosen[best_pkg] = ver
            next_constraints = {p: list(cs) for p, cs in constraints.items()}
            requester = f"{best_pkg}@{ver}"

            ok = True
            for dep_pkg, dep_spec in deps.items():
                next_constraints.setdefault(dep_pkg, []).append((requester, dep_spec))
                if dep_pkg not in sorted_reg:
                    _record_conflict(dep_pkg, ((requester, dep_spec),), depth + 1)
                    ok = False
                    break
                if dep_pkg in next_chosen:
                    if not matches_constraint(next_chosen[dep_pkg], dep_spec):
                        conflict = _explain_conflict(dep_pkg, sorted_reg[dep_pkg], next_constraints[dep_pkg])
                        _record_conflict(dep_pkg, conflict, depth + 1)
                        ok = False
                        break
            if not ok:
                continue

            sol = _backtrack(next_chosen, next_constraints, depth + 1)
            if sol is not None:
                return sol

        return None

    solution = _backtrack({}, init_constraints, 0)
    if solution is not None:
        return solution

    if best_conflict:
        _, pkg, conflict = max(best_conflict, key=lambda item: item[0])
        raise ResolutionError(pkg, conflict)
    raise ResolutionError("<unknown>", ())
