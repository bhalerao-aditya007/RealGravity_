"""Staged evaluation harness package for RealGravity."""
from __future__ import annotations

from typing import Any

__all__ = [
    "EvalTask",
    "EvalArmResult",
    "EvalReport",
    "StagedEvalHarness",
    "discover_eval_tasks",
    "bootstrap_ci",
]


def __getattr__(name: str) -> Any:
    if name in __all__:
        from . import harness
        return getattr(harness, name)
    raise AttributeError(name)
