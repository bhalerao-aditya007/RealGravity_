"""Coder Agent: Generates real candidate code & unified diffs via LLM (H2 fix)."""
from __future__ import annotations
import difflib
import json
import re
from typing import Any, Dict, List
from .base import BaseAgent
from ..bus import SwarmMessage
from ...gateway.schema_guard import CoderPatchSchema, call_with_schema


def _apply_search_replace(existing: str, raw: str) -> str:
    """Apply <<<SEARCH / === / >>>REPLACE blocks without rewriting entire large files."""
    blocks = re.findall(
        r"<<<SEARCH\r?\n(.*?)\r?\n===\r?\n(.*?)\r?\n>>>REPLACE",
        raw,
        re.DOTALL,
    )
    if not blocks:
        return ""
    updated = existing
    applied = 0
    for old, new in blocks:
        if old in updated:
            updated = updated.replace(old, new, 1)
            applied += 1
    return updated if applied > 0 else ""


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
        max_context_chars: int = 48000,
        feedback: str = "",
    ) -> Dict[str, Any]:
        target_file = files[0] if files else "solution.py"
        line_count = len(existing_code.splitlines())
        use_patch_blocks = line_count > 300
        # Avoid silent truncation (P0-1): send full file up to max_context_chars.
        context_snippet = existing_code if len(existing_code) <= max_context_chars else existing_code[:max_context_chars]
        if use_patch_blocks:
            sys_prompt = (
                "ROLE: coder in a verified-patch swarm. Edit ONLY files in write-set. "
                "This file exceeds 300 lines; emit targeted edits using:\n"
                "<<<SEARCH\n<exact existing lines>\n===\n<replacement lines>\n>>>REPLACE\n"
                'Respond ONLY as JSON: {"code": "<one or more SEARCH/REPLACE blocks>", "reason": "<concise rationale>"}'
            )
            max_tok = 6144
        else:
            sys_prompt = (
                "ROLE: coder in a verified-patch swarm. Edit ONLY files in write-set. "
                'Respond ONLY as JSON: {"code": "<full updated file source>", "reason": "<concise rationale>"}'
            )
            max_tok = 6144
        fb_block = f"\nVerification feedback to fix:\n{feedback[:2400]}\n" if feedback else ""
        prompt = {
            "alias": "code",
            "role": "coder",
            "messages": [
                {"role": "system", "content": sys_prompt},
                {
                    "role": "user",
                    "content": (
                        f"Goal: {goal}\nCell: {cell_id}\nTarget file: {target_file}\n"
                        f"Contract: {json.dumps(contract_spec)}\n"
                        f"{fb_block}"
                        f"Existing content ({line_count} lines):\n```\n{context_snippet}\n```"
                    ),
                },
            ],
            "max_tokens": max_tok,
        }
        code_text = ""
        reason = f"Implements contract for {cell_id}"
        try:
            parsed = await call_with_schema(
                self.execute_call,
                prompt,
                CoderPatchSchema,
                max_repairs=1,
            )
            code_text = parsed.code
            if parsed.reason:
                reason = parsed.reason
        except Exception:
            res = await self.execute_call(prompt)
            raw = str(res.get("content", ""))
            code_text = raw.strip()
            if code_text.startswith("```"):
                code_text = re.sub(r"^```[a-zA-Z0-9_-]*\s*\n?", "", code_text)
                code_text = re.sub(r"\n?```\s*$", "", code_text).strip()

        if code_text.strip().startswith("```"):
            code_text = re.sub(r"^```[a-zA-Z0-9_-]*\s*\n?", "", code_text.strip())
            code_text = re.sub(r"\n?```\s*$", "", code_text).strip()

        if use_patch_blocks and "<<<SEARCH" in code_text:
            patched = _apply_search_replace(existing_code, code_text)
            if patched:
                code_text = patched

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
            tokens=self.tokens_out,
        )
        self.bus.publish(msg)
        return proposal
