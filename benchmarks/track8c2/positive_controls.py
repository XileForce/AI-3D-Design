"""Track 8C.2 positive controls executed through the production contract verifier."""

from __future__ import annotations

import copy
import hashlib
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from studio.evidence.capabilities import (
    GATE_A, GATE_B, GATE_C, GATE_D, GATE_E, GATE_E1, GATE_E2, GATE_E3, GATE_E4, GATE_E5,
    GATE_F, GATE_G, GATE_H, GATE_H1, GATE_H2, GATE_H3, GATE_H4, GATE_H5, GATE_H6, GATE_H7,
    GATE_I, GATE_J, GATE_K, GATE_L, GATE_M, GATE_N, GATE_O, GATE_P, GATE_Q, GATE_R,
    GATE_S, GATE_T, GATE_U, GATE_V, GATE_W, GATE_X, GATE_Y, GATE_Z, REAL_SLICING_SMOKE,
)
from studio.evidence.capabilities.manufacturing import HISTORICAL_REVISION
from studio.evidence.validators import evaluate_contract


def artifact_file(base_dir: Path, name: str, content: bytes) -> dict[str, Any]:
    path = base_dir / name
    path.write_bytes(content)
    return {"path": name, "sha256": hashlib.sha256(content).hexdigest()}


def receipt_for(contract, observations: dict[str, Any], *, execution_id: str | None = None,
                artifacts: list[dict[str, Any]] | None = None, limitations: list[str] | None = None,
                status: str = "SUCCEEDED", campaign_id: str = "campaign-control") -> dict[str, Any]:
    return {
        "schema_version": 2,
        "execution_id": execution_id or f"{contract.gate_id.lower()}-control-exec",
        "campaign_id": campaign_id,
        "capability": contract.capability,
        "execution_kind": contract.required_kinds[0],
        "producer": {"name": "track8c2-positive-control", "version": "1.0"},
        "source_revision": "control-revision",
        "source_fingerprint": "control-source-fp",
        "configuration_fingerprint": "control-config-fp",
        "input_fingerprint": "control-input-fp",
        "environment_fingerprint": "control-env-fp",
        "backend_fingerprint": "control-backend-fp",
        "started_at_utc": "2026-01-01T00:00:00Z",
        "finished_at_utc": "2026-01-01T00:00:01Z",
        "execution_status": status,
        "observations": copy.deepcopy(observations),
        "artifact_references": copy.deepcopy(artifacts or []),
        "parent_execution_ids": [],
        "limitations": list(limitations or []),
        "failure_details": None if status == "SUCCEEDED" else {"reason": "intentional positive-control execution failure"},
    }


def v1_receipt_for(contract, observations: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "execution_id": "v1-control-exec",
        "campaign_id": "campaign-control",
        "capability": contract.capability,
        "execution_kind": contract.required_kinds[0],
        "started_at_utc": "2026-01-01T00:00:00Z",
        "finished_at_utc": "2026-01-01T00:00:01Z",
        "source_revision": "control-revision",
        "source_fingerprint": "control-source-fp",
        "configuration_fingerprint": "control-config-fp",
        "input_fingerprint": "control-input-fp",
        "environment_fingerprint": "control-env-fp",
        "backend_fingerprint": "control-backend-fp",
        "execution_status": "SUCCEEDED",
        "observations": copy.deepcopy(observations),
        "artifacts": [],
        "validation_results": [],
        "failure_reason": None,
        "limitations": [],
    }


