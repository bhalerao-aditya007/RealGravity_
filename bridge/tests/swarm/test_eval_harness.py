import json
from pathlib import Path
import pytest

from deskmates_bridge.evals.harness import StagedEvalHarness, bootstrap_ci, discover_eval_tasks
from deskmates_bridge.swarm.controller import SwarmController
from deskmates_bridge.swarm.scheduler.planner_capacity import CapacityBucket, CapacityMap

TASKS_DIR = Path(__file__).resolve().parents[3] / "backend" / "evals" / "tasks"

# Reference fixes keyed by task_id substring to test end-to-end hidden verification mechanics
SOLUTIONS = {
    "task-01": {
        "math_utils.py": "def add(a: int, b: int) -> int:\n    return a + b\n",
    },
    "task-02": {
        "python_pkg/string_utils.py": (
            "def reverse_string(s: str) -> str:\n"
            "    if not isinstance(s, str):\n"
            "        raise TypeError('Input must be a string')\n"
            "    return s[::-1]\n"
        ),
    },
    "task-03": {
        "python_pkg/core.py": (
            "from .math_utils import add\n"
            "from .string_utils import reverse_string\n\n"
            "def process_data(text: str, count: int) -> str:\n"
            "    rev = reverse_string(text)\n"
            "    total = add(count, len(text))\n"
            "    return f\"{rev}:{total}\"\n"
        ),
    },
    "task-04": {
        "python_pkg/math_utils.py": (
            "def add(a: int, b: int) -> int:\n    return a + b\n"
            "def average(numbers: list[float]) -> float:\n"
            "    if not numbers:\n        raise ValueError('List cannot be empty')\n"
            "    return sum(numbers) / len(numbers)\n"
        ),
        "python_pkg/__init__.py": "from .math_utils import add, average\n",
    },
    "task-05": {
        "limiter.py": (
            "from collections import deque\n\n"
            "class SlidingWindowLimiter:\n"
            "    def __init__(self, capacity: int, window_s: float) -> None:\n"
            "        if capacity <= 0 or window_s <= 0:\n            raise ValueError('invalid')\n"
            "        self.capacity = capacity\n        self.window_s = window_s\n        self.events = deque()\n"
            "    def allow(self, now: float) -> bool:\n"
            "        cutoff = now - self.window_s\n"
            "        while self.events and self.events[0] <= cutoff:\n            self.events.popleft()\n"
            "        if len(self.events) >= self.capacity:\n            return False\n"
            "        self.events.append(now)\n        return True\n"
        ),
    },
    "task-06": {
        "safe_path.py": (
            "from pathlib import Path\n\n"
            "def safe_join(base_dir: str, rel_path: str) -> str:\n"
            "    if Path(rel_path).is_absolute():\n        raise ValueError('absolute')\n"
            "    base = Path(base_dir).resolve()\n"
            "    target = (base / rel_path).resolve()\n"
            "    if target != base and base not in target.parents:\n        raise ValueError('escape')\n"
            "    return str(target)\n"
        ),
    },
    "task-07": {
        "query_builder.py": (
            "def escape_like(term: str, escape_char: str = '\\\\') -> str:\n"
            "    out = term.replace(escape_char, escape_char * 2)\n"
            "    return out.replace('%', escape_char + '%').replace('_', escape_char + '_')\n\n"
            "def build_search_query(term: str) -> tuple[str, tuple[str, ...]]:\n"
            "    return (\"SELECT id FROM items WHERE name LIKE ? ESCAPE '\\\\'\", (f\"%{escape_like(term)}%\",))\n"
        ),
    },
    "task-08": {
        "lru_cache.py": (
            "from collections import OrderedDict\n\n"
            "class LRUCache:\n"
            "    def __init__(self, capacity: int) -> None:\n"
            "        if capacity <= 0:\n            raise ValueError('capacity <= 0')\n"
            "        self.capacity = capacity\n        self._data = OrderedDict()\n"
            "    def get(self, key: str):\n"
            "        if key not in self._data:\n            return None\n"
            "        self._data.move_to_end(key)\n        return self._data[key]\n"
            "    def put(self, key: str, value) -> None:\n"
            "        self._data[key] = value\n        self._data.move_to_end(key)\n"
            "        if len(self._data) > self.capacity:\n            self._data.popitem(last=False)\n"
        ),
    },
    "task-09": {
        "retry.py": (
            "import time\n\n"
            "def retry_with_backoff(fn, max_retries: int = 3, base_delay: float = 0.1, sleep_fn=time.sleep):\n"
            "    if max_retries < 0:\n        raise ValueError('negative')\n"
            "    for attempt in range(max_retries + 1):\n"
            "        try:\n            return fn()\n"
            "        except (RuntimeError, TimeoutError, OSError):\n"
            "            if attempt >= max_retries:\n                raise\n"
            "            sleep_fn(base_delay * (2 ** attempt))\n"
        ),
    },
    "task-10": {
        "config_validator.py": (
            "def validate_config(cfg: dict) -> dict:\n"
            "    if 'host' not in cfg or not isinstance(cfg['host'], str) or not cfg['host']:\n        raise ValueError('host')\n"
            "    port = cfg.get('port')\n"
            "    if isinstance(port, bool) or not isinstance(port, int) or not (1 <= port <= 65535):\n        raise ValueError('port')\n"
            "    out = dict(cfg)\n    out.setdefault('timeout_s', 30)\n    return out\n"
        ),
    },
}


