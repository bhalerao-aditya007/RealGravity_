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
        if not src or "assert True" in src and src.count("assert ") == 1:
            continue
        try:
            ast.parse(src)
        except SyntaxError:
            continue
        valid.append(src)
    return valid


class TesterAgent(BaseAgent):
    async def author_tests(
        self,
        cell_id: str,
        contract_spec: Dict[str, Any],
        round_no: int = 1,
        run_id: str = "run_0",
        existing_code: str = "",
        goal: str = "",
    ) -> List[str]:
        ctx_parts = [f"Author acceptance tests for cell {cell_id}: {json.dumps(contract_spec)}"]
        if goal:
            ctx_parts.append(f"Goal:\n{goal[:3000]}")
        if existing_code:
            ctx_parts.append(f"Target module API / existing source:\n```python\n{existing_code[:8000]}\n```")
        prompt = {
            "alias": "qa",
            "role": "tester",
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "ROLE: tester. Write 2-4 concise, syntactically valid pytest functions testing real behavior and edge cases. "
                        "Use the exact class/function names from the target module source. "
                        "Assume target module symbols are ALREADY imported in scope (never import target file by filename). "
                        "Never emit bare `assert True`. "
                        'Respond ONLY as JSON: {"tests": ["def test_...():\\n    ..."]}'
                    ),
                },
                {"role": "user", "content": "\n\n".join(ctx_parts)},
            ],
            "max_tokens": 2400,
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
