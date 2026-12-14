"""Tester Agent: Authors real acceptance tests via LLM and emits verified evidence (H3 fix)."""
from __future__ import annotations
import json
import re
from typing import Any, Dict, List
from .base import BaseAgent
from ..bus import SwarmMessage
from ...gateway.schema_guard import TesterTestsSchema, call_with_schema


class TesterAgent(BaseAgent):
    async def author_tests(
        self,
        cell_id: str,
        contract_spec: Dict[str, Any],
        round_no: int = 1,
        run_id: str = "run_0",
    ) -> List[str]:
        prompt = {
            "alias": "qa",
            "role": "tester",
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "ROLE: tester. Write concrete, non-trivial pytest assertions testing edge cases. "
                        "Assume target module symbols are ALREADY imported in scope (never import target file by filename). "
                        "Never emit `assert True`. Respond as JSON: {\"tests\": [\"def test_...(): ...\"]}"
                    ),
                },
                {"role": "user", "content": f"Author acceptance tests for cell {cell_id}: {json.dumps(contract_spec)}"},
            ],
            "max_tokens": 900,
        }
        tests: List[str] = []
        try:
            parsed = await call_with_schema(
                self.execute_call,
                prompt,
                TesterTestsSchema,
                max_repairs=1,
            )
            tests = [str(t) for t in parsed.tests if str(t).strip()]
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
