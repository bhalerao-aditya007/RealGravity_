import json
import sys
from pathlib import Path
import pytest

from deskmates_bridge.cli import main as cli_main, run_pr_gate
from deskmates_bridge.swarm.assurance import (
    AssuranceCaseBuilder,
    AttestationChain,
    generate_ed25519_keypair,
    verify_assurance_bundle,
)
from deskmates_bridge.swarm.controller import SwarmController
from deskmates_bridge.swarm.scheduler.planner_capacity import CapacityBucket, CapacityMap
from deskmates_bridge.swarm.store.repo import SwarmRepository


def _fast_capacity() -> CapacityMap:
    cmap = CapacityMap()
    for p in ("groq", "nvidia", "openrouter", "go"):
        cmap.add_bucket(CapacityBucket(provider=p, model=f"{p}/fast", quota_group=f"{p}:free", rpm=600, tpm=500000))
    return cmap


async def _assurance_mock_caller(req: dict, **kwargs):
    msgs = " ".join(str(m.get("content", "")) for m in req.get("messages", []))
    role = str(req.get("role", ""))
    agent_id = str(req.get("agent_id", "seat"))
    if role == "critic":
        return {"content": json.dumps({"objection": f"Check {agent_id}", "severity": "medium", "evidence": "Test"}), "tokens_in": 15, "tokens_out": 10}
    if role == "judge":
        return {"content": json.dumps({"ranking": ["cluster_1"], "confidence": 0.9}), "tokens_in": 15, "tokens_out": 10}
    if role == "synthesizer":
        return {"content": json.dumps({"summary": "Clean synthesis", "resolved_objection_ids": [], "target_files": ["mod.py"]}), "tokens_in": 15, "tokens_out": 15}
    if role == "coder":
        return {"content": json.dumps({"code": "def inc(x: int) -> int:\n    return x + 1\n", "reason": "Implements inc"}), "tokens_in": 20, "tokens_out": 20}
    if role == "tester":
        return {"content": json.dumps({"tests": ["def test_inc():\n    assert inc(2) == 3\n"]}), "tokens_in": 20, "tokens_out": 20}
    if "blind independent proposal" in msgs.lower():
        return {"content": json.dumps({"title": f"Prop {agent_id}", "approach": f"Approach {agent_id}", "assumptions": ["Typed"], "risks": [], "confidence": 0.85}), "tokens_in": 15, "tokens_out": 15}
    if "pre-mortem" in msgs.lower() or "premortem" in msgs.lower() or "what went wrong" in msgs.lower() or "failure" in msgs.lower():
        return {"content": json.dumps({"reason": f"Risk {agent_id}", "severity": "high", "likelihood": 0.6, "detectability": 0.5}), "tokens_in": 15, "tokens_out": 15}
    return {"content": "{}", "tokens_in": 10, "tokens_out": 10}


def test_assurance_ed25519_and_1_byte_tamper_detection():
    priv, pub = generate_ed25519_keypair()
    chain = AttestationChain("run_tamper", priv, pub)
    chain.append_step("seat_1", "qwen", "prompt1", "in1", "out1")
    chain.append_step("coder_1", "gpt-oss", "prompt2", "in2", "out2")

    report = {
        "winning_cluster": "cluster_1",
        "synthesis": {"unresolved_high_count": 0, "dissent_record": {"unresolved_objections": []}},
        "cell_patches": {
            "c_1": {"cand_id": "cand_c_1_1", "verified": True, "l0": True, "l1": True, "l2": True, "mutation_score": 1.0, "score": 0.95},
        },
    }
    bundle = AssuranceCaseBuilder.build_and_sign(
        run_id="run_tamper",
        goal="Verify arithmetic helper",
        report=report,
        premortem_risks=["Overflow edge case"],
        attestation_chain=chain,
        private_key_b64=priv,
        public_key_b64=pub,
    )
    assert bundle.passed is True
    ok, errs = verify_assurance_bundle(bundle.case_json, bundle.signature_b64, bundle.public_key_b64, bundle.attestations)
    assert ok is True and errs == []

    # 1-byte tamper in case_json must FAIL verification
    tampered_json = bundle.case_json.replace('"verdict":"PASS"', '"verdict":"FAIL"')
    ok_t, errs_t = verify_assurance_bundle(tampered_json, bundle.signature_b64, bundle.public_key_b64, bundle.attestations)
    assert ok_t is False and len(errs_t) >= 1

    # Tamper in middle attestation output hash must break hash chain
    tampered_atts = [dict(a) for a in bundle.attestations]
    tampered_atts[0]["outputs_hash"] = "f" * 64
    ok_a, errs_a = verify_assurance_bundle(bundle.case_json, bundle.signature_b64, bundle.public_key_b64, tampered_atts)
    assert ok_a is False and len(errs_a) >= 1


