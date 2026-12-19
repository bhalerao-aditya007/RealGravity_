"""Coder Agent: Generates real candidate code & unified diffs via LLM (H2 fix).

Uses raw fenced code / SEARCH-REPLACE blocks by default to eliminate JSON string
escaping corruption on multi-line code and regexes, with JSON fallback for compatibility.
"""
from __future__ import annotations
import difflib
import json
import re
from typing import Any, Dict, List, Optional, Tuple
from .base import BaseAgent
from ..bus import SwarmMessage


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


def extract_patch_from_response(
    raw: str,
    existing_code: str = "",
    *,
    use_patch_blocks: bool = False,
) -> Tuple[str, str]:
    """
    Parse Coder output preferring raw fenced SEARCH/REPLACE or fenced source code,
    falling back to JSON `{"code": ..., "reason": ...}` when emitted.
    Returns `(code_text, reason)`.
    """
    text = (raw or "").strip()
    reason = ""
    if not text:
        return "", ""

    m_reason = re.search(r"^\s*REASON:\s*(.+)$", text, re.MULTILINE | re.IGNORECASE)
    if m_reason:
        reason = m_reason.group(1).strip()[:240]

    # 1. Explicit SEARCH/REPLACE blocks (works even if wrapped inside a fence).
    if "<<<SEARCH" in text and ">>>REPLACE" in text:
        patched = _apply_search_replace(existing_code, text)
        if patched:
            return patched, reason

    # 2. Raw fenced code block (avoids JSON double-escaping).
    fence_match = re.search(r"```[a-zA-Z0-9_-]*\r?\n(.*?)```", text, re.DOTALL)
    if fence_match and not text.lstrip().startswith("{"):
        body = fence_match.group(1).strip("\n")
        if "<<<SEARCH" in body and ">>>REPLACE" in body:
            patched = _apply_search_replace(existing_code, body)
            if patched:
                return patched, reason
        return body, reason

    # 3. Backward-compatible JSON `{"code": "...", "reason": "..."}` fallback.
    candidate_json = text
    if candidate_json.startswith("```"):
        candidate_json = re.sub(r"^```[a-zA-Z0-9_-]*\s*\n?", "", candidate_json)
        candidate_json = re.sub(r"\n?```\s*$", "", candidate_json).strip()
    if "{" in candidate_json and "}" in candidate_json:
        obj = None
        try:
            parsed = json.loads(candidate_json)
            if isinstance(parsed, dict):
                obj = parsed
        except Exception:
            m_obj = re.search(r"\{.*\}", candidate_json, re.DOTALL)
            if m_obj:
                try:
                    parsed = json.loads(m_obj.group(0))
                    if isinstance(parsed, dict):
                        obj = parsed
                except Exception:
                    obj = None
        if obj and isinstance(obj.get("code"), str):
            code_val = obj["code"].strip()
            if code_val.startswith("```"):
                code_val = re.sub(r"^```[a-zA-Z0-9_-]*\s*\n?", "", code_val)
                code_val = re.sub(r"\n?```\s*$", "", code_val).strip()
            if use_patch_blocks and "<<<SEARCH" in code_val:
                patched = _apply_search_replace(existing_code, code_val)
                if patched:
                    code_val = patched
            r_val = str(obj.get("reason") or reason).strip()[:240]
            return code_val, r_val

    # 4. Bare code fallback.
    if fence_match:
        return fence_match.group(1).strip("\n"), reason
    return text, reason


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
        execution_brief: str = "",
        temperature: Optional[float] = None,
    ) -> Dict[str, Any]:
        target_file = files[0] if files else "solution.py"
        line_count = len(existing_code.splitlines())
        use_patch_blocks = line_count > 300
        # Avoid silent truncation (P0-1): send full file up to max_context_chars.
        context_snippet = existing_code if len(existing_code) <= max_context_chars else existing_code[:max_context_chars]
        lang = "python" if target_file.endswith(".py") else ("typescript" if target_file.endswith((".ts", ".tsx")) else "")
        if use_patch_blocks:
            sys_prompt = (
                "ROLE: coder in a verified-patch swarm. Edit ONLY the target file. "
                "This file exceeds 300 lines; emit targeted edits directly (NO JSON wrapping!) using:\n"
                "REASON: <concise 1-line rationale>\n"
                "<<<SEARCH\n<exact existing lines>\n===\n<replacement lines>\n>>>REPLACE"
            )
            max_tok = 6144
        else:
            sys_prompt = (
                "ROLE: coder in a verified-patch swarm. Edit ONLY the target file. "
                "Output a 1-line `REASON: ...` followed by ONE raw fenced code block containing the COMPLETE updated file. "
                "Do NOT wrap source code inside JSON strings.\n"
                f"Format:\nREASON: <concise rationale>\n```{lang}\n<full updated file source>\n```"
            )
            max_tok = 6144

        brief_text = (execution_brief or str((contract_spec or {}).get("execution_brief") or "")).strip()
        brief_block = f"\nDeliberation Execution Brief (MUST satisfy):\n{brief_text[:2400]}\n" if brief_text else ""
        fb_block = f"\nVerification feedback to fix:\n{feedback[:2400]}\n" if feedback else ""
        # Avoid echoing huge execution_brief twice inside Contract JSON.
        compact_contract = {
            k: v for k, v in (contract_spec or {}).items()
            if k not in ("execution_brief", "critiques")
        }
        prompt = {
            "alias": "code",
            "role": "coder",
            "messages": [
                {"role": "system", "content": sys_prompt},
                {
                    "role": "user",
                    "content": (
                        f"Goal: {goal}\nCell: {cell_id}\nTarget file: {target_file}\n"
                        f"Contract: {json.dumps(compact_contract)}\n"
                        f"{brief_block}"
                        f"{fb_block}"
                        f"Existing content ({line_count} lines):\n```{lang}\n{context_snippet}\n```"
                    ),
                },
            ],
            "max_tokens": max_tok,
        }
        if temperature is not None:
            prompt["temperature"] = float(temperature)

        res = await self.execute_call(prompt)
        raw = str(res.get("content", "") if isinstance(res, dict) else res or "")
        code_text, parsed_reason = extract_patch_from_response(
            raw,
            existing_code,
            use_patch_blocks=use_patch_blocks,
        )
        # Single retry if response came back completely empty.
        if not code_text.strip():
            res2 = await self.execute_call(prompt)
            raw2 = str(res2.get("content", "") if isinstance(res2, dict) else res2 or "")
            code_text, parsed_reason = extract_patch_from_response(
                raw2,
                existing_code,
                use_patch_blocks=use_patch_blocks,
            )
        reason = parsed_reason or f"Implements contract for {cell_id}"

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
            "linked_check": (contract_spec or {}).get("acceptance_tests", ["test_default"])[0],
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
