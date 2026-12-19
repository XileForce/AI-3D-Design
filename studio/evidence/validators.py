"""Pure contract evaluators for independent evidence acceptance.

The evaluator never executes the producer under review. It consumes immutable
receipt dictionaries, verifies schema/version/campaign/source/kind compatibility,
deduplicates executions safely, evaluates typed predicates and cross-field rules,
and recomputes artifact checksums from disk according to the requested verification
level.
"""

from __future__ import annotations

import json
import traceback
from pathlib import Path
from typing import Any, Sequence

from studio.evidence.contracts import CapabilityContract
from studio.evidence.findings import (
    GATE_STATUSES_V2,
    VERIFICATION_LEVELS,
    Finding,
    GateEvaluation,
    resolve_exit_code,
)
from studio.evidence.predicates import evaluate_predicate, is_strict_int, is_strict_str, parse_utc_timestamp
from studio.evidence.provenance import sha256_json
from studio.evidence.schema import validate_receipt
from studio.evidence.storage import verify_artifact_checksum

_MISSING = object()


def _canonical_value(value: Any) -> Any:
    if isinstance(value, dict):
        return ["__dict__", [[repr(key), _canonical_value(child)] for key, child in sorted(value.items(), key=lambda item: repr(item[0]))]]
    if isinstance(value, list):
        return ["__list__", [_canonical_value(item) for item in value]]
    if isinstance(value, tuple):
        return ["__tuple__", [_canonical_value(item) for item in value]]
    if isinstance(value, (set, frozenset)):
        return [type(value).__name__, sorted((_canonical_value(item) for item in value), key=repr)]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return {"type": type(value).__name__, "repr": repr(value)}


def _canonical_receipt(receipt: dict[str, Any]) -> str:
    return json.dumps(_canonical_value(receipt), sort_keys=True, separators=(",", ":"), default=str)


def _finding(code: str, message: str, *, severity: str = "ERROR", receipt: dict[str, Any] | None = None,
             field: str | None = None, expected: Any = None, actual: Any = None) -> Finding:
    return Finding(
        code=code,
        severity=severity,
        message=message,
        field=field,
        expected=expected,
        actual=actual,
        execution_id=(receipt or {}).get("execution_id"),
    )


def _lookup_field(receipt: dict[str, Any], field: str) -> Any:
    """Resolve a rule field, defaulting unqualified names to observations.

    Prefix with ``receipt.`` for receipt metadata or ``observations.`` explicitly
    for observation data. Unqualified names first consult observations and then
    top-level receipt metadata, preserving convenient contract authoring without
    treating absent keys as present.
    """
    if field.startswith("receipt."):
        current: Any = receipt
        parts = field[len("receipt."):].split(".")
    elif field.startswith("observations."):
        current = receipt.get("observations")
        parts = field[len("observations."):].split(".")
    else:
        observations = receipt.get("observations") if isinstance(receipt.get("observations"), dict) else {}
        if field in observations:
            return observations[field]
        if field in receipt:
            return receipt[field]
        parts = field.split(".")
        current = observations
    for part in parts:
        if not isinstance(current, dict) or part not in current:
            return _MISSING
        current = current[part]
    return current


def _artifact_entries(receipt: dict[str, Any]) -> list[dict[str, Any]]:
    entries = receipt.get("artifact_references") if receipt.get("schema_version") == 2 else receipt.get("artifacts")
    if not isinstance(entries, list):
        return []
    return [entry for entry in entries if isinstance(entry, dict)]


def _is_local_private_artifact(artifact: dict[str, Any]) -> bool:
    markers = {
        str(artifact.get("privacy", "")).lower(),
        str(artifact.get("classification", "")).lower(),
        str(artifact.get("storage_class", "")).lower(),
    }
    return "local_private" in markers or artifact.get("local_private") is True


def _protocol_fingerprint(protocol: dict[str, Any]) -> str:
    return sha256_json(protocol)


def _receipt_protocol_fingerprint(receipt: dict[str, Any]) -> str | None:
    observations = receipt.get("observations") if isinstance(receipt.get("observations"), dict) else {}
    for container in (receipt, observations, receipt.get("producer") if isinstance(receipt.get("producer"), dict) else {}):
        if not isinstance(container, dict):
            continue
        direct = container.get("protocol_fingerprint")
        if isinstance(direct, str) and direct:
            return direct
        protocol = container.get("protocol")
        if isinstance(protocol, dict):
            return _protocol_fingerprint(protocol)
    return None


