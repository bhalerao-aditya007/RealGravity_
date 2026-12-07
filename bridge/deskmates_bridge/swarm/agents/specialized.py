"""Specialized agents: Scout, Integrator, Judge (position-swapped), Red-team, Archivist (H3 fix)."""
from __future__ import annotations
import json
import re
from typing import Any, Dict, List
from .base import BaseAgent
from ..bus import SwarmMessage


class ScoutAgent(BaseAgent):
    async def discover_facts(self, target_files: List[str], run_id: str = "run_0") -> List[str]:
        prompt = {
            "alias": "research",
            "role": "scout",
            "messages": [
                {"role": "system", "content": "ROLE: scout. Summarize interface contracts and invariants concisely."},
                {"role": "user", "content": f"Inspect target files: {target_files}"},
            ],
            "max_tokens": 500,
        }
        res = await self.execute_call(prompt)
        fact_text = str(res.get("content", "")).strip()
        self.blackboard.post(
            entry_id=f"fact_{self.agent_id}",
            kind="fact",
            text=fact_text,
            author_agent=self.agent_id,
            author_family=self.family,
        )
        msg = SwarmMessage(
            id=f"msg_fact_{self.agent_id}",
            run_id=run_id,
            from_agent=self.agent_id,
            from_role="scout",
            topic="global/facts",
            type="FACT",
            payload={"claim": fact_text, "files": target_files},
            tokens=int(res.get("tokens_out", 0)),
        )
        self.bus.publish(msg)
        return [fact_text]


class IntegratorAgent(BaseAgent):
    async def integrate_patches(self, cell_patches: Dict[str, Any], run_id: str = "run_0") -> Dict[str, Any]:
        merged_diff = "\n".join(
            [f"# Patch for {k}\n{v.get('patch', '')}" for k, v in cell_patches.items()]
        )
        result = {"status": "merged", "unified_diff": merged_diff}
        msg = SwarmMessage(
            id=f"msg_integ_{self.agent_id}",
            run_id=run_id,
            from_agent=self.agent_id,
            from_role="integrator",
            topic="global/contracts",
            type="PATCH_PROPOSAL",
            payload=result,
        )
        self.bus.publish(msg)
        return result


class JudgeAgent(BaseAgent):
    async def evaluate_tiebreak(self, candidate_a: Dict[str, Any], candidate_b: Dict[str, Any]) -> str:
        """Position-swapped pairwise comparison via LLM to mitigate order bias (§9.6)."""
        id_a = str(candidate_a.get("cand_id", "cand_a"))
        id_b = str(candidate_b.get("cand_id", "cand_b"))

        async def _pick(first: Dict[str, Any], second: Dict[str, Any]) -> str:
            res = await self.execute_call({
                "alias": "manager",
                "role": "judge",
                "messages": [
                    {"role": "system", "content": 'Pick the safer, better-tested candidate. Respond JSON {"winner": "FIRST"|"SECOND"}.'},
                    {"role": "user", "content": f"FIRST:\n{json.dumps(first)[:1200]}\n\nSECOND:\n{json.dumps(second)[:1200]}"},
                ],
                "max_tokens": 120,
            })
            raw = str(res.get("content", "")).upper()
            return "SECOND" if "SECOND" in raw and "FIRST" not in raw else "FIRST"

        p1 = await _pick(candidate_a, candidate_b)
        p2 = await _pick(candidate_b, candidate_a)
        win_ab = id_a if p1 == "FIRST" else id_b
        win_ba = id_b if p2 == "FIRST" else id_a
        if win_ab == win_ba:
            return win_ab
        # Tie on position swap -> prefer higher verified score
        return id_a if float(candidate_a.get("score", 0.0)) >= float(candidate_b.get("score", 0.0)) else id_b


class RedTeamAgent(BaseAgent):
    async def probe_adversarial(self, candidate_patch: Dict[str, Any], run_id: str = "run_0") -> Dict[str, Any]:
        res = await self.execute_call({
            "alias": "lead",
            "role": "redteam",
            "messages": [
                {
                    "role": "system",
                    "content": 'ROLE: redteam. Find injection, auth bypass, or crash inputs. JSON: {"objection": "...", "counterexample": "...", "severity": "low|medium|high|blocker"}',
                },
                {"role": "user", "content": json.dumps(candidate_patch)[:2500]},
            ],
            "max_tokens": 500,
        })
        raw = str(res.get("content", ""))
        out = {
            "target": candidate_patch.get("cand_id", "cand"),
            "objection": raw[:400] or "Adversarial probe completed.",
            "counterexample": None,
            "severity": "medium",
        }
        try:
            m = re.search(r"\{.*\}", raw, re.DOTALL)
            if m:
                parsed = json.loads(m.group(0))
                out["objection"] = str(parsed.get("objection") or out["objection"])
                out["counterexample"] = parsed.get("counterexample")
                sev = str(parsed.get("severity", "medium")).lower()
                out["severity"] = sev if sev in ("low", "medium", "high", "blocker") else "medium"
        except Exception:
            pass
        return out


class ArchivistAgent(BaseAgent):
    async def compact_context(self) -> Dict[str, Any]:
        verified = self.blackboard.get_verified()
        return {"compacted_count": len(verified)}