async def _eval_mock_caller(req: dict, **kwargs):
    msgs = " ".join(str(m.get("content", "")) for m in req.get("messages", []))
    role = str(req.get("role", ""))
    agent_id = str(req.get("agent_id", "seat"))
    task_id = str(req.get("task_id", ""))
    key = next((k for k in SOLUTIONS if k in task_id), "task-01")
    sol_files = SOLUTIONS[key]

    if "failure mode" in msgs.lower():
        return {"content": json.dumps({"reason": f"Edge case {agent_id}", "severity": "medium", "likelihood": 0.5, "detectability": 0.5}), "tokens_in": 15, "tokens_out": 15}
    if "blind independent proposal" in msgs.lower():
        return {"content": json.dumps({"title": f"Option {agent_id}", "approach": f"Approach {agent_id}", "assumptions": ["Valid"], "risks": [], "confidence": 0.8}), "tokens_in": 15, "tokens_out": 15}
    if "critiquing" in msgs.lower():
        return {"content": json.dumps({"objection": f"Review {agent_id}", "severity": "low"}), "tokens_in": 15, "tokens_out": 10}
    if role == "judge":
        return {"content": json.dumps({"ranking": ["cluster_1"], "confidence": 0.9}), "tokens_in": 15, "tokens_out": 10}
    if role == "synthesizer":
        return {"content": json.dumps({"summary": "Synthesized fix", "resolved_objection_ids": [], "target_files": list(sol_files.keys())}), "tokens_in": 15, "tokens_out": 15}
    if role == "localizer":
        return {"content": json.dumps({"target_files": list(sol_files.keys())}), "tokens_in": 15, "tokens_out": 10}
    if role in ("single_model", "agentless_repair"):
        # Arm A leaves bug on task-08, Arm B passes most, Arm E fixes all
        if role == "single_model" and key in ("task-06", "task-08"):
            return {"content": json.dumps({"files": {k: "def broken(): pass\n" for k in sol_files}}), "tokens_in": 50, "tokens_out": 30}
        return {"content": json.dumps({"files": sol_files}), "tokens_in": 50, "tokens_out": 40}
    if role == "coder":
        # Pick the file matching Target file in prompt
        matched_code = next(iter(sol_files.values()))
        for fname, src in sol_files.items():
            if fname in msgs:
                matched_code = src
                break
        return {"content": json.dumps({"code": matched_code, "reason": f"Fix {key}"}), "tokens_in": 40, "tokens_out": 40}
    if role == "tester":
        return {"content": json.dumps({"tests": ["def test_nonempty():\n    assert len('ok') == 2\n"]}), "tokens_in": 20, "tokens_out": 20}
    return {"content": "{}", "tokens_in": 10, "tokens_out": 10}


@pytest.mark.asyncio
async def test_benchmark_arms_execution():
    arms = ["A0", "S10"]
    results = {}
    cap = CapacityMap()
    for p in ("groq", "nvidia", "openrouter", "go"):
        cap.add_bucket(CapacityBucket(provider=p, model=f"{p}/fast", quota_group=f"{p}:free", rpm=600, tpm=500000))

    for arm in arms:
        n = 10 if arm == "S10" else 1
        ctrl = SwarmController(run_id=f"bench_{arm}", n=n, task_kind="deliberative", capacity_map=cap, llm_caller=_eval_mock_caller)
        rep = await ctrl.run_deliberation(goal="Benchmark algorithmic problem")
        results[arm] = {"status": ctrl.state, "winner": rep.get("winning_cluster"), "n": n}

    assert all(r["status"] == "DONE" for r in results.values())


@pytest.mark.timeout(240)
@pytest.mark.asyncio
async def test_staged_10_task_eval_harness_and_resume(tmp_path):
    tasks = discover_eval_tasks(TASKS_DIR, limit=10)
    assert len(tasks) == 10

    ckpt = tmp_path / "eval_ckpt.json"
    harness = StagedEvalHarness(
        llm_caller=_eval_mock_caller,
        tasks_root=TASKS_DIR,
        checkpoint_path=ckpt,
        max_total_calls=500,
        swarm_n=4,
    )
    report = await harness.run(arms=("A", "B", "E"), task_limit=10)
    assert report.arms["A"].tasks_run == 10
    assert report.arms["B"].tasks_run == 10
    assert report.arms["E"].tasks_run == 10
    assert report.arms["E"].pass_at_1 > report.arms["A"].pass_at_1
    assert report.arms["E"].cpvc is not None and report.arms["E"].cpvc > 0
    assert ckpt.is_file()

    # Resuming from checkpoint uses 0 extra calls
    resumed = StagedEvalHarness(llm_caller=_eval_mock_caller, tasks_root=TASKS_DIR, checkpoint_path=ckpt, swarm_n=4)
    rep2 = await resumed.run(arms=("A", "B", "E"), task_limit=10)
    assert resumed.calls_used == 0
    assert rep2.arms["E"].tasks_passed == report.arms["E"].tasks_passed


def test_bootstrap_ci_bounds():
    lo, hi = bootstrap_ci([True] * 8 + [False] * 2)
    assert 0.0 <= lo <= 0.8 <= hi <= 1.0