def _dedupe_matching_receipts(matching: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[Finding], set[str]]:
    """Deduplicate identical copies and invalidate conflicting duplicate IDs."""
    by_id: dict[str, list[dict[str, Any]]] = {}
    no_id: list[dict[str, Any]] = []
    for receipt in matching:
        execution_id = receipt.get("execution_id") if isinstance(receipt, dict) else None
        if isinstance(execution_id, str) and execution_id:
            by_id.setdefault(execution_id, []).append(receipt)
        else:
            no_id.append(receipt)

    deduped: list[dict[str, Any]] = list(no_id)
    findings: list[Finding] = []
    conflicting_ids: set[str] = set()
    for execution_id, copies in by_id.items():
        canonical = {_canonical_receipt(copy) for copy in copies}
        if len(canonical) == 1:
            deduped.append(copies[0])
            if len(copies) > 1:
                findings.append(Finding(
                    code="DUPLICATE_EXECUTION_ID_DEDUPLICATED",
                    severity="INFO",
                    message="Identical duplicate receipt copies were deduplicated and do not inflate population counts",
                    execution_id=execution_id,
                    expected=1,
                    actual=len(copies),
                ))
        else:
            conflicting_ids.add(execution_id)
            findings.append(Finding(
                code="CONFLICTING_DUPLICATE_EXECUTION_ID",
                severity="ERROR",
                message="Multiple receipts share an execution_id but contain different payloads; all conflicting copies are rejected",
                execution_id=execution_id,
                expected="one canonical payload per execution_id",
                actual=len(copies),
            ))
    return deduped, findings, conflicting_ids


def _evaluate_artifacts(
    contract: CapabilityContract,
    receipt: dict[str, Any],
    *,
    base_dir: Path | None,
    verification_level: str,
) -> tuple[bool, list[Finding], bool]:
    """Verify receipt artifacts. Returns (valid, findings, blocked_only)."""
    artifacts = _artifact_entries(receipt)
    findings: list[Finding] = []
    if not contract.require_artifact_on_disk:
        return True, findings, False
    if not artifacts:
        return False, [_finding("MISSING_REQUIRED_ARTIFACT", "Contract requires at least one disk-verifiable artifact", receipt=receipt)], False

    valid = True
    blocked_only = False
    if verification_level == "SUMMARY_ONLY":
        return True, [Finding(
            code="ARTIFACT_DISK_VERIFICATION_NOT_PERFORMED",
            severity="WARNING",
            message="SUMMARY_ONLY verification does not independently recompute artifact checksums",
            execution_id=receipt.get("execution_id"),
        )], False

    for artifact in artifacts:
        if artifact.get("check_on_disk", True) is False:
            # A producer must not be able to waive a contract-mandated disk check by
            # labeling its own artifact as exempt. Verification levels may reduce
            # assurance globally, but receipt metadata cannot do so selectively.
            valid = False
            findings.append(Finding(
                code="ARTIFACT_DISK_CHECK_FORBIDDEN_OPTOUT",
                severity="ERROR",
                message="Artifact is marked to skip the on-disk check even though the contract requires disk verification",
                execution_id=receipt.get("execution_id"),
                actual=artifact.get("path"),
            ))
            continue
        ok, why = verify_artifact_checksum(artifact, base_dir=base_dir)
        if ok:
            continue
        valid = False
        missing = why.startswith("artifact_missing") or why.startswith("missing_artifact_path")
        if verification_level == "SANITIZED_INDEPENDENT_REVIEW" and missing and _is_local_private_artifact(artifact):
            # Sanitized review often cannot access private local paths. Keep this
            # explicitly separate from corruption, which is evidence invalidity.
            findings.append(Finding(
                code="LOCAL_PRIVATE_ARTIFACT_UNAVAILABLE",
                severity="ERROR",
                message="A local-private artifact is unavailable to the sanitized independent reviewer",
                execution_id=receipt.get("execution_id"),
                field="artifact_references",
                actual=artifact.get("path"),
            ))
            blocked_only = True
        elif "checksum_mismatch" in why:
            findings.append(_finding(
                "ARTIFACT_CHECKSUM_MISMATCH",
                "Artifact bytes recomputed from disk do not match the receipt SHA-256",
                receipt=receipt,
                field="artifact_references",
                expected=artifact.get("sha256"),
                actual=artifact.get("path"),
            ))
        else:
            findings.append(_finding(
                "ARTIFACT_MISSING_OR_INVALID",
                f"Artifact verification failed: {why}",
                receipt=receipt,
                field="artifact_references",
                actual=artifact.get("path"),
            ))
    return valid, findings, blocked_only and all(f.code == "LOCAL_PRIVATE_ARTIFACT_UNAVAILABLE" for f in findings if f.severity == "ERROR")


