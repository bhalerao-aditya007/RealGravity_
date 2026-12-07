"""Critic Agent: Evaluates candidate patches/clusters via real LLM calls (H3 fix)."""
from __future__ import annotations
import json
import re
from typing import Any, Dict
from .base import BaseAgent
from ..bus import SwarmMessage


class CriticAgent(BaseAgent):
    async def review_patch(
        self,
        cell_id: str,
        target_patch: Dict[str, Any],
        round_no: int = 1,
        run_id: str = "run_0",
    ) -> Dict[str, Any]:
        prompt = {
            "alias": "lead",
            "role": "critic",
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "ROLE: critic. Find concrete defects, edge cases, or security flaws with counterexamples. "
                        'Respond ONLY as JSON: {"objection": "...", "counterexample": "...", "severity": "low|medium|high|blocker"}'
                    ),
                },
                {"role": "user", "content": f"Review candidate patch for {cell_id}: {json.dumps(target_patch)[:3000]}"},
            ],
            "max_tokens": 500,
        }
        res = await self.execute_call(prompt)
        raw = str(res.get("content", ""))
        objection = {
            "target": target_patch.get("cell_id", cell_id),
            "objection": raw[:400] or "No structured critique returned.",
            "counterexample": None,
            "severity": "medium",
        }
        try:
            m = re.search(r"\{.*\}", raw, re.DOTALL)
            if m:
                parsed = json.loads(m.group(0))
                objection["objection"] = str(parsed.get("objection") or objection["objection"])
                objection["counterexample"] = parsed.get("counterexample")
                sev = str(parsed.get("severity", "medium")).lower()
                objection["severity"] = sev if sev in ("low", "medium", "high", "blocker") else "medium"
        except Exception:
            pass

        msg = SwarmMessage(
            id=f"msg_crit_{self.agent_id}_{round_no}",
            run_id=run_id,
            from_agent=self.agent_id,
            from_role="critic",
            topic=f"cell/{cell_id}/debate",
            type="OBJECTION",
            payload=objection,
            cell_id=cell_id,
            round=round_no,
            tokens=int(res.get("tokens_out", 0)),
        )
        self.bus.publish(msg)
        return objection
