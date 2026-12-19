import copy

from studio.evidence.capabilities import (
    GATE_Q, GATE_R, GATE_S, GATE_T, GATE_U, GATE_V, GATE_W, GATE_Z, REAL_SLICING_SMOKE,
)
from studio.evidence.capabilities.manufacturing import HISTORICAL_REVISION
from studio.evidence.validators import evaluate_contract
from tests.evidence.helpers import receipt_for


def evaluate(contract, observations=None, receipts=None, **kwargs):
    if receipts is None:
        receipts = [receipt_for(contract, observations or {}, **kwargs)]
    return evaluate_contract(contract, receipts)


def _q_valid():
    return {
        "historical_revision": HISTORICAL_REVISION,
        "historical_source_verified": True,
        "historical_engine_executed": True,
        "outstanding_jobs_required": 43,
        "outstanding_jobs_completed": 43,
        "jobs_accounted": 222,
        "historical_artifacts_verified": True,
    }


def test_gate_q_valid_historical_population_passes_and_worktree_check_fails():
    assert evaluate(GATE_Q, _q_valid()).status == "PASS"
    worktree_only = {"historical_revision": HISTORICAL_REVISION, "historical_source_verified": True, "jobs_accounted": 222}
    assert evaluate(GATE_Q, worktree_only).status == "INVALID_EVIDENCE"

    incomplete = _q_valid()
    incomplete["outstanding_jobs_completed"] = 42
    assert evaluate(GATE_Q, incomplete).status == "INVALID_EVIDENCE"


def _r_valid():
    return {
        "engines_executed": ["track6c", "pairwise"],
        "cases_total": 41,
        "cases_verified": 41,
        "algorithm_selected_candidates": True,
        "manual_override_substituted": False,
        "missing_duration_count": 0,
        "missing_material_count": 0,
    }


def test_gate_r_real_pairwise_passes_and_five_smoke_slices_cannot_qualify():
    assert evaluate(GATE_R, _r_valid()).status == "PASS"
    smoke = {
        "engines_executed": ["pairwise"],
        "cases_total": 5,
        "cases_verified": 5,
        "algorithm_selected_candidates": False,
        "manual_override_substituted": True,
        "missing_duration_count": 5,
        "missing_material_count": 5,
    }
    assert evaluate(GATE_R, smoke).status == "INVALID_EVIDENCE"


def test_real_slicing_smoke_contract_evaluates_smoke_honestly():
    obs = {"slices_attempted": 5, "slices_succeeded": 5, "smoke_scope_disclosed": True, "manual_parameters_disclosed": True}
    assert evaluate(REAL_SLICING_SMOKE, obs).status == "PASS"
    assert REAL_SLICING_SMOKE.capability != GATE_R.capability


def test_gate_s_requires_complete_settings_stages():
    valid = {
        "artifacts_verified": 2,
        "settings_stage_verified": ["compiled", "written", "observed_in_artifact", "verified_in_toolpath"],
        "generic_slice_ok_only": False,
    }
    assert evaluate(GATE_S, valid).status == "PASS"
    valid["settings_stage_verified"] = ["compiled", "written"]
    assert evaluate(GATE_S, valid).status == "INVALID_EVIDENCE"


def test_gate_t_rejects_never_generated_from_layer_height_membership_only():
    valid = {
        "materials_tested": ["PLA", "PETG"],
        "standard_reference_executed": True,
        "hybrid_executed": True,
        "counterfactual_evidence_present": True,
        "failed_slices_retained": True,
        "root_cause_class": "GENERATED_BUT_FAILED",
        "root_cause_supported_by_trace": True,
    }
    assert evaluate(GATE_T, valid).status == "PASS"

    unsupported = copy.deepcopy(valid)
    unsupported["root_cause_class"] = "NEVER_GENERATED"
    unsupported["evidence_basis"] = "missing_layer_heights_only"
    assert evaluate(GATE_T, unsupported).status == "INVALID_EVIDENCE"

    unsupported = copy.deepcopy(valid)
    unsupported["root_cause_class"] = "NEVER_GENERATED"
    unsupported["all_alternative_slices_failed"] = True
    assert evaluate(GATE_T, unsupported).status == "INVALID_EVIDENCE"


def test_gates_u_v_w_pass_with_complete_typed_denominators():
    u = {
        "typed_rejections_verified": True,
        "real_geometry_evaluated": True,
        "dependency_rejections_excluded_from_expected": True,
        "all_rejection_rows_accounted": True,
    }
    assert evaluate(GATE_U, u).status == "PASS"

    v = {
        "cases_compared": 2,
        "real_footprint_data_used": True,
        "alternative_layout_compared": True,
        "clearance_evaluated": True,
        "plate_bounds_checked": True,
        "nozzle_constraints_checked": True,
    }
    assert evaluate(GATE_V, v).status == "PASS"
    v["cases_compared"] = 1
    assert evaluate(GATE_V, v).status == "INVALID_EVIDENCE"

    w = {
        "features_audited": 2,
        "per_feature_statuses": {"ironing": "verified", "arachne": "rejected"},
        "single_feature_overgeneralized": False,
    }
    assert evaluate(GATE_W, w).status == "PASS"
    w["features_audited"] = 24
    assert evaluate(GATE_W, w).status == "INVALID_EVIDENCE"


def test_gate_z_missing_is_pending_not_pass_or_fail():
    result = evaluate(GATE_Z, receipts=[])
    assert result.status == "PENDING_REAL_PHYSICAL_PRINT"


def test_gate_z_bare_succeeded_is_rejected_and_real_lifecycle_passes():
    bare = {"manual_job_initiated": True}
    result = evaluate(GATE_Z, bare)
    assert result.status == "INVALID_EVIDENCE"

    valid = {
        "manual_job_initiated": True,
        "occurrence_id": "physical-occ-1",
        "lifecycle_transitions": ["started", "printing", "completed"],
        "persisted_outcome_verified": True,
        "evidence_classification": "PHYSICAL_MANUFACTURING",
    }
    assert evaluate(GATE_Z, valid).status == "PASS"

    no_terminal = copy.deepcopy(valid)
    no_terminal["lifecycle_transitions"] = ["started"]
    assert evaluate(GATE_Z, no_terminal).status == "INVALID_EVIDENCE"
