"""Coder Agent: Generates real candidate code & unified diffs via LLM (H2 fix)."""
from __future__ import annotations
import difflib
import json
import re
from typing import Any, Dict, List
from .base import BaseAgent
from ..bus import SwarmMessage


class CoderAgent(BaseAgent):
    async def propose_patch(
        self,
        cell_id: str,
        files: List[str],
        contract_spec: Dict[str, Any],
        round_no: int = 1,
        run_id: str = "run_0",
        existing_code: str = "",
        goal: str = "",
    ) -> Dict[str, Any]:
        target_file = files[0] if files else "solution.py"
        prompt = {
            "alias": "code",
            "role": "coder",
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "ROLE: coder in a verified-patch swarm. Edit ONLY files in write-set. "
                        'Respond ONLY as JSON: {"code": "<full updated file source>", "reason": "<concise rationale>"}'
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Goal: {goal}\nCell: {cell_id}\nTarget file: {target_file}\n"
                        f"Contract: {json.dumps(contract_spec)}\n"
                        f"Existing content:\n```\n{existing_code[:3000]}\n```"
                    ),
                },
            ],
            "max_tokens": 1800,
        }
        res = await self.execute_call(prompt)
        raw = str(res.get("content", ""))
        code_text = raw.strip()
        if code_text.startswith("```"):
            code_text = re.sub(r"^```[a-zA-Z0-9_-]*\s*\n?", "", code_text)
            code_text = re.sub(r"\n?```\s*$", "", code_text).strip()
        reason = f"Implements contract for {cell_id}"
        try:
            clean_raw = raw.strip()
            if clean_raw.startswith("```"):
                clean_raw = re.sub(r"^```[a-zA-Z0-9_-]*\s*\n?", "", clean_raw)
                clean_raw = re.sub(r"\n?```\s*$", "", clean_raw).strip()
            m = re.search(r"\{.*\}", clean_raw, re.DOTALL)
            if m:
                parsed = json.loads(m.group(0))
                if parsed.get("code"):
                    code_text = str(parsed["code"])
                if parsed.get("reason"):
                    reason = str(parsed["reason"])
        except Exception:
            pass

        diff_lines = list(
            difflib.unified_diff(
                existing_code.splitlines(keepends=True),
                code_text.splitlines(keepends=True),
                fromfile=f"a/{target_file}",
                tofile=f"b/{target_file}",
            )
        )
        patch_diff = "".join(diff_lines) if diff_lines else (
            f"--- a/{target_file}\n+++ b/{target_file}\n"
            + "\n".join(f"+{ln}" for ln in code_text.splitlines())
        )

        proposal = {
            "cell_id": cell_id,
            "target_file": target_file,
            "code": code_text,
            "patch_diff": patch_diff,
            "files": files,
            "reason": reason,
            "linked_check": contract_spec.get("acceptance_tests", ["test_default"])[0],
        }

        msg = SwarmMessage(
            id=f"msg_patch_{self.agent_id}_{round_no}",
            run_id=run_id,
            from_agent=self.agent_id,
            from_role="coder",
            topic=f"cell/{cell_id}/proposals",
            type="PATCH_PROPOSAL",
            payload={"cell_id": cell_id, "files": files, "reason": reason},
            cell_id=cell_id,
            round=round_no,
            tokens=int(res.get("tokens_out", 0)),
        )
        self.bus.publish(msg)
        return proposal
