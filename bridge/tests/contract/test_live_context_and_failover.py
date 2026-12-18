import pytest
from deskmates_bridge.gateway.clock import RealClock
from deskmates_bridge.gateway.lane import LaneConfig
from deskmates_bridge.gateway.router import Gateway, ModelRouter, ModelSpec, Upstream, UpstreamError, UpstreamResponse
from deskmates_bridge.office.runner import OfficeRunner
from deskmates_bridge.swarm.controller import SwarmController
from deskmates_bridge.swarm.store.repo import SwarmRepository


class FailingThenPassingUpstream(Upstream):
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def send(self, model: ModelSpec, request: dict) -> UpstreamResponse:
        self.calls.append(model.id)
        if model.provider == "groq":
            raise UpstreamError("auth", status=401, msg="bad key")
        prompt_text = " ".join(str(m.get("content", "")) for m in request.get("messages", []))
        if "Respond as JSON" in prompt_text or "Break down" in prompt_text:
            return UpstreamResponse(
                content='{"tasks":[{"id":"T1","title":"Build","owner":"backend"},{"id":"T2","title":"Test","owner":"qa"}]}',
                tokens_in=80,
                tokens_out=40,
                raw={"model": model.id},
            )
        if "Write a concise" in prompt_text:
            return UpstreamResponse(
                content="=== FILE: tests/test_app.py ===\nfrom app import add\ndef test_add():\n    assert add(2, 3) == 5\n=== END FILE ===\n",
                tokens_in=120,
                tokens_out=60,
                raw={"model": model.id},
            )
        if "Automated syntax & pytest results" in prompt_text:
            return UpstreamResponse(content="VERDICT: PASS\nAll checks passed.", tokens_in=100, tokens_out=20, raw={"model": model.id})
        if "Principal Critic" in prompt_text or "Files on disk" in prompt_text:
            return UpstreamResponse(content="CRITIQUE: PASS\nSolid implementation.", tokens_in=100, tokens_out=20, raw={"model": model.id})
        return UpstreamResponse(
            content="=== FILE: app.py ===\ndef add(a: int, b: int) -> int:\n    return a + b\n=== END FILE ===\n=== FILE: requirements.txt ===\npytest\n=== END FILE ===\n",
            tokens_in=110,
            tokens_out=70,
            raw={"model": model.id},
        )


@pytest.mark.asyncio
async def test_gateway_emits_llm_call_failed_and_office_streams_live_agent_metrics(tmp_path):
    events: list[tuple[str, dict]] = []
    router = ModelRouter(
        models=[
            ModelSpec(id="groq/openai/gpt-oss-120b", provider="groq", context=8000, upstream_id="openai/gpt-oss-120b"),
            ModelSpec(id="nvidia/qwen/qwen4-35b-a3b", provider="nvidia", context=32000, upstream_id="qwen/qwen4-35b-a3b"),
        ],
        aliases={
            "manager": ["groq/openai/gpt-oss-120b", "nvidia/qwen/qwen4-35b-a3b"],
            "code": ["groq/openai/gpt-oss-120b", "nvidia/qwen/qwen4-35b-a3b"],
            "qa": ["groq/openai/gpt-oss-120b", "nvidia/qwen/qwen4-35b-a3b"],
        },
    )
    gw = Gateway(
        router=router,
        lanes={
            "groq": LaneConfig(name="groq", rpm=600, tpm=80000, concurrency=2),
            "nvidia": LaneConfig(name="nvidia", rpm=600, concurrency=2),
        },
        upstream=FailingThenPassingUpstream(),
        clock=RealClock(),
        on_event=lambda ev, pl: events.append((ev, pl)),
        semantic_cache=None,
        edge_fallback_model=None,
    )

    runner = OfficeRunner(
        run_id="run_metrics_live",
        goal="Build an add(a, b) Python helper with pytest tests",
        gateway=gw,
        emit=lambda rid, ev, pl, **kw: events.append((ev, pl)),
        preferred_model="groq/openai/gpt-oss-120b",
        max_rework=1,
    )
    runner.output_dir = tmp_path / "out"
    res = await runner.run()
    assert res["state"] == "DONE"

    # Gateway emitted explicit llm.call_failed when Groq failed before failing over to NVIDIA
    failed_evs = [pl for ev, pl in events if ev == "llm.call_failed"]
    assert failed_evs and failed_evs[0]["model"] == "groq/openai/gpt-oss-120b"
    assert failed_evs[0]["kind"] == "auth"

    # Clear dead provider recovers Groq cleanly on key refresh
    assert "groq" in gw.dead_providers
    gw.clear_dead_provider("groq")
    assert "groq" not in gw.dead_providers

    # Agent metrics progressed dynamically (>0 context_tokens, <100 energy, real context_max 8000)
    m0_metrics = [pl for ev, pl in events if ev == "agent.metrics" and pl.get("agent_id") == "M0"]
    assert any(m["context_max"] == 8000 and m["context_tokens"] > 0 and m["energy"] < 100 for m in m0_metrics)
    worker_metrics = [pl for ev, pl in events if ev == "agent.metrics" and pl.get("agent_id") == "W_backend_0"]
    assert any(m["context_tokens"] > 0 and m["energy"] < 100 for m in worker_metrics)


@pytest.mark.asyncio
async def test_swarm_result_final_contains_report_markdown(tmp_path):
    events: list[tuple[str, dict]] = []
    repo = SwarmRepository(tmp_path / "swarm.db")

    async def fake_caller(req: dict, **_kw):
        sys_txt = " ".join(str(m.get("content", "")) for m in req.get("messages", []))
        if "Pre-mortem" in sys_txt or "failure" in sys_txt.lower():
            return UpstreamResponse(content='{"risks":[{"title":"Latency","category":"ops","severity":"high","mitigation":"Cache"}]}', tokens_in=30, tokens_out=25)
        if "Propose an independent" in sys_txt:
            return UpstreamResponse(content='{"title":"Edge cache","approach":"Add bounded LRU","assumptions":["read heavy"],"risks":["staleness"],"confidence":0.8}', tokens_in=40, tokens_out=30)
        if "critique" in sys_txt.lower():
            return UpstreamResponse(content='{"severity":"low","objection":"Monitor hit rate","falsifier":"miss>30%"}', tokens_in=35, tokens_out=20)
        if "Vote" in sys_txt or "rank" in sys_txt.lower():
            return UpstreamResponse(content='{"ranking":["cluster_1"],"confidence":0.9,"rationale":"Best fit"}', tokens_in=25, tokens_out=15)
        return UpstreamResponse(content='{"summary":"Use bounded LRU with TTL eviction.","resolved_objection_ids":[],"target_files":[]}', tokens_in=40, tokens_out=30)

    ctrl = SwarmController(
        run_id="swarm_md_check",
        n=5,
        task_kind="deliberative",
        root_path=str(tmp_path),
        repo=repo,
        on_event=lambda ev, pl: events.append((ev, pl)),
        llm_caller=fake_caller,
        interactive=False,
        auto_approve_plans=True,
    )
    ctrl.initialize("How to cut cache tail latency?")
    await ctrl.run_deliberation("How to cut cache tail latency?")

    finals = [pl for ev, pl in events if ev == "result.final"]
    assert len(finals) == 1
    assert isinstance(finals[0].get("report_markdown"), str) and "Swarm Deliberation Report" in finals[0]["report_markdown"]
