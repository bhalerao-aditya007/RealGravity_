"""Backtracking SemVer 2.0.0 dependency resolver stub."""
from __future__ import annotations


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


def parse_version(version: str) -> tuple[int, int, int, tuple[str | int, ...], str]:
    raise NotImplementedError("Implement parse_version")


def compare_versions(a: str, b: str) -> int:
    raise NotImplementedError("Implement compare_versions")


def matches_constraint(version: str, spec: str) -> bool:
    raise NotImplementedError("Implement matches_constraint")


def resolve(
    registry: dict[str, dict[str, dict[str, str]]],
    requirements: dict[str, str],
) -> dict[str, str]:
    raise NotImplementedError("Implement resolve")
