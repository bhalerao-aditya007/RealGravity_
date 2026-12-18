# RG_CANARY_HARD10_c4d819e05b2a6f73
from __future__ import annotations

import itertools
import random

import pytest

from resolver import ResolutionError, compare_versions, matches_constraint, parse_version, resolve


def test_parse_and_compare_semver():
    assert parse_version("1.2.3") == (1, 2, 3, (), "")
    assert parse_version("2.0.0-alpha.1+build.42") == (2, 0, 0, ("alpha", 1), "build.42")

    for bad in ["1.2", "01.2.3", "1.02.3", "1.2.3-01", "v1.2.3", "1.2.3-", ""]:
        with pytest.raises(ValueError):
            parse_version(bad)

    ordered = [
        "1.0.0-alpha",
        "1.0.0-alpha.1",
        "1.0.0-alpha.beta",
        "1.0.0-beta",
        "1.0.0-beta.2",
        "1.0.0-beta.11",
        "1.0.0-rc.1",
        "1.0.0",
    ]
    for i in range(len(ordered)):
        for j in range(len(ordered)):
            expected = -1 if i < j else (1 if i > j else 0)
            assert compare_versions(ordered[i], ordered[j]) == expected

    # Build metadata ignored
    assert compare_versions("1.0.0+exp.sha.1", "1.0.0+exp.sha.2") == 0


def test_operators_and_ranges():
    # Caret
    assert matches_constraint("1.9.9", "^1.2.3")
    assert not matches_constraint("2.0.0", "^1.2.3")
    assert not matches_constraint("1.2.2", "^1.2.3")
    assert matches_constraint("0.2.9", "^0.2.3")
    assert not matches_constraint("0.3.0", "^0.2.3")
    assert matches_constraint("0.0.3", "^0.0.3")
    assert not matches_constraint("0.0.4", "^0.0.3")
    assert matches_constraint("0.0.0", "^0.0.0")
    assert not matches_constraint("0.0.1", "^0.0.0")

    # Tilde
    assert matches_constraint("1.2.9", "~1.2.3")
    assert not matches_constraint("1.3.0", "~1.2.3")
    assert matches_constraint("0.0.9", "~0.0.3")
    assert not matches_constraint("0.1.0", "~0.0.3")

    # Equality, inequality, wildcard, compound
    assert matches_constraint("1.2.3+b1", "==1.2.3")
    assert matches_constraint("1.2.3+b1", "1.2.3")
    assert not matches_constraint("1.2.3+b1", "!=1.2.3")
    assert matches_constraint("1.5.0", ">=1.0.0, <2.0.0")
    assert matches_constraint("1.5.0", ">=1.0.0 <2.0.0")
    assert matches_constraint("1.5.0", "*")
    assert not matches_constraint("1.5.0-alpha.1", "*")


def test_prerelease_rules():
    # Prerelease excluded unless same core tuple explicitly mentioned
    assert not matches_constraint("1.2.4-alpha.1", ">=1.2.3-alpha.1, <2.0.0")
    assert not matches_constraint("2.0.0-alpha.1", ">=1.2.3, <2.0.0")
    assert matches_constraint("1.2.3-beta.1", ">=1.2.3-alpha.1, <2.0.0")
    assert matches_constraint("1.3.0", ">=1.2.3-alpha.1, <2.0.0")
    assert matches_constraint("1.2.3-rc.1", "^1.2.3-alpha.1")
    assert not matches_constraint("1.2.4-rc.1", "^1.2.3-alpha.1")
    assert matches_constraint("1.2.3-beta.2", "==1.2.3-beta.2")
    assert not matches_constraint("1.2.3-alpha.1", "!=1.2.3-beta.1")


def test_diamond_backtracking():
    # Greedy picks a@2.0.0 and b@2.0.0, which conflict on c.
    # Backtracking must pick b@1.0.0 (or a@1.0.0) so all agree on c@1.5.0.
    registry = {
        "a": {
            "2.0.0": {"c": "^1.0.0"},
            "1.0.0": {"c": "^1.0.0"},
        },
        "b": {
            "2.0.0": {"c": "^2.0.0"},
            "1.0.0": {"c": "~1.5.0"},
        },
        "c": {
            "2.1.0": {},
            "1.5.2": {},
            "1.4.0": {},
        },
    }
    sol = resolve(registry, {"a": "*", "b": "*"})
    assert sol == {"a": "2.0.0", "b": "1.0.0", "c": "1.5.2"}


def test_cyclic_dependencies():
    registry = {
        "a": {"2.0.0": {"b": "^2.0.0"}, "1.0.0": {"b": "^1.0.0"}},
        "b": {"2.0.0": {"a": "^1.0.0"}, "1.0.0": {"a": "^1.0.0"}},
    }
    sol = resolve(registry, {"a": "*"})
    assert sol == {"a": "1.0.0", "b": "1.0.0"}

    # Unsatisfiable cycle (both constraints individually satisfiable, mutually incompatible)
    unsat = {
        "a": {"1.0.0": {"b": "==1.0.0"}, "2.0.0": {}},
        "b": {"1.0.0": {"a": "==2.0.0"}},
    }
    with pytest.raises(ResolutionError) as exc_info:
        resolve(unsat, {"a": "==1.0.0"})
    assert exc_info.value.package == "a"
    assert len(exc_info.value.conflicting_constraints) == 2