def _finalise(
    contract: CapabilityContract,
    *,
    status: str,
    findings: list[Finding],
    verification_level: str,
    receipt_count: int,
    valid_receipts: list[dict[str, Any]],
    details: dict[str, Any] | None = None,
) -> GateEvaluation:
    limitations = sorted({lim for receipt in valid_receipts for lim in (receipt.get("limitations") or []) if isinstance(lim, str)})
    if status == "PASS" and limitations:
        disallowed = [lim for lim in limitations if contract.allowed_limitations and lim not in contract.allowed_limitations]
        if not contract.allow_limitations or disallowed:
            findings.append(Finding(
                code="UNALLOWED_LIMITATIONS",
                severity="ERROR",
                message="Receipt limitations are not permitted by this capability contract",
                expected=list(contract.allowed_limitations) if contract.allow_limitations else "no limitations",
                actual=limitations,
            ))
            status = "INVALID_EVIDENCE"
        else:
            status = "PASS_WITH_LIMITATIONS"
    return GateEvaluation(
        gate_id=contract.gate_id,
        capability=contract.capability,
        status=status,
        findings=findings,
        verification_level=verification_level,
        contract_version=contract.version,
        receipt_count=receipt_count,
        valid_receipt_count=len(valid_receipts),
        execution_ids=[str(r.get("execution_id")) for r in valid_receipts if r.get("execution_id")],
        limitations=limitations if status == "PASS_WITH_LIMITATIONS" else [],
        next_action_on_failure=contract.next_action_on_failure,
        details=details or {},
    )


