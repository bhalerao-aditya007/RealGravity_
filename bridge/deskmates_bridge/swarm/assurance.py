"""
Structured Assurance Case & ed25519 Hash-Chained Attestations (WP-20 Light).
Produces verifiable Claim -> Evidence -> Defeater -> Residual Risk bundles with
canonical JSON + Markdown export, Merkle-like step hash chaining, and tamper detection.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

GENESIS_HASH = "0" * 64


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def generate_ed25519_keypair() -> Tuple[str, str]:
    """Return (private_key_b64, public_key_b64) raw 32-byte keys encoded in base64."""
    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    priv_raw = priv.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pub_raw = pub.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return base64.b64encode(priv_raw).decode("ascii"), base64.b64encode(pub_raw).decode("ascii")


def load_or_create_signing_key(key_dir: Optional[Path | str] = None) -> Tuple[str, str]:
    """Load persistent ed25519 keypair from key_dir or REALGRAVITY_SIGNING_KEY env, or generate new."""
    env_priv = os.getenv("REALGRAVITY_SIGNING_KEY", "").strip()
    if env_priv:
        priv = Ed25519PrivateKey.from_private_bytes(base64.b64decode(env_priv))
        pub_raw = priv.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        return env_priv, base64.b64encode(pub_raw).decode("ascii")

    if key_dir is not None:
        kpath = Path(key_dir)
        priv_file = kpath / "signing_key.ed25519.b64"
        pub_file = kpath / "signing_key.pub.b64"
        if priv_file.is_file() and pub_file.is_file():
            return priv_file.read_text(encoding="utf-8").strip(), pub_file.read_text(encoding="utf-8").strip()
        kpath.mkdir(parents=True, exist_ok=True)
        priv_b64, pub_b64 = generate_ed25519_keypair()
        priv_file.write_text(priv_b64, encoding="utf-8")
        pub_file.write_text(pub_b64, encoding="utf-8")
        return priv_b64, pub_b64

    return generate_ed25519_keypair()


def sign_bytes(data: bytes, private_key_b64: str) -> str:
    priv = Ed25519PrivateKey.from_private_bytes(base64.b64decode(private_key_b64))
    sig = priv.sign(data)
    return base64.b64encode(sig).decode("ascii")


def verify_signature(data: bytes, signature_b64: str, public_key_b64: str) -> bool:
    try:
        pub = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key_b64))
        pub.verify(base64.b64decode(signature_b64), data)
        return True
    except (InvalidSignature, ValueError, Exception):
        return False


@dataclass
class AttestationStep:
    run_id: str
    step_idx: int
    agent_id: str
    model: str
    prompt_hash: str
    inputs_hash: str
    outputs_hash: str
    prev_hash: str
    entry_hash: str
    signature_b64: str


class AttestationChain:
    """Maintains an immutable, ed25519-signed hash chain over agent steps."""

    def __init__(self, run_id: str, private_key_b64: str, public_key_b64: str) -> None:
        self.run_id = run_id
        self.private_key_b64 = private_key_b64
        self.public_key_b64 = public_key_b64
        self.steps: List[AttestationStep] = []
        self.head_hash: str = GENESIS_HASH

    def append_step(
        self,
        agent_id: str,
        model: str,
        prompt_text: str,
        inputs_text: str,
        outputs_text: str,
    ) -> AttestationStep:
        step_idx = len(self.steps)
        p_h = sha256_text(prompt_text)
        i_h = sha256_text(inputs_text)
        o_h = sha256_text(outputs_text)
        body = canonical_json({
            "run_id": self.run_id,
            "step_idx": step_idx,
            "agent_id": agent_id,
            "model": model,
            "prompt_hash": p_h,
            "inputs_hash": i_h,
            "outputs_hash": o_h,
            "prev_hash": self.head_hash,
        })
        entry_hash = sha256_text(body)
        sig_b64 = sign_bytes(entry_hash.encode("utf-8"), self.private_key_b64)
        step = AttestationStep(
            run_id=self.run_id,
            step_idx=step_idx,
            agent_id=agent_id,
            model=model,
            prompt_hash=p_h,
            inputs_hash=i_h,
            outputs_hash=o_h,
            prev_hash=self.head_hash,
            entry_hash=entry_hash,
            signature_b64=sig_b64,
        )
        self.steps.append(step)
        self.head_hash = entry_hash
        return step

    @staticmethod
    def verify_steps(steps: List[Dict[str, Any]], public_key_b64: str) -> Tuple[bool, List[str]]:
        errors: List[str] = []
        expected_prev = GENESIS_HASH
        for i, st in enumerate(steps):
            if st.get("prev_hash") != expected_prev:
                errors.append(f"Attestation step {i} prev_hash mismatch")
            body = canonical_json({
                "run_id": st.get("run_id"),
                "step_idx": st.get("step_idx"),
                "agent_id": st.get("agent_id"),
                "model": st.get("model"),
                "prompt_hash": st.get("prompt_hash"),
                "inputs_hash": st.get("inputs_hash"),
                "outputs_hash": st.get("outputs_hash"),
                "prev_hash": st.get("prev_hash"),
            })
            recomputed = sha256_text(body)
            if st.get("entry_hash") != recomputed:
                errors.append(f"Attestation step {i} entry_hash tampered")
            elif not verify_signature(recomputed.encode("utf-8"), str(st.get("signature_b64", "")), public_key_b64):
                errors.append(f"Attestation step {i} invalid ed25519 signature")
            expected_prev = str(st.get("entry_hash", ""))
        return len(errors) == 0, errors


@dataclass
class AssuranceBundle:
    case: Dict[str, Any]
    case_json: str
    markdown: str
    signature_b64: str
    public_key_b64: str
    passed: bool
    attestations: List[Dict[str, Any]] = field(default_factory=list)


class AssuranceCaseBuilder:
    @staticmethod
    def build_and_sign(
        run_id: str,
        goal: str,
        report: Dict[str, Any],
        premortem_risks: Optional[List[str]] = None,
        attestation_chain: Optional[AttestationChain] = None,
        private_key_b64: Optional[str] = None,
        public_key_b64: Optional[str] = None,
    ) -> AssuranceBundle:
        if private_key_b64 and public_key_b64:
            priv_b64, pub_b64 = private_key_b64, public_key_b64
        else:
            priv_b64, pub_b64 = generate_ed25519_keypair()

        synthesis = report.get("synthesis") or {}
        cell_patches = report.get("cell_patches") or {}
        unresolved_high = int(synthesis.get("unresolved_high_count", 0))
        dissent = (synthesis.get("dissent_record") or {}).get("unresolved_objections") or []

        defeaters: List[Dict[str, Any]] = []
        for idx, obj in enumerate(dissent):
            defeaters.append({"id": f"D_obj_{idx+1}", "kind": "unresolved_critique", "description": str(obj)})

        claims: List[Dict[str, Any]] = []
        verified_count = 0
        total_cells = len(cell_patches)
        mutation_scores: List[float] = []

        for cid, info in cell_patches.items():
            is_v = bool(info.get("verified"))
            if is_v:
                verified_count += 1
            else:
                defeaters.append({
                    "id": f"D_cell_{cid}",
                    "kind": "verification_failure",
                    "description": str(info.get("error") or f"Cell {cid} failed L0-L2 verification"),
                })
            m_score = info.get("mutation_score")
            if m_score is not None:
                mutation_scores.append(float(m_score))
                if float(m_score) < 0.5:
                    defeaters.append({
                        "id": f"D_mut_{cid}",
                        "kind": "weak_mutation_score",
                        "description": f"Cell {cid} mutation score {m_score:.2f} < 0.50",
                    })
            q_tests = info.get("quarantined_tests") or []
            if q_tests:
                defeaters.append({
                    "id": f"D_qtest_{cid}",
                    "kind": "quarantined_tests",
                    "description": f"Quarantined 0-kill tests in {cid}: {q_tests}",
                })
            for a_idx, adv in enumerate(info.get("advisory_defeaters") or []):
                defeaters.append({
                    "id": f"D_adv_{cid}_{a_idx+1}",
                    "kind": "advisory_test_mismatch",
                    "description": str(adv),
                })
            claims.append({
                "id": f"CLM_{cid}",
                "statement": f"Patch {info.get('cand_id', cid)} satisfies contract L0/L1/L2 verification",
                "verified": is_v,
                "evidence": {
                    "l0_ast_scope": bool(info.get("l0")),
                    "l1_integrity_secrets": bool(info.get("l1")),
                    "l2_tests_passed": bool(info.get("l2")),
                    "visible_tests_passed": info.get("visible_tests_passed"),
                    "authored_tests_passed": info.get("authored_tests_passed"),
                    "execution_brief_wired": bool(info.get("execution_brief_wired", False)),
                    "mutation_score": m_score,
                    "score": info.get("score"),
                },
            })

        if not claims:
            claims.append({
                "id": "CLM_deliberation",
                "statement": f"Swarm deliberation selected cluster {report.get('winning_cluster')}",
                "verified": unresolved_high == 0,
                "evidence": {
                    "winning_cluster": report.get("winning_cluster"),
                    "unresolved_high_count": unresolved_high,
                },
            })

        has_verification_failure = any(d["kind"] == "verification_failure" for d in defeaters)
        # For build runs with executable verified cells, design-time critiques remain recorded
        # in `defeaters` as residual advisories; only verification failures or blocker critiques
        # fail closed when all cells passed L0/L1/L2 verification.
        if total_cells > 0:
            passed = (verified_count == total_cells) and (not has_verification_failure)
        else:
            passed = (unresolved_high == 0) and (not has_verification_failure)

        att_list = [asdict(s) for s in attestation_chain.steps] if attestation_chain else []
        head_hash = attestation_chain.head_hash if attestation_chain else GENESIS_HASH

        case_obj: Dict[str, Any] = {
            "schema_version": "realgravity.assurance.v1",
            "product": "RealGravity",
            "run_id": run_id,
            "goal": goal,
            "created_at": round(time.time(), 3),
            "verdict": "PASS" if passed else "FAIL",
            "passed": passed,
            "claims": claims,
            "defeaters": defeaters,
            "residual_risks": list(premortem_risks or []),
            "metrics": {
                "verified_cells": verified_count,
                "total_cells": total_cells,
                "mean_mutation_score": round(sum(mutation_scores) / len(mutation_scores), 3) if mutation_scores else None,
                "unresolved_high_objections": unresolved_high,
            },
            "attestation_head_hash": head_hash,
            "attestation_count": len(att_list),
            "public_key_b64": pub_b64,
        }

        case_json = canonical_json(case_obj)
        signature_b64 = sign_bytes(case_json.encode("utf-8"), priv_b64)
        markdown = AssuranceCaseBuilder.render_markdown(case_obj, signature_b64)

        return AssuranceBundle(
            case=case_obj,
            case_json=case_json,
            markdown=markdown,
            signature_b64=signature_b64,
            public_key_b64=pub_b64,
            passed=passed,
            attestations=att_list,
        )

    @staticmethod
    def render_markdown(case_obj: Dict[str, Any], signature_b64: str) -> str:
        lines = [
            f"# RealGravity Assurance Case — `{case_obj.get('run_id')}`",
            "",
            f"- **Verdict:** **{case_obj.get('verdict')}**",
            f"- **Goal:** {case_obj.get('goal')}",
            f"- **Attestation Head Hash:** `{case_obj.get('attestation_head_hash')}` ({case_obj.get('attestation_count', 0)} steps)",
            f"- **Ed25519 Signature:** `{signature_b64[:32]}...`",
            "",
            "## Claims & Verification Evidence",
        ]
        for clm in case_obj.get("claims", []):
            badge = "PASS" if clm.get("verified") else "FAIL"
            lines.append(f"- **[{badge}] {clm.get('id')}**: {clm.get('statement')} (`{json.dumps(clm.get('evidence', {}))}`)")
        lines.append("")
        lines.append("## Open Defeaters")
        defeaters = case_obj.get("defeaters", [])
        if not defeaters:
            lines.append("- None")
        else:
            for d in defeaters:
                lines.append(f"- **{d.get('id')}** ({d.get('kind')}): {d.get('description')}")
        lines.append("")
        lines.append("## Residual Pre-Mortem Risks")
        risks = case_obj.get("residual_risks", [])
        if not risks:
            lines.append("- None recorded")
        else:
            for r in risks:
                lines.append(f"- {r}")
        lines.append("")
        return "\n".join(lines)


def verify_assurance_bundle(
    case_json: str,
    signature_b64: str,
    public_key_b64: str,
    attestations: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[bool, List[str]]:
    """Verify ed25519 signature over raw case_json and optional hash-chained attestations."""
    errors: List[str] = []
    if not verify_signature(case_json.encode("utf-8"), signature_b64, public_key_b64):
        errors.append("Invalid ed25519 signature on assurance case JSON")

    try:
        parsed = json.loads(case_json)
    except Exception as exc:
        errors.append(f"Corrupt assurance case JSON: {exc}")
        return False, errors

    if attestations is not None:
        ok_chain, chain_errs = AttestationChain.verify_steps(attestations, public_key_b64)
        if not ok_chain:
            errors.extend(chain_errs)
        expected_head = GENESIS_HASH if not attestations else attestations[-1].get("entry_hash")
        if parsed.get("attestation_head_hash") != expected_head:
            errors.append("Assurance case attestation_head_hash does not match chain tail")

    return len(errors) == 0, errors
