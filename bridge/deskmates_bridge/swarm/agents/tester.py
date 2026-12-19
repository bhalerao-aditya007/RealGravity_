"""Tester Agent: Authors real adversarial acceptance tests via LLM using AST API skeletons (H3 fix)."""
from __future__ import annotations
import ast
import json
import re
from typing import Any, Dict, List
from .base import BaseAgent
from ..bus import SwarmMessage
from ...gateway.schema_guard import TesterTestsSchema, call_with_schema


def extract_ast_skeleton(source_code: str, max_chars: int = 3500) -> str:
    """Extract classes, method signatures, and top-level function signatures via AST."""
    src = (source_code or "").strip()
    if not src:
        return ""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return src[:max_chars]

    lines: List[str] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            bases = [ast.unparse(b) for b in node.bases] if node.bases else []
            hdr = f"class {node.name}({', '.join(bases)}):" if bases else f"class {node.name}:"
            lines.append(hdr)
            doc = ast.get_docstring(node)
            if doc:
                lines.append(f'    """{doc.splitlines()[0][:120]}"""')
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    prefix = "async def" if isinstance(item, ast.AsyncFunctionDef) else "def"
                    args = ast.unparse(item.args)
                    ret = f" -> {ast.unparse(item.returns)}" if item.returns else ""
                    lines.append(f"    {prefix} {item.name}({args}){ret}: ...")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
            args = ast.unparse(node.args)
            ret = f" -> {ast.unparse(node.returns)}" if node.returns else ""
            lines.append(f"{prefix} {node.name}({args}){ret}: ...")
        elif isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id.isupper():
                    lines.append(f"{tgt.id} = ...")
    return "\n".join(lines)[:max_chars]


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
        execution_brief: str = "",
        target_skeleton: str = "",
    ) -> List[str]:
        compact_contract = {
            k: v for k, v in (contract_spec or {}).items()
            if k not in ("execution_brief", "critiques")
        }
        ctx_parts = [f"Author adversarial acceptance tests for cell {cell_id}: {json.dumps(compact_contract)}"]
        if goal:
            ctx_parts.append(f"Goal:\n{goal[:3000]}")
        brief_text = (execution_brief or str((contract_spec or {}).get("execution_brief") or "")).strip()
        if brief_text:
            ctx_parts.append(f"Design invariants to explicitly test:\n{brief_text[:2000]}")
        skel = target_skeleton or (extract_ast_skeleton(existing_code) if existing_code else "")
        if skel:
            ctx_parts.append(f"Exact target module API skeleton (use these exact names & signatures):\n```python\n{skel}\n```")
        if existing_code:
            ctx_parts.append(f"Target module source:\n```python\n{existing_code[:6500]}\n```")

        count_hint = "2 short" if compact else "2-4 concise"
        # Primary path: raw fenced Python avoids JSON double-escaping corruption.
        py_prompt = {
            "alias": "qa",
            "role": "tester",
            "messages": [
                {
                    "role": "system",
                    "content": (
                        f"ROLE: adversarial tester. Output ONLY a single ```python code block containing "
                        f"{count_hint} syntactically valid pytest functions (def test_...():, <= 25 lines each). "
                        "Target real defects, concurrency/deadlock risks, boundary values, and risk invariants. "
                        "Use ONLY exact class/function names and signatures from the API skeleton. "
                        "Assume target module symbols are ALREADY imported in scope (never import target file by filename). "
                        "Never emit bare `assert True`."
                    ),
                },
                {"role": "user", "content": "\n\n".join(ctx_parts)},
            ],
            "max_tokens": 3072,
        }
        tests: List[str] = []
        try:
            raw_py = await self.execute_call(py_prompt)
            py_text = raw_py.get("content", "") if isinstance(raw_py, dict) else str(raw_py or "")
            tests = _extract_test_functions_from_python(str(py_text or ""))
        except Exception:
            tests = []

        # Fallback: structured JSON schema call (keeps backward compatibility with JSON-only models).
        if not tests:
            json_prompt = {
                "alias": "qa",
                "role": "tester",
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            f"ROLE: tester. Write {count_hint} syntactically valid pytest functions (<= 25 lines each) "
                            "using exact class/function names from the target API skeleton. "
                            "Assume target module symbols are ALREADY imported in scope. "
                            "Never emit bare `assert True`. "
                            'Respond ONLY as JSON: {"tests": ["def test_...():\\n    ..."]}'
                        ),
                    },
                    {"role": "user", "content": "\n\n".join(ctx_parts)},
                ],
                "max_tokens": 4096,
            }
            try:
                parsed = await call_with_schema(
                    self.execute_call,
                    json_prompt,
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
