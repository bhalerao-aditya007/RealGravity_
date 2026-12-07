"""Tester Agent: Authors real acceptance tests via LLM and emits verified evidence (H3 fix)."""
from __future__ import annotations
import json
import re
from typing import Any, Dict, List
from .base import BaseAgent
from ..bus import SwarmMessage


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
        res = await self.execute_call(prompt)
        raw = str(res.get("content", ""))
        tests: List[str] = []
        try:
            clean_raw = raw.strip()
            if clean_raw.startswith("```"):
                clean_raw = re.sub(r"^```[a-zA-Z0-9_-]*\s*\n?", "", clean_raw)
                clean_raw = re.sub(r"\n?```\s*$", "", clean_raw).strip()
            m = re.search(r"\{.*\}", clean_raw, re.DOTALL)
            if m:
                parsed = json.loads(m.group(0))
                if isinstance(parsed.get("tests"), list):
                    tests = [str(t) for t in parsed["tests"] if str(t).strip()]
        except Exception:
            pass
        if not tests and "def test_" in raw:
            tests = [raw.strip()]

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
            tokens=int(res.get("tokens_out", 0)),
        )
        self.bus.publish(msg)
        return tests
