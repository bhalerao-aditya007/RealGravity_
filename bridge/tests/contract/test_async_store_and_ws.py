import asyncio
import pytest
from fastapi.testclient import TestClient

from deskmates_bridge.main import app
from deskmates_bridge.swarm import api as swarm_api
from deskmates_bridge.swarm.store.repo import SwarmRepository


@pytest.mark.asyncio
async def test_repo_async_writer_queue_and_runtime_config_persistence(tmp_path):
    db_path = tmp_path / "async_store.db"
    repo = SwarmRepository(db_path)
    await repo.start_async_writer()

    # Enqueue writes off the event loop via async writer queue
    repo.enqueue_write(lambda: repo.create_run("run_q1", "swarm", 4, "free_with_redaction", str(tmp_path)))
    repo.enqueue_write(lambda: repo.save_runtime_config({"model_id": "groq/openai/gpt-oss-120b", "concurrency_limit": 6}))
    await repo.flush_async_writes()

    assert repo.get_run("run_q1") is not None
    loaded_cfg = repo.load_runtime_config()
    assert loaded_cfg["model_id"] == "groq/openai/gpt-oss-120b"
    assert loaded_cfg["concurrency_limit"] == 6

    await repo.stop_async_writer()

    # Restart simulation: new SwarmRepository instance reads persisted config & run
    repo2 = SwarmRepository(db_path)
    assert repo2.get_run("run_q1") is not None
    assert repo2.load_runtime_config()["concurrency_limit"] == 6


@pytest.mark.asyncio
async def test_ws_subscription_uses_bounded_queue_backpressure():
    # Verify WS_SUBSCRIPTIONS stores bounded queue subscribers rather than raw WebSockets
    class SlowDummyWS:
        def __init__(self):
            self.sent = []

        async def send_json(self, data):
            await asyncio.sleep(0.05)
            self.sent.append(data)

    ws = SlowDummyWS()
    sub = swarm_api.register_ws_subscriber("run_bp_test", ws, maxsize=2)
    try:
        for i in range(5):
            sub.offer({"seq": i + 1, "type": "log.line"})
        # Bounded queue never grows past maxsize and marks overflow for resync
        assert sub.queue.qsize() <= 2
        assert sub.dropped_count >= 1
    finally:
        swarm_api.unregister_ws_subscriber("run_bp_test", sub)