def valid_observations(base_dir: Path) -> dict[str, tuple[Any, dict[str, Any], list[dict[str, Any]]]]:
    from io import BytesIO

    from PIL import Image

    image_buffer = BytesIO()
    Image.new("RGB", (64, 48), color=(32, 96, 160)).save(image_buffer, format="JPEG")
    jpeg_bytes = image_buffer.getvalue()
    frame = artifact_file(base_dir, "frame.jpg", jpeg_bytes)
    raw = artifact_file(base_dir, "frame.raw", b"raw")
    response = artifact_file(base_dir, "response.json", b"{}")
    sha = "a" * 64
    return {
        "A": (GATE_A, {"typed_validation_active": True, "presence_only_removed": True, "unconditional_pass_paths": 0, "hardcoded_booleans_removed": True, "registered_execution_sources": ["studio/evidence"]}, []),
        "B": (GATE_B, {"source_fingerprint": "source", "input_fingerprint": "input", "configuration_fingerprint": "config", "lineage_verified": True, "conflicting_duplicates": 0}, []),
        "C": (GATE_C, {"mutations_registered": 4, "mutations_attempted": 4, "mutations_executed": 4, "mutations_detected": 4, "mutations_undetected": 0, "unexpected_exceptions": 0}, []),
        "D": (GATE_D, {"worker_started": True, "heartbeat_verified": True, "worker_stopped": True, "worker_healthy": True, "read_only": True, "printer_commands_issued": 0, "worker_pid": 1234, "worker_id": "worker-1", "heartbeat_worker_id": "worker-1", "worker_started_at_utc": "2026-01-01T00:00:00Z", "heartbeat_at_utc": "2026-01-01T00:00:01Z", "worker_stopped_at_utc": "2026-01-01T00:00:02Z", "heartbeat_age_s": 1.5}, []),
        "E": (GATE_E, {"captured": True, "frame_sha256": frame["sha256"], "width": 64, "height": 48, "size_bytes": len(jpeg_bytes), "capture_classification": "live_chamber", "is_synthetic": False, "occurrence_id": "occ-1"}, [frame]),
        "F": (GATE_F, {"survived_restart": True, "completed_exactly_once": True, "jobs_inserted": 3, "jobs_persisted": 3, "jobs_reconstructed_after_restart": 3, "jobs_completed": 3, "duplicate_results": 0}, []),
        "G": (GATE_G, {"deferred_while_gaming": True, "resumed_after_clear": True, "dropped_frames": 0, "logical_results_count": 1, "gaming_enabled_at_utc": "2026-01-01T00:00:00Z", "inspection_received_at_utc": "2026-01-01T00:00:01Z", "deferred_at_utc": "2026-01-01T00:00:02Z", "gaming_cleared_at_utc": "2026-01-01T00:00:03Z", "completed_at_utc": "2026-01-01T00:00:04Z"}, []),
        "H": (GATE_H, {"model": "local-vlm", "model_digest": "m" * 64, "response_sha256": response["sha256"], "inference_s": 1.25, "schema_valid": True, "assessment": "NO_OBVIOUS_VISIBLE_FAILURE", "frame_sha256": "b" * 64}, [response]),
        "I": (GATE_I, {"concurrent_requests": 4, "all_succeeded": True, "http_statuses": [200, 200, 200, 200], "unique_physical_print_ids": 1, "single_logical_record": True, "distinct_occurrences_distinct_ids": True, "production_http_router_used": True, "database_transaction_verified": True, "custom_test_http_handler_used": False, "direct_python_service_call": False}, []),
        "J": (GATE_J, {"engine": "chromium", "steps_completed": ["open", "ui_interact", "submit", "endpoint_executed", "persisted", "retry_verified", "history_retrieved", "observer_controls_verified"], "page_errors": [], "retry_idempotent_single_id": True, "persisted_history_count": 1, "production_server_used": True, "production_js_ui_exercised": True, "observer_controls_verified": True, "custom_simple_http_handler_used": False, "raw_fetch_evaluate_used": False}, []),
        "K": (GATE_K, {"real_generators_invoked": ["uniform", "latin_hypercube"], "capacities": [1, 2, 4], "unique_configurations_verified": True, "eligibility_checked": True, "candidate_pool_ids": ["pool-1"], "oracle_prefix_truncation_used": False}, []),
        "L": (GATE_L, {"hybrid_actual_invoked": True, "registered_algorithm_id": "hybrid_current", "algorithm_source_fingerprint": "source-sha", "execution_trace_verified": True, "evaluation_sequence": ["c1", "c2"], "selected_candidate_id": "c2", "first_k_prefix_shortcut_used": False}, []),
        "M": (GATE_M, {"budgets": [4, 8], "reference_evaluation_counts": [4, 8], "reference_hybrid_executed": True, "reference_eval_counts_observed": True, "candidate_pool_compatible": True, "incompatible_rows_retained": True, "fixed_six_trial_proxy_used": False}, []),
        "N": (GATE_N, {"expense_budgets_s": [10.0, 20.0], "chronological_ledger_present": True, "future_cost_leakage_detected": False, "overrun_policy_verified": True, "uses_observable_pred_cost": True, "budget_id": "budget-control-1", "max_budget_s": 20.0, "overrun_policy": "first_eval_allowed", "overrun_classified": False, "cost_ledger": [{"cost_s": 2.0, "cumulative_spent_s": 2.0}, {"cost_s": 3.0, "cumulative_spent_s": 5.0}]}, []),
        "O": (GATE_O, {"quantities": [1, 5], "quantity_entered_before_selection": True, "quantity_scope_class": "manufacturing_planning", "preparation_amortization_verified": True}, []),
        "P": (GATE_P, {"instances": 6000, "families": 30, "bootstrap_draws": 2000, "protocol_frozen_before_execution": True, "unique_candidate_pools": 30, "unique_manufacturing_inputs": 6000, "seed_isolation_verified": True, "statistical_reconstruction_verified": True}, []),
        "Q": (GATE_Q, {"historical_revision": HISTORICAL_REVISION, "historical_source_verified": True, "historical_engine_executed": True, "outstanding_jobs_required": 43, "outstanding_jobs_completed": 43, "jobs_accounted": 222, "historical_artifacts_verified": True}, []),
        "R": (GATE_R, {"engines_executed": ["track6c", "pairwise"], "cases_total": 41, "cases_verified": 41, "algorithm_selected_candidates": True, "manual_override_substituted": False, "missing_duration_count": 0, "missing_material_count": 0}, []),
        "S": (GATE_S, {"artifacts_verified": 2, "settings_stage_verified": ["compiled", "written", "observed_in_artifact", "verified_in_toolpath"], "generic_slice_ok_only": False}, []),
        "T": (GATE_T, {"materials_tested": ["PLA", "PETG"], "standard_reference_executed": True, "hybrid_executed": True, "counterfactual_evidence_present": True, "failed_slices_retained": True, "root_cause_class": "GENERATED_BUT_FAILED", "root_cause_supported_by_trace": True}, []),
        "U": (GATE_U, {"typed_rejections_verified": True, "real_geometry_evaluated": True, "dependency_rejections_excluded_from_expected": True, "all_rejection_rows_accounted": True}, []),
        "V": (GATE_V, {"cases_compared": 2, "real_footprint_data_used": True, "alternative_layout_compared": True, "clearance_evaluated": True, "plate_bounds_checked": True, "nozzle_constraints_checked": True}, []),
        "W": (GATE_W, {"features_audited": 2, "per_feature_statuses": {"ironing": "verified", "arachne": "rejected"}, "single_feature_overgeneralized": False}, []),
        "X": (GATE_X, {"synthetic_isolated_from_physical": True, "history_influence_enabled": False, "replay_cannot_create_physical_success": True, "model_assessment_not_human_label": True, "no_future_attempt_leakage": True}, []),
        "Y": (GATE_Y, {"production_engine": "track6c", "history_influence_enabled": False, "readonly_printer": True, "experimental_opt_in_verified": True, "printer_control_unavailable_via_observer": True}, []),
        "Z": (GATE_Z, {"manual_job_initiated": True, "occurrence_id": "physical-occ-1", "lifecycle_transitions": ["started", "printing", "completed"], "persisted_outcome_verified": True, "evidence_classification": "PHYSICAL_MANUFACTURING"}, []),
        "E1": (GATE_E1, {"telemetry_received": True, "printer_state": "IDLE", "telemetry_timestamp_utc": "2026-01-01T00:00:00Z", "is_replay": False}, []),
        "E2": (GATE_E2, {"camera_device_opened": True, "raw_frame_acquired": True, "raw_frame_sha256": raw["sha256"], "synthetic_source": False}, [raw]),
        "E3": (GATE_E3, {"decode_succeeded": True, "decoded_width": 10, "decoded_height": 10, "pixel_format": "RGB24", "decode_errors": 0}, []),
        "E4": (GATE_E4, {"frame_persisted": True, "storage_sha256_verified": True, "persisted_path": "frame.raw", "byte_size": 3}, [raw]),
        "E5": (GATE_E5, {"occurrence_id": "occ-1", "capture_occurrence_id": "occ-1", "frame_id": "frame-1", "association_persisted": True}, []),
        "H1": (GATE_H1, {"model_discovered": True, "model_path": "model.gguf", "model_digest": sha, "model_loadable": True}, []),
        "H2": (GATE_H2, {"model": "local-vlm", "execution_completed": True, "inference_s": 0.5, "runtime_backend": "local"}, []),
        "H3": (GATE_H3, {"schema_valid": True, "assessment": "POSSIBLE_ANOMALY", "parse_errors": 0, "response_sha256": sha}, []),
        "H4": (GATE_H4, {"frame_sha256": sha, "live_frame_input_verified": True, "synthetic_frame_input": False, "assessment": "POSSIBLE_ANOMALY"}, []),
        "H5": (GATE_H5, {"observer_triggered": True, "automatic_invocation": True, "manual_invocation": False, "inspection_record_persisted": True}, []),
        "H6": (GATE_H6, {"frames_evaluated": 2, "temporal_sequence_verified": True, "distinct_frame_count": 2}, []),
        "H7": (GATE_H7, {"labeled_physical_validation_population": 20, "frames_evaluated": 20, "physical_labels_verified": True, "calibration_protocol_frozen": True}, []),
        "R_SMOKE": (REAL_SLICING_SMOKE, {"slices_attempted": 5, "slices_succeeded": 5, "smoke_scope_disclosed": True, "manual_parameters_disclosed": True}, []),
    }