def evaluate_contract(
    contract: CapabilityContract,
    receipts: list[dict[str, Any]],
    *,
    base_dir: Path | None = None,
    verification_level: str = "FULL_LOCAL_VERIFICATION",
    expected_campaign_id: str | None = None,
    expected_source_fingerprint: str | None = None,
    expected_protocol: dict[str, Any] | None = None,
    context: dict[str, Any] | None = None,
) -> GateEvaluation:
    """Purely evaluate one capability contract against immutable receipt evidence."""
    context = dict(context or {})
    findings: list[Finding] = []

    contract_errors: list[str] = []
    if not is_strict_str(contract.gate_id) or not contract.gate_id.strip():
        contract_errors.append("contract_gate_id_invalid")
    if not is_strict_str(contract.capability) or not contract.capability.strip():
        contract_errors.append("contract_capability_invalid")
    if not is_strict_str(contract.version) or not contract.version.strip():
        contract_errors.append("contract_version_invalid")
    if not contract.required_kinds or any(not is_strict_str(kind) or not kind.strip() for kind in contract.required_kinds):
        contract_errors.append("contract_required_kinds_invalid")
    if not is_strict_int(contract.min_receipts) or contract.min_receipts < 1:
        contract_errors.append("contract_min_receipts_invalid")
    if contract.pending_status_if_missing is not None:
        if contract.pending_status_if_missing not in GATE_STATUSES_V2:
            contract_errors.append("contract_pending_status_invalid")
        if contract.pending_status_if_missing == "PENDING_REAL_PHYSICAL_PRINT" and contract.gate_id != "Z":
            contract_errors.append("contract_pending_physical_print_not_gate_z")
    if contract_errors:
        findings.extend(Finding(
            code="INTERNAL_ERROR",
            severity="ERROR",
            message=f"Capability contract is invalid: {error}",
            field="contract",
            actual=error,
        ) for error in contract_errors)
        return GateEvaluation(
            gate_id=str(contract.gate_id),
            capability=str(contract.capability),
            status="INVALID_EVIDENCE",
            findings=findings,
            verification_level=verification_level,
            contract_version=str(contract.version),
            receipt_count=0,
            valid_receipt_count=0,
        )

    matching = [r for r in receipts if isinstance(r, dict) and r.get("capability") == contract.capability]
    receipt_count = len(matching)

    if verification_level not in VERIFICATION_LEVELS:
        findings.append(Finding(
            code="INTERNAL_ERROR",
            severity="ERROR",
            message=f"Unknown verification level {verification_level!r}",
            expected=list(VERIFICATION_LEVELS),
            actual=verification_level,
        ))
        return _finalise(contract, status="INVALID_EVIDENCE", findings=findings, verification_level=verification_level,
                         receipt_count=receipt_count, valid_receipts=[])

    if not matching:
        status = contract.pending_status_if_missing or "MISSING_EVIDENCE"
        if status not in GATE_STATUSES_V2:
            status = "MISSING_EVIDENCE"
        findings.append(Finding(
            code="MISSING_CAPABILITY_RECEIPT",
            severity="ERROR" if status == "MISSING_EVIDENCE" else "INFO",
            message="No receipt exists for the contracted capability",
            expected=contract.capability,
        ))
        return _finalise(contract, status=status, findings=findings, verification_level=verification_level,
                         receipt_count=0, valid_receipts=[])

    try:
        deduped, duplicate_findings, conflicting_ids = _dedupe_matching_receipts(matching)
        findings.extend(duplicate_findings)

        valid_successful: list[dict[str, Any]] = []
        saw_schema_invalid = False
        saw_semantic_invalid = False
        saw_artifact_invalid = False
        saw_incompatible = False
        saw_failed_execution = False
        saw_blocked_execution = False
        saw_local_private_blocked = False

        expected_protocol_fp = _protocol_fingerprint(expected_protocol) if expected_protocol is not None else None

        for receipt in deduped:
            execution_id = receipt.get("execution_id")
            if execution_id in conflicting_ids:
                saw_schema_invalid = True
                continue

            schema_ok, schema_errors = validate_receipt(receipt)
            if not schema_ok:
                saw_schema_invalid = True
                for error in schema_errors:
                    findings.append(_finding("RECEIPT_SCHEMA_INVALID", error, receipt=receipt))
                continue

            if expected_campaign_id is not None and receipt.get("campaign_id") != expected_campaign_id:
                saw_incompatible = True
                findings.append(_finding("CAMPAIGN_MISMATCH", "Receipt belongs to a different campaign", receipt=receipt,
                                         field="campaign_id", expected=expected_campaign_id, actual=receipt.get("campaign_id")))
                continue

            if expected_source_fingerprint is not None and receipt.get("source_fingerprint") != expected_source_fingerprint:
                saw_incompatible = True
                findings.append(_finding("SOURCE_FINGERPRINT_MISMATCH", "Receipt source fingerprint is incompatible", receipt=receipt,
                                         field="source_fingerprint", expected=expected_source_fingerprint,
                                         actual=receipt.get("source_fingerprint")))
                continue

            if expected_protocol_fp is not None:
                actual_protocol_fp = _receipt_protocol_fingerprint(receipt)
                # Some v1 producers could only bind the frozen protocol through
                # configuration_fingerprint. Accept that exact equality as a legacy
                # compatibility alias while still preferring explicit v2 metadata.
                actual_candidates = {actual_protocol_fp, receipt.get("configuration_fingerprint")}
                if expected_protocol_fp not in actual_candidates:
                    saw_incompatible = True
                    findings.append(_finding("PROTOCOL_MISMATCH", "Receipt does not carry the expected frozen protocol fingerprint",
                                             receipt=receipt, field="protocol_fingerprint", expected=expected_protocol_fp,
                                             actual=actual_protocol_fp))
                    continue

            if receipt.get("execution_kind") not in contract.required_kinds:
                saw_incompatible = True
                findings.append(_finding("EXECUTION_KIND_MISMATCH", "Execution kind does not exactly satisfy contract requirements",
                                         receipt=receipt, field="execution_kind", expected=list(contract.required_kinds),
                                         actual=receipt.get("execution_kind")))
                continue

            start = parse_utc_timestamp(receipt.get("started_at_utc"))
            finish = parse_utc_timestamp(receipt.get("finished_at_utc"))
            if start is None or finish is None or start > finish:
                saw_schema_invalid = True
                findings.append(_finding("TIMESTAMP_ORDER_INVALID", "Receipt timestamps are invalid or out of order", receipt=receipt,
                                         field="started_at_utc/finished_at_utc"))
                continue

            status = receipt.get("execution_status")
            if status == "BLOCKED":
                saw_blocked_execution = True
                findings.append(_finding("EXECUTION_BLOCKED_DEPENDENCY", "Execution was blocked by an unavailable dependency",
                                         severity="INFO", receipt=receipt, field="execution_status", actual=status))
                continue
            if status != "SUCCEEDED":
                saw_failed_execution = True
                findings.append(Finding(
                    code="EXECUTION_DID_NOT_SUCCEED",
                    severity="INFO",
                    message="Valid evidence records a non-success execution and therefore cannot establish capability success",
                    field="execution_status",
                    expected="SUCCEEDED",
                    actual=status,
                    execution_id=receipt.get("execution_id"),
                ))
                continue

            receipt_valid = True
            observations = receipt.get("observations") if isinstance(receipt.get("observations"), dict) else {}
            rule_context = dict(context)
            rule_context.update({
                "base_dir": base_dir,
                "verification_level": verification_level,
                "receipt": receipt,
                "observations": observations,
                "required_kinds": contract.required_kinds,
                "expected_source_fingerprint": expected_source_fingerprint,
                "all_receipts": receipts,
                "capability_receipts": matching,
            })

            for rule in contract.field_rules:
                value = _lookup_field(receipt, rule.field)
                field_present = value is not _MISSING
                if not field_present and not rule.required:
                    continue
                eval_context = dict(rule_context)
                eval_context["field_present"] = field_present
                eval_context["field"] = rule.field
                actual = None if value is _MISSING else value
                passed, predicate_finding = evaluate_predicate(rule.predicate, actual, context=eval_context)
                if not passed:
                    receipt_valid = False
                    saw_semantic_invalid = True
                    finding = predicate_finding or Finding(
                        code=f"PREDICATE_{rule.predicate.predicate_kind.value}_FAILED",
                        severity="ERROR",
                        message="Predicate failed without detail",
                    )
                    # Copy through constructor so field/execution attribution is never lost.
                    findings.append(Finding(
                        code=finding.code,
                        severity=finding.severity,
                        message=(rule.description or finding.message),
                        field=rule.field,
                        expected=finding.expected,
                        actual=finding.actual if field_present else "<missing>",
                        execution_id=receipt.get("execution_id"),
                    ))

            for cross_rule in contract.cross_field_rules:
                try:
                    cross_ok, cross_message = cross_rule.check(observations, rule_context)
                except Exception as exc:
                    cross_ok, cross_message = False, f"cross-field rule raised {type(exc).__name__}: {exc}"
                    findings.append(Finding(
                        code="INTERNAL_ERROR",
                        severity="ERROR",
                        message=cross_message,
                        field=cross_rule.name,
                        execution_id=receipt.get("execution_id"),
                    ))
                if not cross_ok:
                    receipt_valid = False
                    saw_semantic_invalid = True
                    findings.append(Finding(
                        code=f"CROSS_FIELD_RULE_FAILED:{cross_rule.name}",
                        severity=cross_rule.severity,
                        message=cross_message or cross_rule.description or "Cross-field invariant failed",
                        field=cross_rule.name,
                        execution_id=receipt.get("execution_id"),
                    ))

            artifacts_valid, artifact_findings, local_private_blocked = _evaluate_artifacts(
                contract, receipt, base_dir=base_dir, verification_level=verification_level
            )
            findings.extend(artifact_findings)
            if not artifacts_valid:
                receipt_valid = False
                if local_private_blocked:
                    saw_local_private_blocked = True
                else:
                    saw_artifact_invalid = True

            if receipt_valid:
                valid_successful.append(receipt)

        evidence_integrity_failure = bool(
            saw_schema_invalid or saw_semantic_invalid or saw_artifact_invalid or conflicting_ids
        )
        if evidence_integrity_failure:
            # Invalid evidence is never silently dropped merely because enough other
            # receipts passed. Complete-denominator accounting requires the integrity
            # failure to dominate the gate outcome.
            status = "INVALID_EVIDENCE"
        elif len(valid_successful) >= contract.min_receipts:
            status = "PASS"
        elif valid_successful:
            status = "PARTIAL"
            findings.append(Finding(
                code="REQUIRED_POPULATION_INCOMPLETE",
                severity="ERROR",
                message="Valid evidence exists but does not meet the minimum population requirement",
                expected=contract.min_receipts,
                actual=len(valid_successful),
            ))
        elif saw_schema_invalid or saw_semantic_invalid or saw_artifact_invalid or conflicting_ids:
            status = "INVALID_EVIDENCE"
        elif saw_incompatible:
            status = "INCOMPATIBLE_EVIDENCE"
        elif saw_local_private_blocked:
            status = "BLOCKED_DEPENDENCY"
        elif saw_failed_execution:
            status = "FAIL"
        elif saw_blocked_execution:
            status = "BLOCKED_DEPENDENCY"
        else:
            status = "INVALID_EVIDENCE"
            findings.append(Finding(
                code="NO_VALID_SUCCESSFUL_RECEIPT",
                severity="ERROR",
                message="No valid successful receipt satisfied the contract",
                expected=contract.min_receipts,
                actual=0,
            ))

        if valid_successful and len(valid_successful) < contract.min_receipts:
            status = "PARTIAL"

        evaluation = _finalise(
            contract,
            status=status,
            findings=findings,
            verification_level=verification_level,
            receipt_count=receipt_count,
            valid_receipts=valid_successful,
            details={
                "required_min_receipts": contract.min_receipts,
                "duplicate_conflicting_execution_ids": sorted(conflicting_ids),
                "deduplicated_receipt_count": len(deduped),
            },
        )

        if contract.custom_evaluator is not None:
            try:
                custom = contract.custom_evaluator(
                    contract=contract,
                    receipts=valid_successful,
                    all_receipts=matching,
                    evaluation=evaluation,
                    context=context,
                )
                if isinstance(custom, GateEvaluation):
                    base_success = evaluation.status in {"PASS", "PASS_WITH_LIMITATIONS"}
                    custom_success = custom.status in {"PASS", "PASS_WITH_LIMITATIONS"}
                    forbidden_upgrade = (not base_success and custom_success) or (
                        evaluation.status == "PASS_WITH_LIMITATIONS" and custom.status == "PASS"
                    )
                    if forbidden_upgrade:
                        evaluation.findings.append(Finding(
                            code="CUSTOM_EVALUATOR_FORBIDDEN_UPGRADE",
                            severity="ERROR",
                            message="Custom evaluator attempted to upgrade incomplete or invalid evidence to a passing status",
                            expected=evaluation.status,
                            actual=custom.status,
                        ))
                        evaluation.status = "INVALID_EVIDENCE"
                        return evaluation
                    custom.receipt_count = evaluation.receipt_count
                    custom.valid_receipt_count = evaluation.valid_receipt_count
                    custom.execution_ids = list(custom.execution_ids or evaluation.execution_ids)
                    custom.verification_level = verification_level
                    custom.contract_version = contract.version
                    return custom
                if custom is False:
                    evaluation.findings.append(Finding(
                        code="CUSTOM_EVALUATOR_REJECTED",
                        severity="ERROR",
                        message="Contract custom evaluator rejected otherwise structurally valid evidence",
                    ))
                    evaluation.status = "FAIL" if evaluation.status == "PASS" else evaluation.status
            except Exception as exc:
                evaluation.findings.append(Finding(
                    code="INTERNAL_ERROR",
                    severity="ERROR",
                    message=f"Custom evaluator raised {type(exc).__name__}: {exc}",
                ))
                evaluation.status = "INVALID_EVIDENCE"
        return evaluation
    except Exception as exc:
        return GateEvaluation(
            gate_id=contract.gate_id,
            capability=contract.capability,
            status="INVALID_EVIDENCE",
            findings=[Finding(
                code="INTERNAL_ERROR",
                severity="ERROR",
                message=f"Contract evaluation raised {type(exc).__name__}: {exc}",
                actual=traceback.format_exc(limit=5),
            )],
            verification_level=verification_level,
            contract_version=contract.version,
            receipt_count=receipt_count,
            valid_receipt_count=0,
            next_action_on_failure=contract.next_action_on_failure,
        )


def evaluate_contracts(
    contracts: Sequence[CapabilityContract],
    receipts: list[dict[str, Any]],
    **kwargs: Any,
) -> dict[str, Any]:
    """Evaluate a contract suite and compute deterministic suite-level exit semantics."""
    evaluations = [evaluate_contract(contract, receipts, **kwargs) for contract in contracts]
    internal_error = any(any(f.code == "INTERNAL_ERROR" for f in evaluation.findings) for evaluation in evaluations)
    statuses = [evaluation.status for evaluation in evaluations]
    exit_code = resolve_exit_code(statuses, internal_error=internal_error)
    successful = {"PASS", "PASS_WITH_LIMITATIONS", "NOT_APPLICABLE"}
    return {
        "schema_version": 2,
        "gate_count": len(evaluations),
        "status_counts": {status: statuses.count(status) for status in sorted(set(statuses))},
        "all_applicable_mandatory_passed": all(status in successful for status in statuses),
        "exit_code": exit_code,
        "internal_error": internal_error,
        "gates": {evaluation.gate_id: evaluation.to_dict() for evaluation in evaluations},
        "evaluations": [evaluation.to_dict() for evaluation in evaluations],
    }
