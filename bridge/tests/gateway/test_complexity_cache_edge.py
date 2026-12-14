import asyncio
import json
import pytest

from deskmates_bridge.gateway.clock import FakeClock, RealClock
from deskmates_bridge.gateway.lane import LaneConfig
from deskmates_bridge.gateway.router import Gateway, ModelRouter, ModelSpec, UpstreamError
from deskmates_bridge.swarm.controller import SwarmController, classify_swarm_worthiness
from deskmates_bridge.swarm.store.repo import SwarmRepository
from tests.gateway.fakes import FakeUpstream


def test_complexity_router_scores_low_medium_high_and_scales_n(tmp_path):
    from deskmates_bridge.gateway.complexity import assess_complexity

    low = assess_complexity("Fix typo in README comment", task_kind="deliberative")
    assert low.tier == "low"
    assert low.recommended_n == 1
    assert low.recommended_alias == "fast"

    # Multi-file AST scope + security markers -> high complexity
    (tmp_path / "auth.py").write_text("import hashlib\ndef verify_jwt(tok):\n    return tok\n", encoding="utf-8")
    (tmp_path / "db.py").write_text("import sqlite3\ndef run_migration():\n    pass\n", encoding="utf-8")
    high = assess_complexity(
        "Refactor distributed auth JWT verification and database migration with concurrency locks",
        task_kind="build",
        root_path=tmp_path,
        target_files=["auth.py", "db.py"],
    )
    assert high.tier == "high"
    assert high.score >= 0.65
    assert high.recommended_n >= 4

    w = classify_swarm_worthiness("Fix typo in README", "deliberative")
    assert w["worthy"] is False and w["recommended_n"] == 1 and w["tier"] == "low"


@pytest.mark.asyncio
async def test_semantic_cache_hits_on_similar_prompt_and_isolates_partitions(tmp_path):
    from deskmates_bridge.gateway.cache import SemanticCache

    repo = SwarmRepository(tmp_path / "cache.db")
    cache = SemanticCache(repo=repo, similarity_threshold=0.95)

    clock = RealClock()
    models = [ModelSpec("groq/openai/gpt-oss-20b", "groq", 8000)]
    router = ModelRouter(models, {"fast": ["groq/openai/gpt-oss-20b"]})
    lanes = {"groq": LaneConfig("groq", rpm=60, concurrency=2)}
    up = FakeUpstream(clock, rpm={"groq": 60}, latency=0.01)
    events = []
    gw = Gateway(
        router,
        lanes,
        up,
        clock,
        semantic_cache=cache,
        on_event=lambda t, p: events.append((t, p)),
    )

    req1 = {"messages": [{"role": "user", "content": "Implement add(a, b) returning sum in Python"}], "max_tokens": 100, "temperature": 0.0}
    r1 = await gw.call("fast", req1, data_class="P")
    assert r1.content == "ok"
    assert len(up.calls) == 1

    # Semantically near-identical prompt under same partition -> cache HIT (0 upstream calls!)
    req2 = {"messages": [{"role": "user", "content": "implement add(a, b) returning sum in python."}], "max_tokens": 100, "temperature": 0.0}
    r2 = await gw.call("fast", req2, data_class="P")
    assert r2.content == "ok"
    assert len(up.calls) == 1
    assert gw.stats["cache_hits"] == 1

    # Different repo_state_hash -> cache MISS
    req3 = {"messages": [{"role": "user", "content": "implement add(a, b) returning sum in python."}], "max_tokens": 100, "temperature": 0.0, "repo_state_hash": "deadbeef"}
    await gw.call("fast", req3, data_class="P")
    assert len(up.calls) == 2

    # Different data_class ("R" vs "P") -> cache MISS (strict privacy isolation!)
    # Note: use ollama_local for Class R since groq is blocked for Class R
    models_r = [
        ModelSpec("groq/openai/gpt-oss-20b", "groq", 8000),
        ModelSpec("ollama_local/qwen2.5-coder:7b", "ollama_local", 32000),
    ]
    router_r = ModelRouter(models_r, {"fast": ["groq/openai/gpt-oss-20b", "ollama_local/qwen2.5-coder:7b"]})
    lanes_r = {
        "groq": LaneConfig("groq", rpm=60, concurrency=2),
        "ollama_local": LaneConfig("ollama_local", rpm=600, concurrency=1),
    }
    gw_r = Gateway(router_r, lanes_r, up, clock, semantic_cache=cache)
    await gw_r.call("fast", req1, data_class="R")
    assert len(up.calls) == 3
    assert up.calls[-1][1] == "ollama_local/qwen2.5-coder:7b"


@pytest.mark.asyncio
async def test_edge_fallback_triggers_when_all_hosted_models_fail():
    clock = FakeClock()
    models = [
        ModelSpec("groq/openai/gpt-oss-20b", "groq", 8000),
        ModelSpec("ollama_local/qwen2.5-coder:7b", "ollama_local", 32000),
    ]
    router = ModelRouter(models, {"fast": ["groq/openai/gpt-oss-20b"]})
    lanes = {
        "groq": LaneConfig("groq", rpm=60, concurrency=2),
        "ollama_local": LaneConfig("ollama_local", rpm=600, concurrency=1),
    }
    up = FakeUpstream(clock, latency=0.01)
    # Fail hosted model repeatedly (server 503)
    up.plan("groq/openai/gpt-oss-20b", UpstreamError("server", 503), UpstreamError("server", 503), UpstreamError("server", 503))

    gw = Gateway(
        router,
        lanes,
        up,
        clock,
        edge_fallback_model=ModelSpec("ollama_local/qwen2.5-coder:7b", "ollama_local", 32000),
    )
    t = asyncio.create_task(gw.call("fast", {"messages": [{"role": "user", "content": "hi"}], "max_tokens": 50}))
    await clock.advance(30.0)
    resp = await t
    assert resp.content == "ok"
    assert up.calls[-1][1] == "ollama_local/qwen2.5-coder:7b"
    assert gw.stats["edge_fallbacks"] == 1