def build_controls(base_dir: Path) -> list[dict[str, Any]]:
    controls: list[dict[str, Any]] = []
    for key, (contract, observations, artifacts) in valid_observations(base_dir).items():
        controls.append({
            "control_id": f"valid_{key.lower()}",
            "contract": contract,
            "receipts": [receipt_for(contract, observations, artifacts=artifacts)],
            "expected_status": "PASS",
            "verification_level": "FULL_LOCAL_VERIFICATION",
            "context": {},
            "base_dir": base_dir,
        })
    # Explicit limited-capability controls.
    e_contract, e_obs, e_artifacts = valid_observations(base_dir)["E"]
    controls.append({
        "control_id": "limited_e_private_frame", "contract": e_contract,
        "receipts": [receipt_for(e_contract, e_obs, artifacts=e_artifacts, limitations=["private_frame_kept_local"], execution_id="limited-e-exec")],
        "expected_status": "PASS_WITH_LIMITATIONS", "verification_level": "SANITIZED_INDEPENDENT_REVIEW", "context": {}, "base_dir": base_dir,
    })
    h_contract, h_obs, h_artifacts = valid_observations(base_dir)["H"]
    controls.append({
        "control_id": "limited_h_single_frame", "contract": h_contract,
        "receipts": [receipt_for(h_contract, h_obs, artifacts=h_artifacts, limitations=["single_live_frame_no_defect_labels"], execution_id="limited-h-exec")],
        "expected_status": "PASS_WITH_LIMITATIONS", "verification_level": "FULL_LOCAL_VERIFICATION", "context": {}, "base_dir": base_dir,
    })
    # Legitimately absent future physical print, realistic execution failure, and v1 compatibility.
    controls.append({"control_id": "pending_z_missing_physical", "contract": GATE_Z, "receipts": [], "expected_status": "PENDING_REAL_PHYSICAL_PRINT", "verification_level": "FULL_LOCAL_VERIFICATION", "context": {}, "base_dir": base_dir})
    a_contract, a_obs, _ = valid_observations(base_dir)["A"]
    controls.append({"control_id": "failure_a_execution_failed", "contract": a_contract, "receipts": [receipt_for(a_contract, a_obs, status="FAILED", execution_id="failed-a-exec")], "expected_status": "FAIL", "verification_level": "FULL_LOCAL_VERIFICATION", "context": {}, "base_dir": base_dir})
    b_contract, b_obs, _ = valid_observations(base_dir)["B"]
    controls.append({"control_id": "compatible_v1_provenance", "contract": b_contract, "receipts": [v1_receipt_for(b_contract, b_obs)], "expected_status": "PASS", "verification_level": "FULL_LOCAL_VERIFICATION", "context": {}, "base_dir": base_dir})
    return controls


