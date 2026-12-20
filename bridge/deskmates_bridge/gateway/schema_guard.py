"""
Structured Schema & Grammar Guard (B6 / #4):
- Attaches OpenAI-compatible `response_format: {type: "json_schema", ...}`
- Generates compact GBNF grammars for local llama.cpp/Ollama endpoints
- Validates responses against strict Pydantic models with 1-shot schema-repair retry
"""
from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Callable, Dict, List, Optional, Tuple, Type, TypeVar
from pydantic import BaseModel, Field, ValidationError

TModel = TypeVar("TModel", bound=BaseModel)


class CoderPatchSchema(BaseModel):
    code: str = Field(min_length=1)
    reason: str = ""


class TesterTestsSchema(BaseModel):
    tests: List[str] = Field(default_factory=list)


class SynthesisSchema(BaseModel):
    summary: str = ""
    resolved_objection_ids: List[str] = Field(default_factory=list)
    target_files: List[str] = Field(default_factory=list)


class OfficePlanTaskSchema(BaseModel):
    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    owner: str = "backend"
    depends_on: List[str] = Field(default_factory=list)
    files: List[str] = Field(default_factory=list)


class OfficePlanSchema(BaseModel):
    tasks: List[OfficePlanTaskSchema] = Field(min_length=1)


class OfficeFilePatchSchema(BaseModel):
    filename: str = Field(min_length=1)
    code: str = Field(min_length=1)
    summary: str = ""


def extract_json_object(raw: str) -> Optional[Dict[str, Any]]:
    """Parse a JSON object from raw text, tolerating fenced markdown code blocks."""
    text = (raw or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z0-9_-]*\s*\n?", "", text)
        text = re.sub(r"\n?```\s*$", "", text).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    decoder = json.JSONDecoder()
    for idx, ch in enumerate(text):
        if ch != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(text[idx:])
            if isinstance(obj, dict):
                return obj
        except Exception:
            continue
    return None


def _strictify_json_schema(node: Any) -> Any:
    """Recursively add `additionalProperties: false` and full `required` lists for strict OpenAI/Groq JSON schemas."""
    if isinstance(node, dict):
        out = {k: _strictify_json_schema(v) for k, v in node.items()}
        if out.get("type") == "object" or "properties" in out:
            out["additionalProperties"] = False
            props = out.get("properties")
            if isinstance(props, dict) and props:
                out["required"] = list(props.keys())
        return out
    if isinstance(node, list):
        return [_strictify_json_schema(item) for item in node]
    return node


def pydantic_to_openai_response_format(
    model_cls: Type[BaseModel],
    name: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "type": "json_schema",
        "json_schema": {
            "name": name or model_cls.__name__,
            "strict": True,
            "schema": _strictify_json_schema(model_cls.model_json_schema()),
        },
    }


def json_schema_to_gbnf(model_cls: Type[BaseModel]) -> str:
    """Generate a compact GBNF grammar constraining local llama.cpp/Ollama output to the JSON object keys."""
    schema = model_cls.model_json_schema()
    props = schema.get("properties", {})
    required = list(schema.get("required") or props.keys())

    rules: List[str] = [
        'ws ::= [ \\t\\n\\r]*',
        'string ::= "\\"" ([^"\\\\\\x00-\\x1f] | "\\\\" ["\\\\/bfnrt] | "\\\\u" [0-9a-fA-F]{4})* "\\"" ws',
        'number ::= ("-"? ([0-9] | [1-9] [0-9]*)) ("." [0-9]+)? ([eE] [-+]? [0-9]+)? ws',
        'boolean ::= ("true" | "false") ws',
        'null ::= "null" ws',
        'value ::= string | number | boolean | null | array | object',
        'array ::= "[" ws (value ("," ws value)*)? "]" ws',
        'object ::= "{" ws (string ":" ws value ("," ws string ":" ws value)*)? "}" ws',
    ]

    def _rule_for_prop(p_schema: Dict[str, Any]) -> str:
        t = p_schema.get("type")
        if t == "string":
            return "string"
        if t in ("number", "integer"):
            return "number"
        if t == "boolean":
            return "boolean"
        if t == "array":
            return "array"
        if t == "object":
            return "object"
        return "value"

    if not props:
        rules.insert(0, "root ::= object")
        return "\n".join(rules)

    ordered_keys = list(required) + [k for k in props if k not in required]
    pair_exprs: List[str] = []
    for k in ordered_keys:
        p_schema = props.get(k, {})
        val_rule = _rule_for_prop(p_schema)
        pair_exprs.append(f'"\\"{k}\\"" ws ":" ws {val_rule}')

    root_body = ' "," ws '.join(pair_exprs)
    rules.insert(0, f'root ::= "{{" ws {root_body} "}}" ws')
    return "\n".join(rules)


async def call_with_schema(
    caller: Callable[..., Any],
    req: Dict[str, Any],
    schema_model: Type[TModel],
    *,
    max_repairs: int = 1,
    attach_response_format: bool = True,
    attach_gbnf: bool = False,
    caller_kwargs: Optional[Dict[str, Any]] = None,
) -> TModel:
    """
    Invoke `caller(req, **caller_kwargs)` with structured schema enforcement and
    up to `max_repairs` schema-repair retries on malformed JSON or Pydantic ValidationError.
    """
    kwargs = dict(caller_kwargs or {})
    cur_req = dict(req)
    cur_req["messages"] = list(req.get("messages", []))
    if attach_response_format and "response_format" not in cur_req:
        cur_req["response_format"] = pydantic_to_openai_response_format(schema_model)
    if attach_gbnf and "grammar" not in cur_req:
        cur_req["grammar"] = json_schema_to_gbnf(schema_model)

    last_err = "No valid JSON returned"
    last_raw = ""
    for attempt in range(max_repairs + 1):
        res = caller(cur_req, **kwargs)
        if asyncio.iscoroutine(res):
            res = await res
        raw = res.content if hasattr(res, "content") else str((res or {}).get("content", ""))
        last_raw = raw
        obj = extract_json_object(raw)
        if obj is not None:
            try:
                return schema_model.model_validate(obj)
            except ValidationError as exc:
                last_err = str(exc)[:300]
        else:
            last_err = "Response did not contain a valid JSON object"

        if attempt < max_repairs:
            schema_str = json.dumps(schema_model.model_json_schema(), separators=(",", ":"))[:900]
            cur_req = dict(cur_req)
            cur_req["messages"] = list(cur_req["messages"]) + [
                {"role": "assistant", "content": last_raw[:500]},
                {
                    "role": "user",
                    "content": (
                        f"Schema validation failed: {last_err}. "
                        f"Respond ONLY with a valid JSON object matching schema: {schema_str}"
                    ),
                },
            ]

    raise ValueError(f"Schema validation failed after {max_repairs + 1} attempts: {last_err}")
