"""Independent, pure evidence-based acceptance evaluator.

Never invokes the producer it evaluates. Never fabricates missing evidence.
Never infers a stronger execution class from a weaker one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from studio.evidence.schema import validate_receipt
from studio.evidence.storage import verify_artifact_checksum


@dataclass
class GateSpec:
    gate_id: str
    capability: str
    required_kinds: tuple[str, ...]
    required_observations: tuple[str, ...] = ()
    require_artifact_on_disk: bool = False
    expected_source_fingerprint: str | None = None
    expected_model_digest: str | None = None
    min_receipts: int = 1
    allow_limitations: bool = True
    notes: str = ""


def evaluate_gate(
    spec: GateSpec,
    receipts: list[dict[str, Any]],
    *,
    base_dir: Path | None = None,
) -> dict[str, Any]:
    matching = [r for r in receipts if isinstance(r, dict) and r.get("capability") == spec.capability]
    if not matching:
        return {
            "gate_id": spec.gate_id,
            "capability": spec.capability,
            "status": "INVALID_EVIDENCE",
            "reasons": ["missing_execution_receipt"],
            "receipt_count": 0,
        }

    reasons: list[str] = []
    valid_receipts: list[dict[str, Any]] = []
    for r in matching:
        ok, errs = validate_receipt(r)
        if not ok:
            reasons.extend(errs)
            continue
        if r.get("execution_kind") not in spec.required_kinds:
            reasons.append(f"wrong_execution_kind:{r.get('execution_kind')}")
            continue
        if r.get("execution_status") != "SUCCEEDED":
            reasons.append(f"execution_status:{r.get('execution_status')}")
            continue
        if spec.expected_source_fingerprint and r.get("source_fingerprint") != spec.expected_source_fingerprint:
            reasons.append("source_fingerprint_mismatch")
            continue
        obs = r.get("observations") or {}
        if spec.expected_model_digest and obs.get("model_digest") != spec.expected_model_digest:
            reasons.append("model_digest_mismatch")
            continue
        missing_obs = [k for k in spec.required_observations if obs.get(k) in (None, "")]
        if missing_obs:
            reasons.append("missing_observations:" + ",".join(missing_obs))
            continue
        if spec.require_artifact_on_disk:
            arts = r.get("artifacts") or []
            if not arts:
                reasons.append("missing_required_artifact")
                continue
            art_ok = True
            for art in arts:
                if art.get("check_on_disk", True):
                    ok_a, why = verify_artifact_checksum(art, base_dir=base_dir)
                    if not ok_a:
                        reasons.append(why)
                        art_ok = False
            if not art_ok:
                continue
        valid_receipts.append(r)

    if len(valid_receipts) < spec.min_receipts:
        status = "INVALID_EVIDENCE" if any("mismatch" in x or "missing" in x or "wrong_execution_kind" in x for x in reasons) else "FAIL"
        return {
            "gate_id": spec.gate_id,
            "capability": spec.capability,
            "status": status,
            "reasons": sorted(set(reasons)) or ["insufficient_valid_receipts"],
            "receipt_count": len(matching),
            "valid_receipt_count": len(valid_receipts),
        }

    limitations = sorted({lim for r in valid_receipts for lim in (r.get("limitations") or [])})
    return {
        "gate_id": spec.gate_id,
        "capability": spec.capability,
        "status": "PASS_WITH_LIMITATIONS" if limitations else "PASS",
        "reasons": [],
        "receipt_count": len(matching),
        "valid_receipt_count": len(valid_receipts),
        "limitations": limitations,
        "execution_ids": [r["execution_id"] for r in valid_receipts],
    }
