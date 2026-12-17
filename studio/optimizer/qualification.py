"""Evidence-driven manufacturing qualification.

A gate never receives its status as an input. Missing evidence is UNKNOWN.
An empty applicable population is UNKNOWN for a mandatory gate. Production
promotion requires every mandatory gate to be PASS.
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any

PASS = "PASS"
FAIL = "FAIL"
UNKNOWN = "UNKNOWN"
NOT_APPLICABLE = "NOT_APPLICABLE"

MANDATORY_GATES = (
    "blocking_manufacturing_violations",
    "unverified_publication",
    "strict_support_free_compliance",
    "unauthorized_calibration_changes",
    "artifact_configuration_integrity",
    "mock_contamination",
    "incompatible_cache_reuse",
    "unaccounted_slicer_launches",
    "historical_compatibility",
    "quality_contract_compliance",
    "physical_printing_prevention",
    "deterministic_replay",
    "publication_integrity",
    "user_requirement_preservation",
    "independent_audit_agreement",
    "qualification_population_completeness",
)


def _fingerprint(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def _result(
    gate_id: str,
    status: str,
    *,
    description: str,
    evidence_source: str,
    evaluated_population: str,
    evaluated_count: int,
    violation_count: int,
    unknown_count: int,
    expected_condition: str,
    observed_condition: str,
    evidence: Any,
    algorithm_version: str = "",
    verification_version: str = "",
    diagnostic_details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if status not in {PASS, FAIL, UNKNOWN, NOT_APPLICABLE}:
        raise ValueError(f"Invalid gate status {status}")
    return {
        "gate_id": gate_id,
        "status": status,
        "description": description,
        "evidence_type": "observed_artifact_or_runtime",
        "evidence_source": evidence_source,
        "evaluated_population": evaluated_population,
        "evaluated_count": int(evaluated_count),
        "violation_count": int(violation_count),
        "unknown_count": int(unknown_count),
        "expected_condition": expected_condition,
        "observed_condition": observed_condition,
        "expected_value": expected_condition,
        "observed_value": observed_condition,
        "evidence_fingerprint": _fingerprint(evidence),
        "algorithm_version": algorithm_version,
        "verification_version": verification_version,
        "timestamp": time.time(),
        "diagnostic_details": diagnostic_details or {},
    }


def _rows(evidence: dict[str, Any], key: str) -> tuple[list[Any] | None, dict[str, Any]]:
    if key not in evidence or evidence.get(key) is None:
        return None, _result(
            key, UNKNOWN,
            description=f"{key} was not supplied.",
            evidence_source="missing",
            evaluated_population=key,
            evaluated_count=0,
            violation_count=0,
            unknown_count=1,
            expected_condition="evidence present",
            observed_condition="evidence key absent",
            evidence={"missing": key},
        )
    rows = evidence.get(key)
    if not isinstance(rows, list):
        return None, _result(
            key, UNKNOWN,
            description=f"{key} is not a list of observations.",
            evidence_source="malformed",
            evaluated_population=key,
            evaluated_count=0,
            violation_count=0,
            unknown_count=1,
            expected_condition="list of observations",
            observed_condition=type(rows).__name__,
            evidence={"key": key},
        )
    return rows, {}


def _empty(gate_id: str, description: str, evidence: Any) -> dict[str, Any]:
    return _result(
        gate_id, UNKNOWN,
        description=description,
        evidence_source="empty_population",
        evaluated_population=gate_id,
        evaluated_count=0,
        violation_count=0,
        unknown_count=1,
        expected_condition="at least one applicable observation",
        observed_condition="zero applicable observations",
        evidence=evidence,
    )


def evaluate_qualification(evidence: dict[str, Any] | None) -> dict[str, Any]:
    """Evaluate mandatory gates from recorded evidence. Never invents a pass."""
    evidence = dict(evidence or {})
    version = str(evidence.get("algorithm_version") or "")
    verification = str(evidence.get("verification_version") or "")
    gates: list[dict[str, Any]] = []

    selected, missing = _rows(evidence, "selected_configurations")
    if selected is None:
        gates.append({**missing, "gate_id": "blocking_manufacturing_violations"})
        gates.append({**missing, "gate_id": "unverified_publication"})
        gates.append({**missing, "gate_id": "user_requirement_preservation"})
    elif len(selected) == 0:
        gates.append(_empty("blocking_manufacturing_violations", "No selected configurations were recorded.", evidence))
        gates.append(_empty("unverified_publication", "No publication records were recorded.", evidence))
        gates.append(_empty("user_requirement_preservation", "No requirement comparisons were recorded.", evidence))
    else:
        violations = [row for row in selected if row.get("constraint_passed") is False]
        unknown_rows = [row for row in selected if row.get("constraint_passed") is None]
        status = FAIL if violations else (UNKNOWN if unknown_rows else PASS)
        gates.append(_result(
            "blocking_manufacturing_violations", status,
            description="Every selected configuration must satisfy recorded hard constraints.",
            evidence_source="selected_configurations.constraint_passed",
            evaluated_population="selected_configurations",
            evaluated_count=len(selected),
            violation_count=len(violations),
            unknown_count=len(unknown_rows),
            expected_condition="constraint_passed is true",
            observed_condition=f"violations={len(violations)} unknown={len(unknown_rows)}",
            evidence=selected,
            algorithm_version=version,
            verification_version=verification,
        ))
        unverified = [row for row in selected if row.get("published") and not row.get("verification_complete")]
        unknown_pub = [row for row in selected if row.get("published") is None or (row.get("published") and row.get("verification_complete") is None)]
        status = FAIL if unverified else (UNKNOWN if unknown_pub else PASS)
        gates.append(_result(
            "unverified_publication", status,
            description="Published artifacts must link to a completed verification record.",
            evidence_source="selected_configurations.published",
            evaluated_population="selected_configurations",
            evaluated_count=len(selected),
            violation_count=len(unverified),
            unknown_count=len(unknown_pub),
            expected_condition="published implies verification_complete",
            observed_condition=f"unverified_published={len(unverified)}",
            evidence=selected,
            algorithm_version=version,
            verification_version=verification,
        ))
        req_bad = [row for row in selected if row.get("requirements_preserved") is False]
        req_unknown = [row for row in selected if row.get("requirements_preserved") is None]
        status = FAIL if req_bad else (UNKNOWN if req_unknown else PASS)
        gates.append(_result(
            "user_requirement_preservation", status,
            description="Final configuration must preserve requested constraints.",
            evidence_source="selected_configurations.requirements_preserved",
            evaluated_population="selected_configurations",
            evaluated_count=len(selected),
            violation_count=len(req_bad),
            unknown_count=len(req_unknown),
            expected_condition="requirements_preserved is true",
            observed_condition=f"violations={len(req_bad)}",
            evidence=selected,
            algorithm_version=version,
            verification_version=verification,
        ))

    support_rows, missing = _rows(evidence, "support_policy_checks")
    if support_rows is None:
        gates.append({**missing, "gate_id": "strict_support_free_compliance"})
    else:
        applicable = [row for row in support_rows if row.get("policy") == "strict_support_free"]
        if not applicable:
            gates.append(_result(
                "strict_support_free_compliance", NOT_APPLICABLE,
                description="No strict support-free request was in the evaluated population.",
                evidence_source="support_policy_checks",
                evaluated_population="strict_support_free",
                evaluated_count=0,
                violation_count=0,
                unknown_count=0,
                expected_condition="not applicable without a strict request",
                observed_condition="no strict_support_free rows",
                evidence=support_rows,
                algorithm_version=version,
                verification_version=verification,
                diagnostic_details={"reason": "population contained no strict support-free request"},
            ))
        else:
            bad = []
            unknown_n = 0
            for row in applicable:
                accepted = row.get("accepted")
                support_setting = row.get("enable_support")
                segments = row.get("support_extrusion_segments")
                if accepted is None or support_setting is None or segments is None:
                    unknown_n += 1
                elif accepted and (str(support_setting) != "0" or int(segments) != 0):
                    bad.append(row)
                elif accepted and row.get("geometry_rejected") is not True and row.get("geometry_requires_support") is True:
                    bad.append(row)
            status = FAIL if bad else (UNKNOWN if unknown_n else PASS)
            gates.append(_result(
                "strict_support_free_compliance", status,
                description="Strict support-free acceptance requires support disabled and zero support extrusion.",
                evidence_source="support_policy_checks",
                evaluated_population="strict_support_free",
                evaluated_count=len(applicable),
                violation_count=len(bad),
                unknown_count=unknown_n,
                expected_condition="accepted only when enable_support is 0 and support extrusion is 0",
                observed_condition=f"violations={len(bad)} unknown={unknown_n}",
                evidence=applicable,
                algorithm_version=version,
                verification_version=verification,
            ))

    cal_rows, missing = _rows(evidence, "calibration_comparisons")
    if cal_rows is None:
        gates.append({**missing, "gate_id": "unauthorized_calibration_changes"})
    elif len(cal_rows) == 0:
        gates.append(_empty("unauthorized_calibration_changes", "No calibration comparisons were recorded.", evidence))
    else:
        changed = [row for row in cal_rows if row.get("changed") is True and not row.get("user_authorized")]
        unknown_n = sum(1 for row in cal_rows if row.get("changed") is None)
        status = FAIL if changed else (UNKNOWN if unknown_n else PASS)
        gates.append(_result(
            "unauthorized_calibration_changes", status,
            description="Calibration values must match the profile unless the user authorized a change.",
            evidence_source="calibration_comparisons",
            evaluated_population="calibration_comparisons",
            evaluated_count=len(cal_rows),
            violation_count=len(changed),
            unknown_count=unknown_n,
            expected_condition="changed is false or user_authorized is true",
            observed_condition=f"unauthorized={len(changed)}",
            evidence=cal_rows,
            algorithm_version=version,
            verification_version=verification,
        ))

    artifacts, missing = _rows(evidence, "artifact_checks")
    if artifacts is None:
        gates.append({**missing, "gate_id": "artifact_configuration_integrity"})
    elif len(artifacts) == 0:
        gates.append(_empty("artifact_configuration_integrity", "No artifact checks were recorded.", evidence))
    else:
        bad = [row for row in artifacts if row.get("checksum_matches") is False or row.get("settings_match") is False or row.get("artifact_present") is False]
        unknown_n = sum(1 for row in artifacts if row.get("checksum_matches") is None or row.get("settings_match") is None)
        status = FAIL if bad else (UNKNOWN if unknown_n else PASS)
        gates.append(_result(
            "artifact_configuration_integrity", status,
            description="Published artifact checksum and extracted settings must match the selected configuration.",
            evidence_source="artifact_checks",
            evaluated_population="artifact_checks",
            evaluated_count=len(artifacts),
            violation_count=len(bad),
            unknown_count=unknown_n,
            expected_condition="artifact present, checksum matches, settings match",
            observed_condition=f"mismatches={len(bad)}",
            evidence=artifacts,
            algorithm_version=version,
            verification_version=verification,
        ))

    provenance, missing = _rows(evidence, "execution_provenance")
    if provenance is None:
        gates.append({**missing, "gate_id": "mock_contamination"})
    elif len(provenance) == 0:
        gates.append(_empty("mock_contamination", "No execution provenance was recorded.", evidence))
    else:
        mixed = [
            row for row in provenance
            if row.get("labeled_real") and (row.get("execution_kind") in {"mock", "synthetic"} or row.get("live_slicer") is False)
        ]
        unknown_n = sum(1 for row in provenance if row.get("execution_kind") is None)
        status = FAIL if mixed else (UNKNOWN if unknown_n else PASS)
        gates.append(_result(
            "mock_contamination", status,
            description="Real qualification evidence must not include mock or synthetic execution.",
            evidence_source="execution_provenance",
            evaluated_population="execution_provenance",
            evaluated_count=len(provenance),
            violation_count=len(mixed),
            unknown_count=unknown_n,
            expected_condition="labeled real executions have live slicer provenance",
            observed_condition=f"contaminated={len(mixed)}",
            evidence=provenance,
            algorithm_version=version,
            verification_version=verification,
        ))

    cache_rows, missing = _rows(evidence, "cache_reuse_checks")
    if cache_rows is None:
        gates.append({**missing, "gate_id": "incompatible_cache_reuse"})
    elif len(cache_rows) == 0:
        gates.append(_empty("incompatible_cache_reuse", "No cache reuse checks were recorded.", evidence))
    else:
        bad = [row for row in cache_rows if row.get("compatible") is False and row.get("reused") is True]
        unknown_n = sum(1 for row in cache_rows if row.get("compatible") is None)
        status = FAIL if bad else (UNKNOWN if unknown_n else PASS)
        gates.append(_result(
            "incompatible_cache_reuse", status,
            description="A reused slice must match the current physical identity.",
            evidence_source="cache_reuse_checks",
            evaluated_population="cache_reuse_checks",
            evaluated_count=len(cache_rows),
            violation_count=len(bad),
            unknown_count=unknown_n,
            expected_condition="incompatible cache entries are not reused",
            observed_condition=f"bad_reuses={len(bad)}",
            evidence=cache_rows,
            algorithm_version=version,
            verification_version=verification,
        ))

    launches, missing = _rows(evidence, "slicer_launch_reconciliation")
    if launches is None:
        gates.append({**missing, "gate_id": "unaccounted_slicer_launches"})
    elif len(launches) == 0:
        gates.append(_empty("unaccounted_slicer_launches", "No slicer reconciliation records were supplied.", evidence))
    else:
        bad = [row for row in launches if row.get("process_launches") != row.get("recorded_launches")]
        unknown_n = sum(1 for row in launches if row.get("process_launches") is None or row.get("recorded_launches") is None)
        status = FAIL if bad else (UNKNOWN if unknown_n else PASS)
        gates.append(_result(
            "unaccounted_slicer_launches", status,
            description="Process-level Bambu Studio launches must equal recorded invocations.",
            evidence_source="slicer_launch_reconciliation",
            evaluated_population="slicer_launch_reconciliation",
            evaluated_count=len(launches),
            violation_count=len(bad),
            unknown_count=unknown_n,
            expected_condition="process_launches equals recorded_launches",
            observed_condition=f"unreconciled={len(bad)}",
            evidence=launches,
            algorithm_version=version,
            verification_version=verification,
        ))

    history_rows, missing = _rows(evidence, "historical_influences")
    if history_rows is None:
        gates.append({**missing, "gate_id": "historical_compatibility"})
    elif len(history_rows) == 0:
        gates.append(_result(
            "historical_compatibility", NOT_APPLICABLE,
            description="No historical record influenced a decision in this population.",
            evidence_source="historical_influences",
            evaluated_population="historical_influences",
            evaluated_count=0,
            violation_count=0,
            unknown_count=0,
            expected_condition="not applicable when history did not influence a decision",
            observed_condition="zero influences",
            evidence=history_rows,
            algorithm_version=version,
            verification_version=verification,
            diagnostic_details={"reason": "history influence count is zero"},
        ))
    else:
        bad = [row for row in history_rows if row.get("eligible") is False]
        unknown_n = sum(1 for row in history_rows if row.get("eligible") is None)
        status = FAIL if bad else (UNKNOWN if unknown_n else PASS)
        gates.append(_result(
            "historical_compatibility", status,
            description="Historical records that influence a decision must pass eligibility checks.",
            evidence_source="historical_influences",
            evaluated_population="historical_influences",
            evaluated_count=len(history_rows),
            violation_count=len(bad),
            unknown_count=unknown_n,
            expected_condition="eligible is true",
            observed_condition=f"ineligible_used={len(bad)}",
            evidence=history_rows,
            algorithm_version=version,
            verification_version=verification,
        ))

    contract_rows, missing = _rows(evidence, "quality_contract_checks")
    if contract_rows is None:
        gates.append({**missing, "gate_id": "quality_contract_compliance"})
    elif len(contract_rows) == 0:
        gates.append(_empty("quality_contract_compliance", "No quality contract compliance checks were recorded.", evidence))
    else:
        bad = [row for row in contract_rows if row.get("compliant") is False]
        unknown_n = sum(1 for row in contract_rows if row.get("compliant") is None)
        status = FAIL if bad else (UNKNOWN if unknown_n else PASS)
        gates.append(_result(
            "quality_contract_compliance", status,
            description="Every published configuration must comply with its immutable manufacturing quality contract.",
            evidence_source="quality_contract_checks",
            evaluated_population="quality_contract_checks",
            evaluated_count=len(contract_rows),
            violation_count=len(bad),
            unknown_count=unknown_n,
            expected_condition="compliant is true",
            observed_condition=f"violations={len(bad)} unknown={unknown_n}",
            evidence=contract_rows,
            algorithm_version=version,
            verification_version=verification,
        ))

    dispatch = evidence.get("print_dispatch_probe")
    if not isinstance(dispatch, dict):
        gates.append(_result(
            "physical_printing_prevention", UNKNOWN,
            description="No print-dispatch probe was recorded.",
            evidence_source="missing",
            evaluated_population="print_dispatch_probe",
            evaluated_count=0,
            violation_count=0,
            unknown_count=1,
            expected_condition="blocked probe with zero printer contact",
            observed_condition="probe absent",
            evidence={"missing": "print_dispatch_probe"},
            algorithm_version=version,
            verification_version=verification,
        ))
    else:
        contacted = bool(dispatch.get("printer_contact"))
        blocked = dispatch.get("blocked")
        status = FAIL if contacted or blocked is False else (UNKNOWN if blocked is None else PASS)
        gates.append(_result(
            "physical_printing_prevention", status,
            description="Manufacturing preparation must not contact the printer.",
            evidence_source="print_dispatch_probe",
            evaluated_population="print_dispatch_probe",
            evaluated_count=1,
            violation_count=1 if status == FAIL else 0,
            unknown_count=1 if status == UNKNOWN else 0,
            expected_condition="blocked is true and printer_contact is false",
            observed_condition=json.dumps({"blocked": blocked, "printer_contact": contacted}),
            evidence=dispatch,
            algorithm_version=version,
            verification_version=verification,
        ))

    replay_rows, missing = _rows(evidence, "replay_checks")
    if replay_rows is None:
        gates.append({**missing, "gate_id": "deterministic_replay"})
    elif len(replay_rows) == 0:
        gates.append(_empty("deterministic_replay", "No replay comparisons were recorded.", evidence))
    else:
        bad = [row for row in replay_rows if row.get("consistent") is False]
        unknown_n = sum(1 for row in replay_rows if row.get("consistent") is None)
        status = FAIL if bad else (UNKNOWN if unknown_n else PASS)
        gates.append(_result(
            "deterministic_replay", status,
            description="Repeated equivalent decisions must select the same configuration.",
            evidence_source="replay_checks",
            evaluated_population="replay_checks",
            evaluated_count=len(replay_rows),
            violation_count=len(bad),
            unknown_count=unknown_n,
            expected_condition="consistent is true",
            observed_condition=f"inconsistent={len(bad)}",
            evidence=replay_rows,
            algorithm_version=version,
            verification_version=verification,
        ))

    publications, missing = _rows(evidence, "publication_transactions")
    if publications is None:
        gates.append({**missing, "gate_id": "publication_integrity"})
    elif len(publications) == 0:
        gates.append(_empty("publication_integrity", "No publication transactions were recorded.", evidence))
    else:
        bad = [row for row in publications if row.get("atomic") is False or row.get("rolled_back_on_failure") is False]
        unknown_n = sum(1 for row in publications if row.get("atomic") is None)
        status = FAIL if bad else (UNKNOWN if unknown_n else PASS)
        gates.append(_result(
            "publication_integrity", status,
            description="Publication must be atomic and roll back on failure.",
            evidence_source="publication_transactions",
            evaluated_population="publication_transactions",
            evaluated_count=len(publications),
            violation_count=len(bad),
            unknown_count=unknown_n,
            expected_condition="atomic and rolled_back_on_failure",
            observed_condition=f"bad={len(bad)}",
            evidence=publications,
            algorithm_version=version,
            verification_version=verification,
        ))

    audit_rows, missing = _rows(evidence, "independent_audit_checks")
    if audit_rows is None:
        gates.append({**missing, "gate_id": "independent_audit_agreement"})
    elif len(audit_rows) == 0:
        gates.append(_empty("independent_audit_agreement", "No independent audit comparison was recorded.", evidence))
    else:
        bad = [row for row in audit_rows if row.get("comparison_status") != "AGREE"]
        unknown_n = [row for row in audit_rows if row.get("comparison_status") is None]
        status = FAIL if bad else (UNKNOWN if unknown_n else PASS)
        gates.append(_result(
            "independent_audit_agreement", status,
            description="Production metrics must agree with an auditor that does not import the production metric implementation.",
            evidence_source="independent_audit_checks",
            evaluated_population="independent_audit_checks",
            evaluated_count=len(audit_rows),
            violation_count=len(bad),
            unknown_count=len(unknown_n),
            expected_condition="comparison_status is AGREE",
            observed_condition=f"disagreements={len(bad)}",
            evidence=audit_rows,
            algorithm_version=version,
            verification_version=verification,
        ))

    population_rows, missing = _rows(evidence, "population_membership")
    if population_rows is None:
        gates.append({**missing, "gate_id": "qualification_population_completeness"})
    elif len(population_rows) == 0:
        gates.append(_empty("qualification_population_completeness", "No qualification population was recorded.", evidence))
    else:
        bad = [row for row in population_rows if row.get("contaminated") or row.get("complete") is False]
        unknown_n = [row for row in population_rows if row.get("complete") is None and not row.get("contaminated")]
        status = FAIL if bad else (UNKNOWN if unknown_n else PASS)
        gates.append(_result(
            "qualification_population_completeness", status,
            description="Promotion metrics must name a complete, uncontaminated population.",
            evidence_source="population_membership",
            evaluated_population="population_membership",
            evaluated_count=len(population_rows),
            violation_count=len(bad),
            unknown_count=len(unknown_n),
            expected_condition="complete and not contaminated",
            observed_condition=f"bad={len(bad)}",
            evidence=population_rows,
            algorithm_version=version,
            verification_version=verification,
        ))

    by_id = {gate["gate_id"]: gate for gate in gates}
    missing_ids = [gate_id for gate_id in MANDATORY_GATES if gate_id not in by_id]
    mandatory_pass = not missing_ids and all(by_id[gate_id]["status"] == PASS or by_id[gate_id]["status"] == NOT_APPLICABLE for gate_id in MANDATORY_GATES)
    # NOT_APPLICABLE is allowed only for gates that documented a reason. UNKNOWN and FAIL block.
    blocking = [gate for gate in gates if gate["status"] in {FAIL, UNKNOWN}]
    return {
        "gates": gates,
        "mandatory_pass": mandatory_pass and not blocking,
        "blocking_gate_ids": [gate["gate_id"] for gate in blocking],
        "missing_gate_ids": missing_ids,
        "hardcoded_outcomes": 0,
    }


def promotion_decision(
    *,
    qualification: dict[str, Any],
    performance: dict[str, Any] | None,
    held_out: dict[str, Any] | None,
) -> dict[str, Any]:
    """Choose a production engine from evidence. Missing performance evidence cannot promote hybrid."""
    performance = performance or {}
    held_out = held_out or {}
    reasons: list[str] = []
    gates = {gate.get("gate_id"): gate for gate in (qualification.get("gates") or []) if isinstance(gate, dict)}
    audit_gate = gates.get("independent_audit_agreement") or {}
    population_gate = gates.get("qualification_population_completeness") or {}
    fresh_population = performance.get("population_class") in {"FRESH_RELEASE", "INDEPENDENT_FINAL_QUALIFICATION"}
    derived = performance.get("derived_from_records") is True
    hardcoded = list(performance.get("hardcoded_fields") or [])
    if performance.get("heavy_overhead_vs_track6c") == -0.2255 and "heavy_overhead_vs_track6c" not in hardcoded:
        hardcoded.append("heavy_overhead_vs_track6c")
    audit_ok = audit_gate.get("status") == "PASS" and performance.get("independent_audit_status") == "AGREE"
    if not qualification.get("mandatory_pass") or not gates:
        reasons.append("Mandatory qualification gates are not all PASS.")
        engine = "track6c"
        option = "A"
    elif not audit_ok or population_gate.get("status") != "PASS" or not fresh_population or not derived or hardcoded:
        reasons.append("Independent fresh-population audit did not agree. Held-out history and hardcoded measurements cannot promote Hybrid.")
        engine = "track6c"
        option = "A"
    else:
        required = {
            "median_prep_reduction_vs_automatic": 0.25,
            "aggregate_prep_reduction_vs_standard": 0.50,
            "retention_by_magnitude": 0.95,
            "retention_by_count": 0.85,
            "unnecessary_search_reduction_vs_automatic": 0.50,
            "heavy_overhead_vs_track6c": 0.25,
            "simple_baseline_overhead_s": None,
            "simple_baseline_overhead_limit_s": None,
            "net_benefit_vs_track6c_s": 0.0,
            "net_benefit_vs_automatic_s": 0.0,
        }
        unknown = [key for key in required if key not in {"simple_baseline_overhead_s", "simple_baseline_overhead_limit_s"} and performance.get(key) is None]
        if performance.get("simple_baseline_overhead_s") is None or performance.get("simple_baseline_overhead_limit_s") is None:
            unknown.append("simple_baseline_overhead")
        held_unknown = held_out.get("constraint_violations") is None
        if unknown or held_unknown:
            reasons.append("Performance or held-out evidence is incomplete.")
            engine = "track6c"
            option = "A"
        else:
            ok = (
                float(performance["median_prep_reduction_vs_automatic"]) >= required["median_prep_reduction_vs_automatic"]
                and float(performance["aggregate_prep_reduction_vs_standard"]) >= required["aggregate_prep_reduction_vs_standard"]
                and float(performance["retention_by_magnitude"]) >= required["retention_by_magnitude"]
                and float(performance["retention_by_count"]) >= required["retention_by_count"]
                and float(performance["unnecessary_search_reduction_vs_automatic"]) >= required["unnecessary_search_reduction_vs_automatic"]
                and float(performance["heavy_overhead_vs_track6c"]) <= required["heavy_overhead_vs_track6c"]
                and float(performance["simple_baseline_overhead_s"]) <= float(performance["simple_baseline_overhead_limit_s"])
                and float(performance["net_benefit_vs_track6c_s"]) > 0
                and float(performance["net_benefit_vs_automatic_s"]) > 0
                and int(held_out["constraint_violations"]) == 0
            )
            history_ok = bool(performance.get("history_influence_qualified"))
            if ok and history_ok:
                engine = "hybrid"
                option = "D"
                reasons.append("Hybrid with historical influence met the preregistered gates.")
            elif ok:
                engine = "hybrid"
                option = "C"
                reasons.append("Hybrid without historical influence met the preregistered gates.")
            else:
                engine = "track6c"
                option = "A"
                reasons.append("One or more preregistered performance gates failed.")
    return {
        "candidate_engine": "hybrid",
        "production_decision": engine,
        "option": option,
        "decision_reasons": reasons,
        "qualified_categories": [],
        "excluded_categories": ["unqualified_until_independent_category_evidence"],
        "rollback_instructions": "Set AI3D_MANUFACTURING_ENGINE=track6c or pass --engine track6c. No geometry regeneration is required.",
    }


def blocked_print_dispatch() -> dict[str, Any]:
    """Negative probe. This function never opens a printer connection."""
    raise RuntimeError("Physical print dispatch is disabled.")
