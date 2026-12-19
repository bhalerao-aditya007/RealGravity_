import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from deskmates_bridge.evals.harness import StagedEvalHarness, discover_eval_tasks
from deskmates_bridge.main import app


def test_eval_task_corpus_has_at_least_20_tasks():
    tasks_dir = Path(__file__).resolve().parents[3] / "backend" / "evals" / "tasks"
    tasks = discover_eval_tasks(tasks_dir)
    assert len(tasks) >= 20


@pytest.mark.asyncio
async def test_arm_f_and_pareto_curve_generation(tmp_path):
    from deskmates_bridge.evals.harness import generate_pareto_report

    tasks_dir = Path(__file__).resolve().parents[3] / "backend" / "evals" / "tasks"

    async def fake_caller(req: dict, **kwargs):
        msgs = " ".join(str(m.get("content", "")) for m in req.get("messages", []))
        role = str(req.get("role", ""))
        if role in ("single_model", "agentless_repair", "adaptive_direct"):
            return {"content": json.dumps({"files": {"math_utils.py": "def add(a: int, b: int) -> int:\n    return a + b\n"}}), "tokens_in": 30, "tokens_out": 20}
        if role == "localizer":
            return {"content": json.dumps({"target_files": ["math_utils.py"]}), "tokens_in": 15, "tokens_out": 10}
        if role == "coder":
            return {"content": json.dumps({"code": "def add(a: int, b: int) -> int:\n    return a + b\n", "reason": "add"}), "tokens_in": 20, "tokens_out": 20}
        if role == "tester":
            return {"content": json.dumps({"tests": ["def test_add():\n    assert add(2, 3) == 5\n"]}), "tokens_in": 10, "tokens_out": 10}
        if role == "synthesizer":
            return {"content": json.dumps({"summary": "ok", "resolved_objection_ids": [], "target_files": ["math_utils.py"]}), "tokens_in": 10, "tokens_out": 10}
        if role == "judge":
            return {"content": json.dumps({"ranking": ["cluster_1"], "confidence": 0.9}), "tokens_in": 10, "tokens_out": 10}
        if "failure mode" in msgs.lower():
            return {"content": json.dumps({"reason": "Edge case", "severity": "medium", "likelihood": 0.5, "detectability": 0.5}), "tokens_in": 10, "tokens_out": 10}
        if "blind independent proposal" in msgs.lower():
            return {"content": json.dumps({"title": "Opt", "approach": "Simple add", "assumptions": [], "risks": [], "confidence": 0.8}), "tokens_in": 10, "tokens_out": 10}
        if "critiquing" in msgs.lower():
            return {"content": json.dumps({"objection": "None", "severity": "low"}), "tokens_in": 10, "tokens_out": 10}
        return {"content": "{}", "tokens_in": 5, "tokens_out": 5}

    harness = StagedEvalHarness(
        llm_caller=fake_caller,
        tasks_root=tasks_dir,
        checkpoint_path=tmp_path / "ckpt.json",
        max_total_calls=120,
        swarm_n=2,
    )
    report = await harness.run(arms=("A", "F"), task_limit=1)
    assert "F" in report.arms
    assert report.arms["F"].tasks_run == 1

    out_md = tmp_path / "pareto.md"
    out_svg = tmp_path / "pareto.svg"
    summary = generate_pareto_report(report, out_md=out_md, out_svg=out_svg)
    assert out_md.is_file() and out_svg.is_file()
    assert "<svg" in out_svg.read_text(encoding="utf-8")
    assert "Pareto" in out_md.read_text(encoding="utf-8")
    assert len(summary["frontier"]) >= 1


def test_finops_endpoint_and_otel_tracer(monkeypatch, make_auth_headers):
    from deskmates_bridge.observability import Tracer, get_finops_summary

    monkeypatch.setenv("BRIDGE_TOKEN", "finops-tok")
    tracer = Tracer(service_name="realgravity-test")
    with tracer.span("llm.call", attributes={"model": "groq/gpt-oss-20b"}) as sp:
        sp.set_attribute("tokens", 42)
    spans = tracer.recent_spans()
    assert len(spans) == 1 and spans[0]["name"] == "llm.call"

    client = TestClient(app)
    r = client.get("/api/finops", headers=make_auth_headers("admin", uid="finops-admin"))
    assert r.status_code == 200
    body = r.json()
    assert "cache_hits" in body and "tokens_saved" in body and "estimated_usd_saved" in body
