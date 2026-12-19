"""Reusable independent evidence-verification command implementation.

``--audit-only`` never invokes evidence producers.  Without ``--strict`` it is a
reporting audit and returns 0 once the audit itself completes cleanly, even when
historical evidence is invalid.  With ``--strict`` the deterministic evidence
exit code is returned.  Normal non-audit verification always returns the
deterministic evidence exit code.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any, Sequence

from studio.evidence.capabilities import (
    GATE_A, GATE_B, GATE_C, GATE_D, GATE_E, GATE_E1, GATE_E2, GATE_E3, GATE_E4, GATE_E5,
    GATE_F, GATE_G, GATE_H, GATE_H1, GATE_H2, GATE_H3, GATE_H4, GATE_H5, GATE_H6, GATE_H7,
    GATE_I, GATE_J, GATE_K, GATE_L, GATE_M, GATE_N, GATE_O, GATE_P, GATE_Q, GATE_R,
    GATE_S, GATE_T, GATE_U, GATE_V, GATE_W, GATE_X, GATE_Y, GATE_Z, REAL_SLICING_SMOKE,
    GATE_A_TO_Z_CONTRACTS, SUBGATE_CONTRACTS,
)
from studio.evidence.findings import EXIT_CODES, resolve_exit_code
from studio.evidence.streaming import check_receipt_stream, load_receipt_document
from studio.evidence.validators import evaluate_contract

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REGISTRY = REPO_ROOT / "reports" / "track8c1_evidence_registry.jsonl"

TARGET_CONTRACTS = {
    "evidence": (GATE_A, GATE_B, GATE_C),
    "integrity": (GATE_A, GATE_B, GATE_C),
    "observer": (GATE_D, GATE_F, GATE_G),
    "camera": (GATE_E, GATE_E1, GATE_E2, GATE_E3, GATE_E4, GATE_E5),
    "vision": (GATE_H, GATE_H1, GATE_H2, GATE_H3, GATE_H4, GATE_H5, GATE_H6, GATE_H7),
    "feedback": (GATE_I, GATE_X),
    "browser": (GATE_J,),
    "optimizer": (GATE_K, GATE_L, GATE_M, GATE_N, GATE_O, GATE_P),
    "manufacturing": (GATE_Q, GATE_R, REAL_SLICING_SMOKE, GATE_S, GATE_T, GATE_U, GATE_V, GATE_W),
    "safety": (GATE_Y,),
    "acceptance": GATE_A_TO_Z_CONTRACTS,
    "all": GATE_A_TO_Z_CONTRACTS + SUBGATE_CONTRACTS,
}

VERIFY_TARGETS = tuple(TARGET_CONTRACTS) + ("schema", "mutations")


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _jsonable(child) for key, child in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(child) for child in value]
    if hasattr(value, "to_dict") and callable(value.to_dict):
        return _jsonable(value.to_dict())
    if hasattr(value, "__dataclass_fields__"):
        return _jsonable({name: getattr(value, name) for name in value.__dataclass_fields__})
    return value


def _load_protocol(path: str | None) -> dict[str, Any] | None:
    if not path:
        return None
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    return value if isinstance(value, dict) else None


def _finding_fields(evaluation: dict[str, Any]) -> list[str]:
    fields: list[str] = []
    for finding in evaluation.get("findings", []):
        field = finding.get("field")
        if finding.get("actual") == "<missing>" or str(finding.get("code", "")).startswith("MISSING"):
            label = field if isinstance(field, str) and field else str(finding.get("code", "missing")).lower()
            if label not in fields:
                fields.append(label)
    return fields


def _conflicts(evaluation: dict[str, Any]) -> list[str]:
    rows: list[str] = []
    for finding in evaluation.get("findings", []):
        code = str(finding.get("code", ""))
        if "CONFLICT" in code or code in {"EXECUTION_DID_NOT_SUCCEED", "DUPLICATE_EXECUTION_CONFLICT"}:
            rows.append(f"{code}: {finding.get('message')}")
    return rows


def _next_action(status: str, missing: Sequence[str]) -> str:
    if status in {"PASS", "PASS_WITH_LIMITATIONS", "NOT_APPLICABLE"}:
        return "No corrective action; retain the immutable execution-backed evidence."
    if status == "PENDING_REAL_PHYSICAL_PRINT":
        return "Execute and independently verify one complete real physical print lifecycle."
    if status == "INCOMPATIBLE_EVIDENCE":
        return "Re-execute using the current registered source, campaign, protocol, and required execution class."
    if missing:
        return "Re-execute with complete typed observations and disk-verifiable artifacts for: " + ", ".join(missing[:8]) + ("..." if len(missing) > 8 else "")
    return "Re-execute the capability and correct the reported contract findings; do not weaken the verifier."


def explain_evaluations(evaluations: Sequence[dict[str, Any]]) -> str:
    lines: list[str] = []
    for evaluation in evaluations:
        missing = _finding_fields(evaluation)
        conflicts = _conflicts(evaluation)
        verified = f"{evaluation.get('valid_receipt_count', 0)}/{evaluation.get('receipt_count', 0)} receipts valid"
        lines.extend([
            f"Gate {evaluation.get('gate_id')} - {evaluation.get('capability')}",
            f"Verdict: {evaluation.get('status')}",
            f"Verified: {verified}",
            "Missing: " + (", ".join(missing) if missing else "none identified"),
            "Conflicting: " + ("; ".join(conflicts) if conflicts else "none identified"),
            "Next required action: " + _next_action(str(evaluation.get("status")), missing),
            "",
        ])
    return "\n".join(lines).rstrip()


def run_mutation_verification() -> tuple[int, dict[str, Any]]:
    from benchmarks.track8c2.deterministic_mutations import run_mutations

    with tempfile.TemporaryDirectory(prefix="track8c2-cli-mutations-") as td:
        result = run_mutations(Path(td) / "mutations.json", Path(td) / "mutations.jsonl")
    ok = result["all_detected"] and result["unexpected_exceptions"] == 0
    return (EXIT_CODES["PASS"] if ok else EXIT_CODES["VALIDATION_FAILED"]), {
        "target": "mutations",
        "mode": "negative_acceptance",
        **result,
    }


def run_schema_verification(registry: Path, *, campaign: str | None = None) -> tuple[int, dict[str, Any]]:
    stream = check_receipt_stream(registry, campaign_id=campaign)
    status = "PASS" if stream["clean"] else "INVALID_EVIDENCE"
    evaluation = {
        "gate_id": "SCHEMA",
        "capability": "receipt_schema",
        "status": status,
        "receipt_count": stream["total_receipts"],
        "valid_receipt_count": stream["valid_receipts"],
        "stream": stream,
        "findings": [],
    }
    code = resolve_exit_code([status])
    return code, {
        "target": "schema",
        "status": status,
        "evaluations": [evaluation],
        "stream": stream,
    }


def evaluate_target(
    target: str,
    *,
    registry: Path,
    campaign: str | None = None,
    protocol: dict[str, Any] | None = None,
    strict: bool = False,
    verification_level: str = "FULL_LOCAL_VERIFICATION",
) -> tuple[int, dict[str, Any]]:
    contracts = TARGET_CONTRACTS[target]
    receipts = load_receipt_document(registry)
    base_dir = registry.parent if registry != DEFAULT_REGISTRY else REPO_ROOT
    evaluations = [
        evaluate_contract(
            contract,
            receipts,
            base_dir=base_dir,
            verification_level=verification_level,
            expected_campaign_id=campaign,
            expected_protocol=protocol,
        ).to_dict()
        for contract in contracts
    ]
    statuses = [row["status"] for row in evaluations]
    internal_error = any(any(f.get("code") == "INTERNAL_ERROR" for f in row.get("findings", [])) for row in evaluations)
    exit_code = resolve_exit_code(statuses, internal_error=internal_error)
    strict_limitations_rejected = bool(strict and "PASS_WITH_LIMITATIONS" in statuses)
    if strict_limitations_rejected and exit_code == EXIT_CODES["PASS"]:
        exit_code = EXIT_CODES["VALIDATION_FAILED"]
    return exit_code, {
        "target": target,
        "verification_level": verification_level,
        "campaign": campaign,
        "strict": strict,
        "strict_limitations_rejected": strict_limitations_rejected,
        "registry": str(registry),
        "receipt_count": len(receipts),
        "evaluations": evaluations,
        "status_counts": {status: statuses.count(status) for status in sorted(set(statuses))},
        "exit_code_before_audit_only": exit_code,
    }


def run_verification(
    target: str,
    *,
    registry: str | Path | None = None,
    campaign: str | None = None,
    protocol_path: str | Path | None = None,
    strict: bool = False,
    audit_only: bool = False,
    local_artifacts: bool = False,
    sanitized: bool = False,
    explain: bool = False,
    output_path: str | Path | None = None,
) -> tuple[int, dict[str, Any], str]:
    """Run one verification target and return ``(exit_code, payload, explanation)``."""
    try:
        if target not in VERIFY_TARGETS:
            return EXIT_CODES["INTERNAL_ERROR"], {"error": f"unknown verification target {target}"}, ""
        if target == "mutations":
            code, payload = run_mutation_verification()
            explanation = f"Mutations: {payload['detected_cases']}/{payload['total_cases']} detected; unexpected exceptions: {payload['unexpected_exceptions']}"
        elif target == "schema":
            reg = Path(registry) if registry else DEFAULT_REGISTRY
            protocol = _load_protocol(str(protocol_path)) if protocol_path else None
            if protocol and campaign is None and isinstance(protocol.get("campaign_id"), str):
                campaign = protocol["campaign_id"]
            code, payload = run_schema_verification(reg, campaign=campaign)
            explanation = explain_evaluations(payload["evaluations"])
        else:
            reg = Path(registry) if registry else DEFAULT_REGISTRY
            protocol = _load_protocol(str(protocol_path)) if protocol_path else None
            if protocol and campaign is None and isinstance(protocol.get("campaign_id"), str):
                campaign = protocol["campaign_id"]
            level = "SANITIZED_INDEPENDENT_REVIEW" if sanitized else "FULL_LOCAL_VERIFICATION"
            if local_artifacts:
                level = "FULL_LOCAL_VERIFICATION"
            code, payload = evaluate_target(target, registry=reg, campaign=campaign, protocol=protocol, strict=strict, verification_level=level)
            explanation = explain_evaluations(payload["evaluations"])
        audit_exit = code
        if audit_only and not strict and code != EXIT_CODES["INTERNAL_ERROR"]:
            audit_exit = EXIT_CODES["PASS"]
        payload = _jsonable(payload)
        payload["audit_only"] = audit_only
        payload["audit_only_behavior"] = "reporting audit: exit 0 after clean completion unless --strict requests deterministic evidence semantics"
        payload["evidence_exit_code"] = code
        payload["exit_code"] = audit_exit
        payload["exit_code_definitions"] = {
            "0": "all applicable mandatory requirements passed",
            "1": "validation failed",
            "2": "required dependency unavailable",
            "3": "evidence missing, invalid or incompatible",
            "4": "required population incomplete",
            "5": "internal verification error",
        }
        if output_path:
            out = Path(output_path)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return audit_exit, payload, explanation if explain or target != "mutations" else explanation
    except Exception as exc:  # defensive process boundary: unexpected verifier crashes are internal errors
        payload = {"target": target, "error": repr(exc), "exit_code": EXIT_CODES["INTERNAL_ERROR"]}
        return EXIT_CODES["INTERNAL_ERROR"], payload, f"Internal verification error: {exc!r}"


def emit_verification_result(code: int, payload: dict[str, Any], explanation: str, *, json_output: bool) -> int:
    if json_output:
        print(json.dumps(payload, indent=2, sort_keys=True))
    elif explanation:
        print(explanation)
        print(f"Exit code: {code}")
    else:
        print(json.dumps({"target": payload.get("target"), "exit_code": code, "status_counts": payload.get("status_counts")}, indent=2, sort_keys=True))
    return code
