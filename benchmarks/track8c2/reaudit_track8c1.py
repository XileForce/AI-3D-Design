"""Deterministic Track 8C.1 historical-evidence reaudit.

The original Track 8C.1 registry and reports are immutable inputs.  This module
never edits them and never supplies corrected verdicts itself: gate verdicts are
produced only by the current independent contract evaluator, while population and
metric corrections are produced by the reusable reconstruction functions.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from studio.evidence.capabilities import GATE_A_TO_Z_CONTRACTS, SUBGATE_CONTRACTS
from studio.evidence.reconstruction import (
    reconstruct_optimizer_budget,
    reconstruct_population,
    reconstruct_slicer_aggregation,
    reconstruct_statistics,
)
from studio.evidence.validators import evaluate_contract

REGISTRY_PATH = REPO_ROOT / "reports" / "track8c1_evidence_registry.jsonl"
BASELINE_PATH = REPO_ROOT / "reports" / "track8c2_baseline_reproduction.json"
REAUDIT_PATH = REPO_ROOT / "reports" / "track8c2_track8c1_reaudit.json"
COMPARISON_PATH = REPO_ROOT / "reports" / "track8c2_track8c1_gate_comparison.json"
METRICS_PATH = REPO_ROOT / "reports" / "track8c2_metric_reconstruction.json"
DOC_PATH = REPO_ROOT / "docs" / "TRACK8C2_CORRECTED_ACCEPTANCE.md"


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _load_receipts() -> list[dict[str, Any]]:
    return [json.loads(line) for line in REGISTRY_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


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


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_jsonable(value), indent=2, sort_keys=True) + "\n", encoding="utf-8")


def verify_registry_immutable() -> dict[str, Any]:
    from studio.evidence.registry_digest import inspect_registry_file

    baseline = _load_json(BASELINE_PATH)
    expected = baseline.get("registry_sha256")
    inspected = inspect_registry_file(REGISTRY_PATH)
    return {
        "registry_path": str(REGISTRY_PATH),
        "baseline_path": str(BASELINE_PATH),
        "expected_sha256": expected,
        "actual_sha256": inspected["raw_sha256"],
        "canonical_crlf_sha256": inspected["canonical_crlf_sha256"],
        "declared_convention": inspected["declared_convention"],
        "raw_line_endings": inspected["raw_line_endings"],
        "matches_baseline": isinstance(expected, str) and inspected["matches_declared_convention"] and inspected["canonical_crlf_sha256"] == expected,
        "findings": inspected["findings"],
    }


def _brief_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)) or value is None:
        return json.dumps(value)
    if isinstance(value, str):
        return value if len(value) <= 90 else value[:87] + "..."
    if isinstance(value, (list, tuple)):
        return f"{len(value)} items"
    if isinstance(value, dict):
        return f"{len(value)} fields"
    return type(value).__name__


def _evidence_facts(receipts: list[dict[str, Any]], capability: str) -> list[str]:
    facts: list[str] = []
    for receipt in sorted((r for r in receipts if r.get("capability") == capability), key=lambda r: str(r.get("execution_id"))):
        observations = receipt.get("observations") if isinstance(receipt.get("observations"), dict) else {}
        details = []
        for key in sorted(observations):
            if key.endswith("fingerprint") or key.endswith("sha256") or key.endswith("_id"):
                continue
            value = observations[key]
            if isinstance(value, (str, int, float, bool)) or value is None or isinstance(value, list):
                details.append(f"{key}={_brief_value(value)}")
        if details:
            facts.append(f"{receipt.get('execution_id')} [{receipt.get('execution_kind')}/{receipt.get('execution_status')}]: " + ", ".join(details[:8]))
        else:
            facts.append(f"{receipt.get('execution_id')} [{receipt.get('execution_kind')}/{receipt.get('execution_status')}]: receipt present")
    return facts


def _missing_fields(evaluation_dict: dict[str, Any]) -> list[str]:
    missing: list[str] = []
    for finding in evaluation_dict.get("findings", []):
        field = finding.get("field")
        code = finding.get("code", "")
        if finding.get("actual") == "<missing>" or code.startswith("MISSING"):
            label = field if isinstance(field, str) and field else code.lower()
            if label not in missing:
                missing.append(label)
    return missing


def _conflicts(receipts: list[dict[str, Any]], capability: str) -> list[str]:
    rows = [r for r in receipts if r.get("capability") == capability]
    succeeded = [str(r.get("execution_id")) for r in rows if r.get("execution_status") == "SUCCEEDED"]
    failed = [str(r.get("execution_id")) for r in rows if r.get("execution_status") != "SUCCEEDED"]
    if succeeded and failed:
        return [f"failed or non-successful receipt {execution_id} conflicts with treating only successful retries as the population" for execution_id in failed]
    return []


def _recovery_for(status: str, missing: list[str], conflicts: list[str]) -> list[str]:
    if status == "PENDING_REAL_PHYSICAL_PRINT":
        return ["Execute and independently verify one complete real physical print lifecycle before claiming Gate Z."]
    recovery = ["Do not infer current acceptance from historical v1 summary fields or successful-looking retries."]
    if status == "MISSING_EVIDENCE":
        recovery.append("Execute the capability under the contracted execution class and emit a complete schema-v2 receipt.")
    elif status == "INCOMPATIBLE_EVIDENCE":
        recovery.append("Re-execute the capability with current registered source, campaign, protocol, and execution-class compatibility.")
    else:
        recovery.append("Re-execute the capability with complete typed observations and disk-verifiable artifacts; complete the missing fields instead of weakening the contract.")
    if missing:
        recovery.append("Provide these missing independently observed fields: " + ", ".join(missing[:12]) + ("..." if len(missing) > 12 else ""))
    if conflicts:
        recovery.append("Rebuild the full logical-job population, including failed attempts, and reconcile every terminal outcome exactly once.")
    return recovery


def evaluate_historical_gates(receipts: list[dict[str, Any]]) -> dict[str, Any]:
    sanitized: dict[str, Any] = {}
    full_local: dict[str, Any] = {}
    for contract in GATE_A_TO_Z_CONTRACTS:
        san = evaluate_contract(contract, receipts, base_dir=REPO_ROOT, verification_level="SANITIZED_INDEPENDENT_REVIEW").to_dict()
        full = evaluate_contract(contract, receipts, base_dir=REPO_ROOT, verification_level="FULL_LOCAL_VERIFICATION").to_dict()
        sanitized[contract.gate_id] = san
        full_local[contract.gate_id] = full
    subgates: dict[str, Any] = {}
    for contract in SUBGATE_CONTRACTS:
        subgates[contract.gate_id] = {
            "capability": contract.capability,
            "sanitized": evaluate_contract(contract, receipts, base_dir=REPO_ROOT, verification_level="SANITIZED_INDEPENDENT_REVIEW").to_dict(),
            "full_local": evaluate_contract(contract, receipts, base_dir=REPO_ROOT, verification_level="FULL_LOCAL_VERIFICATION").to_dict(),
        }
    return {"sanitized": sanitized, "full_local": full_local, "subgates": subgates}


def build_gate_comparison(receipts: list[dict[str, Any]], evaluations: dict[str, Any]) -> list[dict[str, Any]]:
    acceptance = _load_json(REPO_ROOT / "reports" / "track8c1_acceptance.json")
    original_gates = acceptance.get("gates", {}) if isinstance(acceptance.get("gates"), dict) else {}
    rows: list[dict[str, Any]] = []
    for contract in GATE_A_TO_Z_CONTRACTS:
        gate_id = contract.gate_id
        corrected_eval = evaluations["sanitized"][gate_id]
        full_eval = evaluations["full_local"][gate_id]
        corrected = corrected_eval["status"]
        original = original_gates.get(gate_id, "MISSING_ORIGINAL_VERDICT")
        missing = _missing_fields(corrected_eval)
        conflicts = _conflicts(receipts, contract.capability)
        findings = corrected_eval.get("findings", [])
        primary_reasons = [f"{f.get('code')}: {f.get('message')}" for f in findings[:4]]
        if full_eval["status"] != corrected:
            primary_reasons.append(f"FULL_LOCAL_VERIFICATION differs: {full_eval['status']}")
        rows.append({
            "gate_id": gate_id,
            "capability": contract.capability,
            "original_verdict": original,
            "corrected_verdict": corrected,
            "verdict_changed": original != corrected,
            "evidence_found": _evidence_facts(receipts, contract.capability),
            "evidence_missing": missing,
            "conflicting_evidence": conflicts,
            "reason": "; ".join(primary_reasons) if primary_reasons else "current contract evaluator accepted the evidence",
            "required_recovery": _recovery_for(corrected, missing, conflicts),
            "sanitized_finding_count": len(findings),
            "full_local_verification_status": full_eval["status"],
        })
    return rows


def _engine_from_label(label: Any) -> str:
    if not isinstance(label, str) or "_" not in label:
        return "unknown"
    return label.split("_", 1)[1]


def reconstruct_historical_metrics() -> dict[str, Any]:
    slicing_report = _load_json(REPO_ROOT / "reports" / "track8c1_real_slicing.json")
    raw_slicing_rows = slicing_report.get("results", [])
    slicer_rows = []
    for row in raw_slicing_rows:
        if isinstance(row, dict):
            derived = dict(row)
            derived["logical_job_id"] = row.get("label")
            derived["engine"] = _engine_from_label(row.get("label"))
            slicer_rows.append(derived)
    slicer = reconstruct_slicer_aggregation(slicer_rows, expected_cases=46)
    slicer["unique_stl_count"] = len({row.get("stl") for row in raw_slicing_rows if isinstance(row, dict) and row.get("stl")})
    slicer["unique_stls"] = sorted({str(row.get("stl")) for row in raw_slicing_rows if isinstance(row, dict) and row.get("stl")})
    slicer["smoke_cases"] = len(raw_slicing_rows)
    slicer["expected_case_population"] = 46
    slicer["expected_case_gap"] = 46 - int(slicer.get("logical_jobs", 0))

    handle_report = _load_json(REPO_ROOT / "reports" / "track8c1_handle_regression.json")
    scheduled: list[str] = []
    population_rows: list[dict[str, Any]] = []
    material_outcomes: list[dict[str, Any]] = []
    for case in handle_report.get("cases", []):
        material = str(case.get("material_key"))
        for branch in ("baseline", "alternative"):
            slice_row = case.get(f"{branch}_slice", {}) if isinstance(case.get(f"{branch}_slice"), dict) else {}
            job_id = f"{material}:{branch}"
            scheduled.append(job_id)
            verified = slice_row.get("verified") is True
            population_rows.append({
                "logical_job_id": job_id,
                "status": "SUCCEEDED" if verified else ("UNAVAILABLE" if "unavailable" in str(slice_row.get("error", "")).lower() else "FAILED"),
                "material": material,
                "branch": branch,
                "error": slice_row.get("error"),
            })
        material_outcomes.append({
            "material": case.get("material"),
            "material_key": material,
            "baseline_verified": case.get("baseline_slice", {}).get("verified") is True,
            "alternative_verified": case.get("alternative_slice", {}).get("verified") is True,
            "reported_root_cause_class": case.get("root_cause_class"),
        })
    handle_population = reconstruct_population(scheduled, population_rows)
    alternative_verified = sum(1 for row in material_outcomes if row["alternative_verified"])
    handle = {
        "population_reconstruction": handle_population,
        "material_outcomes": material_outcomes,
        "materials_tested": len(material_outcomes),
        "alternatives_verified": alternative_verified,
        "alternative_verified_fraction": alternative_verified / len(material_outcomes) if material_outcomes else 0.0,
        "reported_root_cause_class": handle_report.get("root_cause_class"),
        "root_cause_contradiction": alternative_verified != len(material_outcomes) and handle_report.get("root_cause_class") == "NEVER_GENERATED",
    }

    confirmation = _load_json(REPO_ROOT / "reports" / "track8c1_optimizer_confirmation.json")
    protocol = _load_json(REPO_ROOT / "reports" / "track8c1_optimizer_protocol.json")
    expense = _load_json(REPO_ROOT / "reports" / "track8c1_matched_expense.json")
    benchmark_path = REPO_ROOT / "benchmarks" / "track8c1" / "run_optimizer_benchmark.py"
    benchmark_source = benchmark_path.read_text(encoding="utf-8")
    reported_stats = {
        "count": confirmation.get("instances"),
        "bootstrap_count": confirmation.get("bootstrap_draws"),
        "expected_families": confirmation.get("families"),
    }
    statistical_reconstruction = reconstruct_statistics([], reported_stats)
    empty_budget_reconstruction = reconstruct_optimizer_budget([])
    main_lines = benchmark_source.splitlines()
    confirmation_call_line = next((i + 1 for i, line in enumerate(main_lines) if "_run_confirmation_6000()" in line and "def " not in line), None)
    protocol_write_line = next((i + 1 for i, line in enumerate(main_lines) if "track8c1_optimizer_protocol.json" in line), None)
    leakage_lines = []
    for i, line in enumerate(main_lines):
        if "spent + c > eb" in line or "spent_c + c > eb" in line:
            context_start = max(0, i - 4)
            context = "\n".join(main_lines[context_start:i + 1])
            leakage_lines.append({"line": i + 1, "statement": line.strip(), "uses_realized_cost_assignment_nearby": "real_c[idx_p]" in context})
    optimizer = {
        "reported_instances": confirmation.get("instances"),
        "reported_families": confirmation.get("families"),
        "reported_per_family": confirmation.get("per_family"),
        "reported_bootstrap_draws": confirmation.get("bootstrap_draws"),
        "raw_outcome_vectors_committed": any(isinstance(confirmation.get(key), list) and len(confirmation.get(key, [])) == confirmation.get("instances") for key in ("outcome_vectors", "raw_cases", "raw_rows", "instances_detail")),
        "diversity_interpretation": "6,000 synthetic objective vectors were generated by reusing 30 fixed candidate pools/geometry feature sets with fresh noise vectors; 6,000 independent manufacturing cases were not executed.",
        "statistical_reconstruction": statistical_reconstruction,
        "budget_reconstruction_without_committed_ledger": empty_budget_reconstruction,
        "hybrid_prefix_shortcut_source_present": "y_leg[:min(budget, len(y_leg))].min()" in benchmark_source,
        "hybrid_prefix_shortcut_source": "hyb_best = float(y_leg[:min(budget, len(y_leg))].min())" if "y_leg[:min(budget, len(y_leg))].min()" in benchmark_source else None,
        "future_cost_leakage_source_detected": bool(leakage_lines) and all(item["uses_realized_cost_assignment_nearby"] for item in leakage_lines),
        "future_cost_leakage_source_lines": leakage_lines,
        "posthoc_protocol_write_detected": confirmation_call_line is not None and protocol_write_line is not None and protocol_write_line > confirmation_call_line,
        "confirmation_call_line": confirmation_call_line,
        "protocol_write_line": protocol_write_line,
        "protocol_frozen_claim": protocol.get("frozen"),
        "expense_rows": expense.get("rows", []),
        "expense_overrun_total": sum(int(row.get("cost_aware_overruns", 0)) for row in expense.get("rows", []) if isinstance(row, dict)),
        "source_path": str(benchmark_path),
    }

    historical = _load_json(REPO_ROOT / "reports" / "track8c1_historical_qualification.json")
    note = str(historical.get("note", ""))
    pending_match = re.search(r"(\d+)\s+historical", note)
    pending_jobs = int(pending_match.group(1)) if pending_match else None
    historical_reconstruction = {
        **{key: historical.get(key) for key in ("verified", "historical_revision", "release_manifest_sha256", "run_track7d3_bench_sha256", "worktree_isolated", "jobs_accounted", "note")},
        "outstanding_historical_jobs_unexecuted": pending_jobs,
        "full_historical_execution_complete": pending_jobs == 0,
    }

    model_comparison = _load_json(REPO_ROOT / "reports" / "track8c1_model_comparison.json")
    vision_execution = _load_json(REPO_ROOT / "reports" / "track8c1_vision_execution.json")
    comparison_models = model_comparison.get("models", [])
    execution_models = vision_execution.get("results", [])
    vision_models = []
    for row in execution_models:
        if isinstance(row, dict):
            vision_models.append({
                "model": row.get("model"),
                "model_digest": row.get("model_digest"),
                "available": row.get("available"),
                "cold_inference_s": row.get("cold_inference_s"),
                "warm_inference_s": row.get("warm_inference_s"),
                "assessment": row.get("warm_assessment", row.get("assessment")),
                "schema_valid": row.get("schema_valid"),
                "consistent": row.get("consistent"),
            })
    unique_frames = {row.get("frame_sha256") for row in execution_models if isinstance(row, dict) and row.get("frame_sha256")}
    vision = {
        "models": vision_models,
        "models_executed": vision_execution.get("models_executed"),
        "model_comparison_matches_execution": comparison_models == execution_models,
        "unique_frame_count": len(unique_frames),
        "single_frame_inference_only": len(unique_frames) <= 1,
        "autonomous_observer_inspection_established": any(isinstance(row, dict) and row.get("automatic_observer_inspection") is True for row in execution_models),
        "calibrated_defect_detection_established": any(isinstance(row, dict) and row.get("defect_detection_calibrated") is True for row in execution_models),
        "honest_interpretation": "The cold/warm timings are real local single-frame inference measurements; they do not establish autonomous observer integration or calibrated defect detection.",
    }

    bed_report = _load_json(REPO_ROOT / "reports" / "track8c1_bed_arrangement.json")
    bed_rows = []
    for row in bed_report.get("results", []):
        if isinstance(row, dict):
            derived = dict(row)
            derived["logical_job_id"] = row.get("label")
            derived["engine"] = _engine_from_label(row.get("label"))
            bed_rows.append(derived)
    bed_reconstruction = reconstruct_slicer_aggregation(bed_rows)

    other = {
        "browser_workflow": _load_json(REPO_ROOT / "reports" / "track8c1_browser_validation.json"),
        "bed_arrangement": {
            "cases_compared": bed_report.get("cases_compared"),
            "note": bed_report.get("note"),
            "reconstruction": bed_reconstruction,
        },
        "advanced_settings": _load_json(REPO_ROOT / "reports" / "track8c1_advanced_settings.json"),
        "http_physical_feedback": _load_json(REPO_ROOT / "reports" / "track8c1_physical_feedback.json"),
    }
    return {
        "slicing": slicer,
        "handle_regression": handle,
        "optimizer": optimizer,
        "historical_qualification": historical_reconstruction,
        "vision": vision,
        "other_workflows": other,
    }


def _status_counts(rows: list[dict[str, Any]], key: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        status = str(row[key])
        counts[status] = counts.get(status, 0) + 1
    return dict(sorted(counts.items()))


def generate_corrected_acceptance_doc(comparison: list[dict[str, Any]], metrics: dict[str, Any], immutable: dict[str, Any]) -> str:
    lines = [
        "# Track 8C.2 Corrected Track 8C.1 Acceptance",
        "",
        "This document is generated from the immutable Track 8C.1 registry and reports by `benchmarks/track8c2/reaudit_track8c1.py`. Corrected verdicts are not editorial overrides: they are the output of the current independent contract evaluator. The original registry and `reports/track8c1_*.json` files are not modified.",
        "",
        f"Registry SHA-256: `{immutable['actual_sha256']}`",
        f"Baseline hash match: `{immutable['matches_baseline']}`",
        "",
        "## A-Z original vs corrected verdicts",
        "",
        "| Gate | Capability | Original | Corrected | Changed |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in comparison:
        lines.append(f"| {row['gate_id']} | `{row['capability']}` | {row['original_verdict']} | {row['corrected_verdict']} | {row['verdict_changed']} |")
    lines.extend([
        "",
        "## 13.1 Evidence-integrity and provenance correction",
        "",
        "Gates A-C relied on schema-v1 receipts whose observations summarized the desired outcome but omitted the stronger independent fields now required by the v2 contracts. Their historical observations remain useful audit facts, but they do not establish the current evidence-integrity, lineage, or mandatory-mutation gates.",
        "",
        "## 13.2 Observer, camera, queue, and deferral correction",
        "",
        "Gates D-G are not promoted from v1 observations. Missing worker identity, chronology, exact queue accounting, occurrence identity, artifact verification, and live/non-synthetic fields must be re-executed and independently observed rather than inferred from terse success booleans.",
        "",
        "## 13.3 Vision operational evidence boundary",
        "",
    ])
    for model in metrics["vision"]["models"]:
        lines.append(f"- `{model['model']}`: cold `{model['cold_inference_s']}` s, warm `{model['warm_inference_s']}` s, assessment `{model['assessment']}`.")
    lines.extend([
        "",
        "These are preserved as real local single-frame inference measurements. They do not establish autonomous observer inspection, temporal inspection, or calibrated defect detection because the historical evidence used one frame and produced `INSUFFICIENT_EVIDENCE` assessments.",
        "",
        "## 13.4 Real-slicing population reconstruction",
        "",
        f"- Smoke rows reconstructed: `{metrics['slicing']['smoke_cases']}`",
        f"- Unique STL probes: `{metrics['slicing']['unique_stl_count']}`",
        f"- Verified outputs: `{metrics['slicing']['verified_output_count']}`",
        f"- Missing estimated print durations: `{metrics['slicing']['missing_duration_count']}`",
        f"- Missing filament measurements: `{metrics['slicing']['missing_material_count']}`",
        f"- Expected-case gap: `{metrics['slicing']['expected_case_gap']}`",
        "",
        "Five successful smoke slices are genuine findings, but they cannot satisfy the full manufacturing population and their null durations/materials are never silently converted to zero.",
        "",
        "## 13.5 Contoured-handle regression correction",
        "",
    ])
    for row in metrics["handle_regression"]["material_outcomes"]:
        lines.append(f"- `{row['material']}`: baseline verified `{row['baseline_verified']}`, alternative verified `{row['alternative_verified']}`.")
    lines.extend([
        "",
        f"Alternatives verified: `{metrics['handle_regression']['alternatives_verified']}/{metrics['handle_regression']['materials_tested']}`. The complete terminal population contradicts the broad `NEVER_GENERATED` interpretation: baseline PLA/PETG sliced, alternatives failed, and PETG HF was unavailable for both branches.",
        "",
        "## 13.6 Optimizer confirmation, expense, and protocol correction",
        "",
        f"- Reported synthetic outcome vectors: `{metrics['optimizer']['reported_instances']}` over `{metrics['optimizer']['reported_families']}` fixed pool/geometry families.",
        f"- Raw outcome vectors committed: `{metrics['optimizer']['raw_outcome_vectors_committed']}`; independent statistical reconstruction validity: `{metrics['optimizer']['statistical_reconstruction']['computational_validity']}` / `{metrics['optimizer']['statistical_reconstruction']['experimental_validity']}`.",
        f"- Hybrid prefix shortcut present: `{metrics['optimizer']['hybrid_prefix_shortcut_source_present']}`.",
        f"- Future-cost stopping source detected: `{metrics['optimizer']['future_cost_leakage_source_detected']}`.",
        f"- Post-hoc protocol write detected: `{metrics['optimizer']['posthoc_protocol_write_detected']}`.",
        "",
        "The confirmation therefore remains a synthetic internal experiment, not an independently valid manufacturing qualification. The protocol artifact was written after execution rather than demonstrably frozen before it.",
        "",
        "## 13.7 Historical Track 7D.3 qualification correction",
        "",
        f"The isolated worktree and hashes were verified, but `{metrics['historical_qualification']['outstanding_historical_jobs_unexecuted']}` historical jobs remained unexecuted. Worktree integrity is not completion of the outstanding manufacturing population.",
        "",
        "## 13.8 Browser, feedback, arrangement, and advanced-settings evidence",
        "",
        "The browser workflow, HTTP physical feedback, bed-arrangement smoke slices, and advanced-settings audit are preserved as narrow findings. They do not overcome missing v2 execution evidence, full population coverage, artifact verification, or cross-field consistency requirements in their corresponding gates.",
        "",
        "## 13.9 Physical-print status and recovery requirements",
        "",
        "Gate Z remains `PENDING_REAL_PHYSICAL_PRINT`. No new physical print was initiated during Track 8C.1, and synthetic, replay, slicer-only, or smoke evidence cannot substitute for a complete physical lifecycle. Recovery requires re-executing incomplete capabilities with complete schema-v2 typed evidence, exact populations, compatible source/protocol identity, disk-verifiable artifacts, and an actual physical print only when deliberately performed.",
        "",
    ])
    return "\n".join(lines)


def run_track8c1_reaudit(*, write: bool = True) -> dict[str, Any]:
    immutable = verify_registry_immutable()
    if not immutable["matches_baseline"]:
        raise RuntimeError(f"immutable Track 8C.1 registry hash mismatch: expected {immutable['expected_sha256']}, got {immutable['actual_sha256']}")
    receipts = _load_receipts()
    evaluations = evaluate_historical_gates(receipts)
    comparison = build_gate_comparison(receipts, evaluations)
    metrics = reconstruct_historical_metrics()
    corrected_counts = _status_counts(comparison, "corrected_verdict")
    original_counts = _status_counts(comparison, "original_verdict")
    result = {
        "schema_version": 1,
        "immutable_registry": immutable,
        "receipt_count": len(receipts),
        "original_status_counts": original_counts,
        "corrected_status_counts": corrected_counts,
        "changed_gate_count": sum(1 for row in comparison if row["verdict_changed"]),
        "gate_count": len(comparison),
        "gate_evaluations": {"sanitized": evaluations["sanitized"], "full_local": evaluations["full_local"]},
        "subgate_evaluations": evaluations["subgates"],
        "metric_reconstruction_path": str(METRICS_PATH),
        "gate_comparison_path": str(COMPARISON_PATH),
        "corrected_acceptance_doc_path": str(DOC_PATH),
        "notes": [
            "Corrected verdicts are derived only by evaluate_contract; no expected corrected verdict is hardcoded.",
            "Original Track 8C.1 registry and reports are read-only inputs.",
            "Historical successful-looking observations are preserved as evidence facts even when insufficient for current v2 acceptance.",
        ],
    }
    if write:
        _write_json(METRICS_PATH, metrics)
        _write_json(COMPARISON_PATH, comparison)
        _write_json(REAUDIT_PATH, result)
        DOC_PATH.write_text(generate_corrected_acceptance_doc(comparison, metrics, immutable), encoding="utf-8")
    return _jsonable({
        "reaudit": result,
        "comparison": comparison,
        "metrics": metrics,
        "evaluations": evaluations,
    })


def main() -> int:
    result = run_track8c1_reaudit(write=True)
    reaudit = result["reaudit"]
    print(json.dumps({
        "registry_hash_matches": reaudit["immutable_registry"]["matches_baseline"],
        "gate_count": reaudit["gate_count"],
        "changed_gate_count": reaudit["changed_gate_count"],
        "original_status_counts": reaudit["original_status_counts"],
        "corrected_status_counts": reaudit["corrected_status_counts"],
        "slicer_verified_outputs": result["metrics"]["slicing"]["verified_output_count"],
        "slicer_missing_durations": result["metrics"]["slicing"]["missing_duration_count"],
        "handle_alternatives_verified": result["metrics"]["handle_regression"]["alternatives_verified"],
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
