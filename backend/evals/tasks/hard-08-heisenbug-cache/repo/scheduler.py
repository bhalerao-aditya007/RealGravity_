"""Deterministic turn-based interleaving scheduler harness."""
from __future__ import annotations

import random
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional


@dataclass
class _Worker:
    name: str
    fn: Callable[[], Any]
    turn_event: threading.Event = field(default_factory=threading.Event)
    yielded_event: threading.Event = field(default_factory=threading.Event)
    done: bool = False
    result: Any = None
    error: Optional[BaseException] = None
    tid: Optional[int] = None
    thread: Optional[threading.Thread] = None


class DeterministicScheduler:
    """Controls interleavings of concurrent tasks across hook yield points.

    Uses per-worker events plus a short progress timeout so even lock-based
    fixes cannot deadlock the harness.
    """

    def __init__(self, seed: int = 0, step_timeout_s: float = 0.008) -> None:
        self._rng = random.Random(seed)
        self._step_timeout_s = step_timeout_s
        self._workers: Dict[int, _Worker] = {}
        self._all: List[_Worker] = []
        self._lock = threading.Lock()
        self.trace: List[str] = []

    def hook(self, label: str) -> None:
        tid = threading.get_ident()
        with self._lock:
            worker = self._workers.get(tid)
            if worker is None:
                return
            self.trace.append(f"{worker.name}:{label}")
        worker.yielded_event.set()
        worker.turn_event.wait()
        worker.turn_event.clear()

    def spawn(self, name: str, fn: Callable[[], Any]) -> None:
        worker = _Worker(name=name, fn=fn)

        def _entry() -> None:
            tid = threading.get_ident()
            worker.tid = tid
            with self._lock:
                self._workers[tid] = worker
            # Pause before executing first step so scheduler controls initial ordering
            worker.yielded_event.set()
            worker.turn_event.wait()
            worker.turn_event.clear()
            try:
                worker.result = fn()
            except BaseException as exc:  # pragma: no cover - surfaced in results
                worker.error = exc
            finally:
                worker.done = True
                worker.yielded_event.set()

        th = threading.Thread(target=_entry, name=f"sched-{name}", daemon=True)
        worker.thread = th
        self._all.append(worker)
        th.start()
        worker.yielded_event.wait(timeout=1.0)

    def run(self, max_steps: int = 200) -> Dict[str, Any]:
        steps = 0
        while steps < max_steps:
            alive = [w for w in self._all if not w.done]
            if not alive:
                break
            chosen = self._rng.choice(alive)
            chosen.yielded_event.clear()
            chosen.turn_event.set()
            timeout = 0.05 if len(alive) == 1 else self._step_timeout_s
            progressed = chosen.yielded_event.wait(timeout=timeout)
            if not progressed and not chosen.done:
                # Worker is likely blocked on a lock held by another worker; defer it
                chosen.turn_event.clear()
            steps += 1

        # Release any remaining worker cleanly
        for w in self._all:
            if not w.done:
                w.turn_event.set()
            if w.thread is not None:
                w.thread.join(timeout=1.0)

        for w in self._all:
            if w.error is not None:
                raise w.error
        return {w.name: w.result for w in self._all}