def test_minimal_conflicting_pair_explanation():
    registry = {
        "a": {"1.0.0": {"core": "^1.0.0"}},
        "b": {"1.0.0": {"core": "^2.0.0"}},
        "c": {"1.0.0": {"core": ">=1.0.0, <3.0.0"}},
        "core": {"1.2.0": {}, "2.1.0": {}},
    }
    with pytest.raises(ResolutionError) as exc_info:
        resolve(registry, {"a": "==1.0.0", "b": "==1.0.0", "c": "==1.0.0"})
    err = exc_info.value
    assert err.package == "core"
    assert len(err.conflicting_constraints) == 2
    reqs = {r for r, _ in err.conflicting_constraints}
    assert reqs == {"a@1.0.0", "b@1.0.0"}
    # Each individually matches >=1 version, together match 0
    s1 = {v for v in registry["core"] if matches_constraint(v, err.conflicting_constraints[0][1])}
    s2 = {v for v in registry["core"] if matches_constraint(v, err.conflicting_constraints[1][1])}
    assert s1 and s2 and not (s1 & s2)


def test_empty_and_missing():
    assert resolve({}, {}) == {}
    with pytest.raises(ResolutionError) as exc_info:
        resolve({}, {"ghost": "^1.0.0"})
    assert exc_info.value.package == "ghost"


def _oracle_solve(
    registry: dict[str, dict[str, dict[str, str]]],
    requirements: dict[str, str],
) -> dict[str, str] | None:
    pkgs = sorted(registry.keys())
    if any(r not in registry for r in requirements):
        return None
    for assignment in itertools.product(*(registry[p].keys() for p in pkgs)):
        env = dict(zip(pkgs, assignment))
        if not all(matches_constraint(env[r], spec) for r, spec in requirements.items()):
            continue
        # BFS reachability from requirements
        reachable: set[str] = set()
        stack = list(requirements.keys())
        ok = True
        while stack:
            p = stack.pop()
            if p in reachable:
                continue
            reachable.add(p)
            for dep, spec in registry[p][env[p]].items():
                if dep not in env or not matches_constraint(env[dep], spec):
                    ok = False
                    break
                if dep not in reachable:
                    stack.append(dep)
            if not ok:
                break
        if ok:
            return {p: env[p] for p in reachable}
    return None


def _verify_solution(
    registry: dict[str, dict[str, dict[str, str]]],
    requirements: dict[str, str],
    sol: dict[str, str],
) -> None:
    reachable: set[str] = set()
    stack = list(requirements.keys())
    for r, spec in requirements.items():
        assert r in sol
        assert sol[r] in registry[r]
        assert matches_constraint(sol[r], spec)
    while stack:
        p = stack.pop()
        if p in reachable:
            continue
        reachable.add(p)
        for dep, spec in registry[p][sol[p]].items():
            assert dep in sol
            assert sol[dep] in registry[dep]
            assert matches_constraint(sol[dep], spec)
            stack.append(dep)
    assert set(sol.keys()) == reachable


def test_brute_force_oracle_80_universes():
    rng = random.Random(202610)
    version_pool = ["0.0.1", "0.0.2", "0.1.0", "0.1.2", "1.0.0-alpha.1", "1.0.0", "1.1.0", "1.2.0", "2.0.0"]
    ops = ["^", "~", ">=", "<", "=="]

    sat_count = 0
    unsat_count = 0

    for _ in range(80):
        n_pkgs = rng.randint(3, 4)
        pkgs = [f"p{i}" for i in range(n_pkgs)]
        registry: dict[str, dict[str, dict[str, str]]] = {}

        for p in pkgs:
            k_vers = rng.randint(2, 3)
            vers = sorted(rng.sample(version_pool, k_vers))
            registry[p] = {}
            for v in vers:
                deps: dict[str, str] = {}
                other_pkgs = [q for q in pkgs if q != p]
                for q in rng.sample(other_pkgs, rng.randint(0, min(2, len(other_pkgs)))):
                    op = rng.choice(ops)
                    target = rng.choice(version_pool)
                    deps[q] = f"{op}{target}"
                registry[p][v] = deps

        # Pick 1-2 root requirements
        roots = rng.sample(pkgs, rng.randint(1, 2))
        requirements: dict[str, str] = {}
        for r in roots:
            if rng.random() < 0.35:
                requirements[r] = "*"
            else:
                requirements[r] = f"{rng.choice(ops)}{rng.choice(version_pool)}"

        oracle = _oracle_solve(registry, requirements)
        if oracle is not None:
            sol = resolve(registry, requirements)
            _verify_solution(registry, requirements, sol)
            sat_count += 1
        else:
            with pytest.raises(ResolutionError):
                resolve(registry, requirements)
            unsat_count += 1

    assert sat_count >= 10
    assert unsat_count >= 10
