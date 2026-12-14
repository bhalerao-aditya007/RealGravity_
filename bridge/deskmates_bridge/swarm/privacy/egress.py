"""
Single choke point Egress Firewall (H9 / WP-09).
Enforces data-class policy (Class P vs Class R), provider trust, file classification,
secret/PII redaction, token-boundary pseudonymization, canary leak detection, and audit logging.
"""
from __future__ import annotations
import hashlib
import json
from typing import Any, Dict, List, Literal, Optional
from .audit import CanaryManager
from .classify import FileClassifier
from .policy import PolicyEngine
from .pseudonymize import Pseudonymizer
from .redact import redact_text
from .trust_registry import PrivacyMode, TrustRegistry

DataClass = Literal["P", "R"]


class EgressFirewallViolation(Exception):
    """Raised when an outbound payload violates trust, data-class, or security policies."""


class CanaryLeakViolation(EgressFirewallViolation):
    """Raised when a canary token is detected in outbound traffic."""


class EgressFirewall:
    def __init__(
        self,
        privacy_mode: PrivacyMode = "free_with_redaction",
        trust_registry: Optional[TrustRegistry] = None,
        file_classifier: Optional[FileClassifier] = None,
        canary_manager: Optional[CanaryManager] = None,
        pseudonymize: bool = True,
        on_audit: Optional[Any] = None,
        data_class: DataClass = "P",
        disable_hosted: bool = False,
        policy_engine: Optional[PolicyEngine] = None,
    ) -> None:
        self.privacy_mode: PrivacyMode = privacy_mode
        self.trust_registry = trust_registry or TrustRegistry()
        self.file_classifier = file_classifier or FileClassifier(root=".")
        self.canary_manager = canary_manager or CanaryManager()
        self.pseudonymizer = Pseudonymizer() if pseudonymize else None
        self.on_audit = on_audit or (lambda rec: None)
        self.data_class: DataClass = data_class
        self.disable_hosted = disable_hosted
        self.policy_engine = policy_engine or PolicyEngine.from_default()

    def filter_payload(
        self,
        provider: str,
        model: str,
        key_id: str,
        messages: List[Dict[str, Any]],
        run_id: str = "run_0",
        consent_id: str = "consent_default",
        source_files: Optional[List[str]] = None,
        data_class: Optional[DataClass] = None,
    ) -> List[Dict[str, Any]]:
        effective_class = data_class or self.data_class

        # 0. Kill switch: GATEWAY_DISABLE_HOSTED forces local-only execution
        if self.disable_hosted and provider not in ("ollama_local", "local"):
            raise EgressFirewallViolation(
                f"Hosted provider '{provider}' blocked because GATEWAY_DISABLE_HOSTED=1 (local-only mode)."
            )

        # 1. Data-Class Rule: Class R (client/private code) CANNOT touch hosted tiers that retain/train
        effective_mode: PrivacyMode = self.privacy_mode
        if effective_class == "R" and effective_mode == "free_with_redaction":
            effective_mode = "no_train_only"

        if not self.trust_registry.is_provider_allowed(provider, effective_mode):
            raise EgressFirewallViolation(
                f"Provider '{provider}' rejected by policy (data_class={effective_class}, mode={effective_mode})."
            )

        pol_egress = self.policy_engine.evaluate_egress(
            provider,
            data_class=effective_class,
            privacy_mode=effective_mode,
        )
        if not pol_egress.allowed:
            raise EgressFirewallViolation(f"[{pol_egress.rule_id}] {pol_egress.reason}")

        # 2. Classification & declarative policy check on referenced source files (never None)
        if source_files:
            for f in source_files:
                pol_path = self.policy_engine.evaluate_file_path(f)
                if not pol_path.allowed:
                    raise EgressFirewallViolation(f"[{pol_path.rule_id}] {pol_path.reason}")
                classification = self.file_classifier.classify_file(f)
                if classification == "restricted":
                    raise EgressFirewallViolation(
                        f"Attempted to send restricted file '{f}' to external provider."
                    )

        filtered_messages: List[Dict[str, Any]] = []
        all_redactions: List[str] = []
        full_content_str = ""

        for m in messages:
            content = str(m.get("content", ""))
            full_content_str += "\n" + content

            # 3. Canary leak check
            leaked_canary = self.canary_manager.check_leak(content)
            if leaked_canary:
                raise CanaryLeakViolation(
                    f"Canary secret leak detected in outbound payload: {leaked_canary}"
                )

            # 4. Redact secrets & PII
            redacted, redaction_types = redact_text(content)
            all_redactions.extend(redaction_types)

            # 5. Token-boundary pseudonymize
            if self.pseudonymizer:
                pseudo_text, _ = self.pseudonymizer.pseudonymize(redacted)
            else:
                pseudo_text = redacted

            new_m = dict(m)
            new_m["content"] = pseudo_text
            filtered_messages.append(new_m)

        payload_bytes = len(json.dumps(filtered_messages).encode("utf-8"))
        payload_sha256 = hashlib.sha256(full_content_str.encode("utf-8")).hexdigest()

        audit_rec = {
            "run_id": run_id,
            "provider": provider,
            "model": model,
            "key_id": key_id,
            "bytes": payload_bytes,
            "payload_sha256": payload_sha256,
            "data_class": effective_class,
            "labels": ["class_r" if effective_class == "R" else "class_p", "pseudonymized"]
            if self.pseudonymizer
            else ["class_p"],
            "redactions": sorted(set(all_redactions)),
            "consent_id": consent_id,
        }
        self.on_audit(audit_rec)
        return filtered_messages

    def restore_response(self, content: str) -> str:
        """Check for canary leak in response and restore pseudonymized tokens locally."""
        leaked = self.canary_manager.check_leak(content)
        if leaked:
            raise CanaryLeakViolation(f"Canary secret echoed in model response: {leaked}")
        if self.pseudonymizer:
            return self.pseudonymizer.de_pseudonymize(content)
        return content
