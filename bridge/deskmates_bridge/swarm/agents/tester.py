"""Tester Agent: Authors real acceptance tests via LLM and emits verified evidence (H3 fix)."""
from __future__ import annotations
import ast
import json
import re
from typing import Any, Dict, List
from .base import BaseAgent
from ..bus import SwarmMessage
from ...gateway.schema_guard import TesterTestsSchema, call_with_schema


def _filter_valid_tests(raw_tests: List[str]) -> List[str]:
    """Keep only syntactically valid Python test snippets (avoid failing coder on tester typos)."""
    valid: List[str] = []
    for t in raw_tests:
        src = str(t).strip()
        if not src:
            continue
        if "assert True" in src and src.count("assert ") == 1:
            continue
        try:
            ast.parse(src)
        except SyntaxError:
            continue
        valid.append(src)
    return valid


def _extract_test_functions_from_python(text: str) -> List[str]:
    """Extract individual valid top-level `def test_*` functions from raw/fenced Python."""
    s = (text or "").strip()
    m = re.search(r"```(?:python|py)?\s*\n(.*?)```", s, re.DOTALL | re.IGNORECASE)
    if m:
        s = m.group(1).strip()
    try:
        tree = ast.parse(s)
    except SyntaxError:
        return []
    lines = s.splitlines()
    extracted: List[str] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            start = node.lineno - 1
            end = getattr(node, "end_lineno", None) or (start + 1)
            extracted.append("\n".join(lines[start:end]))
    return _filter_valid_tests(extracted)


class TesterAgent(BaseAgent):
    async def author_tests(
        self,
        cell_id: str,
        contract_spec: Dict[str, Any],
        round_no: int = 1,
        run_id: str = "run_0",
        existing_code: str = "",
        goal: str = "",
        compact: bool = False,
    ) -> List[str]:
        ctx_parts = [f"Author acceptance tests for cell {cell_id}: {json.dumps(contract_spec)}"]
        if goal:
            ctx_parts.append(f"Goal:\n{goal[:3000]}")
        if existing_code:
            ctx_parts.append(f"Target module API / existing source:\n```python\n{existing_code[:8000]}\n```")
        count_hint = "2 short" if compact else "2-4 concise"
        prompt = {
            "alias": "qa",
            "role": "tester",
            "messages": [
                {
                    "role": "system",
                    "content": (
                        f"ROLE: tester. Write {count_hint} syntactically valid pytest functions (<= 25 lines each) "
                        "testing key behavior, state transitions, and edge cases. "
                        "Use exact class/function names from the target module source. "
                        "Assume target module symbols are ALREADY imported in scope (never import target file by filename). "
                        "Never emit bare `assert True`. "
                        'Respond ONLY as JSON: {"tests": ["def test_...():\\n    ..."]}'
                    ),
                },
                {"role": "user", "content": "\n\n".join(ctx_parts)},
            ],
            "max_tokens": 4096,
        }
        tests: List[str] = []
        try:
            parsed = await call_with_schema(
                self.execute_call,
                prompt,
                TesterTestsSchema,
                max_repairs=1,
            )
            tests = _filter_valid_tests([str(t) for t in parsed.tests if str(t).strip()])
        except Exception:
            tests = []

        # Fallback: avoid JSON double-escaping failures by asking for raw fenced Python directly.
        if not tests:
            py_prompt = {
                "alias": "qa",
                "role": "tester",
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "ROLE: tester. Output ONLY a single ```python code block containing "
                            "2-3 short pytest functions (def test_...():, <= 20 lines each). "
                            "Assume target module symbols are already imported. Never emit bare `assert True`."
                        ),
                    },
                    {"role": "user", "content": "\n\n".join(ctx_parts)},
                ],
                "max_tokens": 2048,
            }
            try:
                raw_py = await self.execute_call(py_prompt)
                py_text = raw_py.get("content", "") if isinstance(raw_py, dict) else str(raw_py or "")
                tests = _extract_test_functions_from_python(str(py_text or ""))
            except Exception:
                tests = []

        msg = SwarmMessage(
            id=f"msg_test_{self.agent_id}_{round_no}",
            run_id=run_id,
            from_agent=self.agent_id,
            from_role="tester",
            topic=f"cell/{cell_id}/evidence",
            type="EVIDENCE",
            payload={"test_id": f"test_{cell_id}", "tests": tests, "count": len(tests)},
            cell_id=cell_id,
            round=round_no,
            tokens=self.tokens_out,
        )
        self.bus.publish(msg)
        return tests