def run_positive_controls(output_path: Path | None = None) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="track8c2-positive-") as tmp:
        base_dir = Path(tmp)
        rows = []
        for control in build_controls(base_dir):
            evaluation = evaluate_contract(
                control["contract"], copy.deepcopy(control["receipts"]), base_dir=control["base_dir"],
                verification_level=control["verification_level"], context=control["context"],
            )
            rows.append({
                "control_id": control["control_id"],
                "gate_id": control["contract"].gate_id,
                "capability": control["contract"].capability,
                "expected_status": control["expected_status"],
                "actual_status": evaluation.status,
                "passed": evaluation.status == control["expected_status"],
                "finding_codes": [finding.code for finding in evaluation.findings],
            })
        summary = {
            "schema": "ai3d.track8c2.positive_controls.v1",
            "control_count": len(rows),
            "passed_count": sum(1 for row in rows if row["passed"]),
            "all_passed": all(row["passed"] for row in rows),
            "controls": rows,
        }
        output_path = output_path or Path("reports/track8c2_positive_controls.json")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")
        return summary


if __name__ == "__main__":
    result = run_positive_controls()
    print(json.dumps({"control_count": result["control_count"], "passed_count": result["passed_count"], "all_passed": result["all_passed"]}, indent=2))
    raise SystemExit(0 if result["all_passed"] else 1)