@pytest.mark.asyncio
async def test_controller_saves_verified_assurance_and_cli_verifies(tmp_path):
    (tmp_path / "mod.py").write_text("def inc(x: int) -> int:\n    return x\n", encoding="utf-8")
    db_file = tmp_path / "rg_test.db"
    repo = SwarmRepository(db_file)
    events_log = []
    ctrl = SwarmController(
        run_id="run_cli_verify",
        n=4,
        task_kind="build",
        root_path=str(tmp_path),
        repo=repo,
        capacity_map=_fast_capacity(),
        llm_caller=_assurance_mock_caller,
        on_event=lambda ev, p: events_log.append((ev, p)),
    )
    rep = await ctrl.run_deliberation("Implement inc(x)")
    assert rep["assurance_verdict"] == "PASS", f"defeaters={rep.get('assurance_defeaters')} cells={rep.get('verified_cells')}/{rep.get('total_cells')}"
    assert any(ev == "assurance.case_ready" for ev, _ in events_log)

    rc = cli_main(["verify", "--db", str(db_file), "--run-id", "run_cli_verify", "--strict"])
    assert rc == 0


def test_pr_gate_passes_clean_diff_and_blocks_defective_diff(tmp_path):
    (tmp_path / "app.py").write_text("def greet(name: str) -> str:\n    return f'hi {name}'\n", encoding="utf-8")
    clean_diff = (
        "--- a/app.py\n+++ b/app.py\n@@ -1,2 +1,2 @@\n def greet(name: str) -> str:\n-    return name\n+    return f'hi {name}'\n"
    )
    out_j = tmp_path / "clean_assurance.json"
    out_m = tmp_path / "clean_assurance.md"
    rc_ok = run_pr_gate(clean_diff, tmp_path, out_j, out_m, run_id="pr-clean")
    assert rc_ok == 0
    assert out_j.is_file() and out_m.is_file()
    assert cli_main(["verify", "--bundle", str(out_j), "--strict"]) == 0

    # Inject unsafe eval() defect -> MUST block PR Gate (rc == 1) while still signing authentic failure report
    bad_diff = (
        "--- a/app.py\n+++ b/app.py\n@@ -1,2 +1,2 @@\n def run_expr(s: str):\n+    return eval(s)\n"
    )
    (tmp_path / "app.py").write_text("def run_expr(s: str):\n    return eval(s)\n", encoding="utf-8")
    bad_j = tmp_path / "bad_assurance.json"
    bad_m = tmp_path / "bad_assurance.md"
    rc_bad = run_pr_gate(bad_diff, tmp_path, bad_j, bad_m, run_id="pr-bad")
    assert rc_bad == 1
    assert "eval()" in bad_m.read_text(encoding="utf-8")
    # Authenticity verifies (rc 0 without --strict), strict fails (rc 1)
    assert cli_main(["verify", "--bundle", str(bad_j)]) == 0
    assert cli_main(["verify", "--bundle", str(bad_j), "--strict"]) == 1


def test_pr_gate_distinguishes_sandbox_exec_text_from_executable_calls(tmp_path):
    source = 'SANDBOX_SCRIPT = "exec(compile(candidate, \\"candidate.py\\", \\"exec\\"))"\n'
    (tmp_path / "runner.py").write_text(source, encoding="utf-8")
    sandbox_diff = (
        "--- a/runner.py\n+++ b/runner.py\n@@ -0,0 +1 @@\n"
        f"+{source}"
    )
    sandbox_md = tmp_path / "sandbox_assurance.md"
    assert run_pr_gate(
        sandbox_diff,
        tmp_path,
        tmp_path / "sandbox_assurance.json",
        sandbox_md,
    ) == 0

    direct_exec = "exec('candidate code')\n"
    (tmp_path / "runner.py").write_text(direct_exec, encoding="utf-8")
    unsafe_diff = (
        "--- a/runner.py\n+++ b/runner.py\n@@ -0,0 +1 @@\n"
        f"+{direct_exec}"
    )
    unsafe_md = tmp_path / "unsafe_assurance.md"
    assert run_pr_gate(
        unsafe_diff,
        tmp_path,
        tmp_path / "unsafe_assurance.json",
        unsafe_md,
    ) == 1
    assert "Unsafe dynamic exec()" in unsafe_md.read_text(encoding="utf-8")


def test_pr_gate_checks_full_jsx_source_instead_of_added_hunk(tmp_path):
    source = "export function App() {\n  return (\n    <div>{1}</div>\n  );\n}\n"
    (tmp_path / "App.tsx").write_text(source, encoding="utf-8")
    diff = (
        "--- a/App.tsx\n+++ b/App.tsx\n@@ -1,5 +1,5 @@\n"
        " export function App() {\n"
        "-  return null;\n"
        "+  return (\n"
        "+    <div>{1}</div>\n"
        "   );\n"
        " }\n"
    )
    out_md = tmp_path / "jsx_assurance.md"
    assert run_pr_gate(
        diff,
        tmp_path,
        tmp_path / "jsx_assurance.json",
        out_md,
    ) == 0
    assert "Unbalanced braces/brackets/parens" not in out_md.read_text(encoding="utf-8")


def test_pr_gate_cli_accepts_test_command_options(tmp_path):
    diff = tmp_path / "pr.diff"
    diff.write_text(
        "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-def greet(): pass\n+def greet(): return 'hi'\n",
        encoding="utf-8",
    )
    out_json = tmp_path / "assurance.json"
    out_md = tmp_path / "assurance.md"

    rc = cli_main([
        "pr-gate",
        "--diff", str(diff),
        "--repo-root", str(tmp_path),
        "--out", str(out_json),
        "--md", str(out_md),
        "--test-cmd", sys.executable, "-m", "pytest", "--version", "-q",
    ])

    assert rc == 0
    assert out_json.is_file() and out_md.is_file()
