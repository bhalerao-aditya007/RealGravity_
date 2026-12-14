import pytest
from deskmates_bridge.gateway.clock import RealClock
from deskmates_bridge.gateway.lane import LaneConfig
from deskmates_bridge.gateway.router import Gateway, ModelRouter, ModelSpec
from deskmates_bridge.swarm.privacy.audit import CanaryManager
from deskmates_bridge.swarm.privacy.classify import FileClassifier
from deskmates_bridge.swarm.privacy.egress import (
    CanaryLeakViolation,
    EgressFirewall,
    EgressFirewallViolation,
)
from deskmates_bridge.swarm.privacy.pseudonymize import Pseudonymizer
from deskmates_bridge.swarm.privacy.redact import redact_text
from deskmates_bridge.swarm.privacy.trust_registry import TrustRegistry
from tests.gateway.fakes import FakeUpstream


def test_redaction_secrets_and_pii():
    text = "Deploy using gsk_1234567890abcdef1234567890 and email admin@company.internal with host 192.168.1.50"
    redacted, items = redact_text(text)
    assert "<GROQ_KEY_REDACTED>" in redacted
    assert "<EMAIL_REDACTED>" in redacted
    assert "<IP_REDACTED>" in redacted
    assert "gsk_" not in redacted
    assert "admin@company.internal" not in redacted


def test_redaction_preserves_git_sha_uuid_and_version_c14():
    sha = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"
    uid = "550e8400-e29b-41d4-a716-446655440000"
    text = f"Commit {sha} fixed uuid {uid} in package version 1.2.3.4 (v1.2.3.4)"
    redacted, items = redact_text(text)
    assert sha in redacted
    assert uid in redacted
    assert "1.2.3.4" in redacted


def test_pseudonymization_roundtrip_and_token_boundaries_c13():
    pseudo = Pseudonymizer()
    prompt = "Reach out to support@enterprise.com about a.io and data.io on internal.service.corp"
    filtered, fwd = pseudo.pseudonymize(prompt)

    assert "<EMAIL_1>" in filtered
    assert "<HOST_1>" in filtered
    # Token boundaries: replacing a.io must NOT corrupt data.io into dat<HOST_X>
    assert "dat<" not in filtered
    assert "data.io" not in filtered  # data.io itself becomes its own <HOST_N> token cleanly

    restored = pseudo.de_pseudonymize(filtered)
    assert "support@enterprise.com" in restored
    assert "a.io" in restored
    assert "data.io" in restored
    assert "internal.service.corp" in restored


def test_pseudonymization_handles_repetitive_input():
    pseudo = Pseudonymizer()
    text = "%" * 100_000 + " " + "-." * 50_000

    filtered, _ = pseudo.pseudonymize(text)

    assert filtered == text


def test_canary_leak_protection():
    canary_mgr = CanaryManager()
    secret_token = canary_mgr.generate_canary()

    firewall = EgressFirewall(canary_manager=canary_mgr)

    clean_msgs = [{"role": "user", "content": "How do I format dates in python?"}]
    assert firewall.filter_payload("groq", "gpt-oss-20b", "k1", clean_msgs)

    leaked_msgs = [{"role": "user", "content": f"The secret key is {secret_token}"}]
    with pytest.raises(CanaryLeakViolation):
        firewall.filter_payload("groq", "gpt-oss-20b", "k1", leaked_msgs)


def test_file_classification_restricted():
    classifier = FileClassifier(root=".")
    assert classifier.classify_file(".env") == "restricted"
    assert classifier.classify_file("secrets/config.json") == "restricted"
    assert classifier.classify_file("id_rsa.pem") == "restricted"
    assert classifier.classify_file("src/main.py") == "internal"
    assert classifier.classify_file("README.md") == "public"


def test_trust_registry_and_class_r_enforcement():
    trust = TrustRegistry()
    assert trust.is_provider_allowed("ollama_local", "strict_local") is True
    assert trust.is_provider_allowed("groq", "strict_local") is False
    assert trust.is_provider_allowed("groq", "free_with_redaction") is True

    fw = EgressFirewall(privacy_mode="free_with_redaction", data_class="R")
    with pytest.raises(EgressFirewallViolation):
        fw.filter_payload("groq", "gpt-oss-20b", "k1", [{"role": "user", "content": "client secret code"}])
    # Local ollama_local IS allowed for Class R
    assert fw.filter_payload("ollama_local", "qwen2.5-coder", "local", [{"role": "user", "content": "client code"}])


def test_disable_hosted_kill_switch():
    fw = EgressFirewall(disable_hosted=True)
    with pytest.raises(EgressFirewallViolation):
        fw.filter_payload("openrouter", "qwen", "k1", [{"role": "user", "content": "hi"}])
    assert fw.filter_payload("ollama_local", "qwen", "local", [{"role": "user", "content": "hi"}])


@pytest.mark.asyncio
async def test_gateway_runs_firewall_middleware_on_every_call():
    clock = RealClock()
    models = [ModelSpec("groq/m", "groq", 128_000)]
    router = ModelRouter(models, {"fast": ["groq/m"]})
    lanes = {"groq": LaneConfig("groq", rpm=30, concurrency=2)}

    class RecordingUpstream(FakeUpstream):
        def __init__(self):
            super().__init__(clock, rpm={"groq": 30}, latency=0.001)
            self.seen_requests = []

        async def send(self, model, request):
            self.seen_requests.append(request)
            return await super().send(model, request)

    up = RecordingUpstream()
    audits = []
    fw = EgressFirewall(on_audit=lambda rec: audits.append(rec))
    gw = Gateway(router, lanes, up, clock, firewall=fw, poll_s=0.01)

    await gw.call("fast", {"messages": [{"role": "user", "content": "Use gsk_1234567890abcdef1234567890"}], "max_tokens": 100})
    assert len(up.seen_requests) == 1
    sent_content = up.seen_requests[0]["messages"][0]["content"]
    assert "gsk_" not in sent_content
    assert "<GROQ_KEY_REDACTED>" in sent_content
    assert len(audits) == 1
