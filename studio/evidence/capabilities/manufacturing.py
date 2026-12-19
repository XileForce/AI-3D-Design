"""Contracts for historical qualification, slicing, settings, and physical print evidence."""

from __future__ import annotations

from studio.evidence.capabilities.common import contract, cr, fr, pcoll, peq, penum, pfalse, pposint, pstr, psubset, ptrue
from studio.evidence.predicates import is_strict_int, is_strict_str

HISTORICAL_REVISION = "7f9213402ca1c98dddb3d78a9ceb285eb34ec211"
ROOT_CAUSES = (
    "NEVER_GENERATED",
    "GENERATED_BUT_FAILED",
    "PREMATURE_STOPPING",
    "RANKING_FAILURE",
    "INSUFFICIENT_EVIDENCE",
    "MATERIAL_INCOMPATIBLE",
    "SLICER_CONFIGURATION",
    "GEOMETRY_DEPENDENCY",
    "DEPENDENCY_REJECTION",
    "UNKNOWN",
)


def _jobs_accounted(obs, receipt):
    return is_strict_int(obs.get("jobs_accounted")) and obs.get("jobs_accounted") >= 222, "jobs_accounted must be a strict integer >= 222"


def _outstanding_complete(obs, receipt):
    required = obs.get("outstanding_jobs_required")
    completed = obs.get("outstanding_jobs_completed")
    return is_strict_int(required) and required == 43 and is_strict_int(completed) and completed == 43, "all 43 outstanding historical jobs must be completed and retained in the denominator"


def _pairwise_cases(obs, receipt):
    total = obs.get("cases_total")
    verified = obs.get("cases_verified")
    if not is_strict_int(total) or total < 41:
        return False, "cases_total is not a strict integer >= 41"
    if verified != total:
        return False, "verified slicing cases do not equal the complete case denominator"
    return True, ""


def _engines_include_pairwise(obs, receipt):
    engines = obs.get("engines_executed")
    return isinstance(engines, list) and "pairwise" in engines, "engines_executed must include pairwise"


def _settings_stage_values(obs, receipt):
    value = obs.get("settings_stage_verified")
    required = {"compiled", "written", "observed_in_artifact", "verified_in_toolpath"}
    if isinstance(value, dict):
        items = {key for key, enabled in value.items() if enabled is True or enabled == "verified"}
    else:
        items = set(value) if isinstance(value, (list, tuple, set)) else set()
    return required.issubset(items), "settings stages must include compiled, written, observed_in_artifact, and verified_in_toolpath"


def _root_cause_supported(obs, receipt):
    cls = obs.get("root_cause_class")
    if cls not in ROOT_CAUSES:
        return False, "root_cause_class is outside the allowed typed enum"
    if obs.get("root_cause_supported_by_trace") is not True:
        return False, "root cause is not supported by an execution trace"
    if cls == "NEVER_GENERATED":
        if obs.get("all_alternative_slices_failed") is True:
            return False, "NEVER_GENERATED cannot be concluded when all alternative slices failed"
        if obs.get("evidence_basis") in {"missing_layer_heights_only", "layer_height_list_membership"}:
            return False, "NEVER_GENERATED cannot be supported only by missing layer-height list membership"
    return True, ""


def _feature_statuses(obs, receipt):
    statuses = obs.get("per_feature_statuses")
    audited = obs.get("features_audited")
    if not isinstance(statuses, dict) or not statuses:
        return False, "per-feature statuses are missing or empty"
    if not is_strict_int(audited) or audited <= 0 or len(statuses) != audited:
        return False, "features_audited does not reconstruct the per-feature status denominator"
    if any(not is_strict_str(k) or not k or not is_strict_str(v) or not v.strip() for k, v in statuses.items()):
        return False, "an audited feature lacks an individual non-empty typed classification"
    return True, ""


def _physical_lifecycle(obs, receipt):
    transitions = obs.get("lifecycle_transitions")
    if not isinstance(transitions, list) or not transitions:
        return False, "lifecycle transitions are missing"
    names = set()
    for item in transitions:
        if isinstance(item, str):
            names.add(item.lower())
        elif isinstance(item, dict):
            value = item.get("event") or item.get("type") or item.get("state")
            if isinstance(value, str):
                names.add(value.lower())
    has_start = bool(names & {"start", "started", "print_started", "job_started"})
    has_terminal = bool(names & {"completed", "failed", "cancelled", "canceled", "aborted", "terminal"})
    return has_start and has_terminal, "lifecycle must contain both a start event and a terminal event"


GATE_Q = contract(
    "Q", "historical_7d3_qualification", "Historical Track 7D.3 qualification",
    kinds=("REAL_SLICER",),
    fields=(
        fr("historical_revision", peq(HISTORICAL_REVISION)),
        fr("historical_source_verified", ptrue()),
        fr("historical_engine_executed", ptrue()),
        fr("outstanding_jobs_required", peq(43)),
        fr("outstanding_jobs_completed", peq(43)),
        fr("jobs_accounted", pposint()),
        fr("historical_artifacts_verified", ptrue()),
    ),
    cross=(cr("historical_job_denominator", _outstanding_complete), cr("jobs_accounted_minimum", _jobs_accounted)),
    scope="A git worktree existence check alone cannot qualify the historical engine population.",
)

GATE_R = contract(
    "R", "real_slicing_pairwise", "Real slicer pairwise qualification",
    kinds=("REAL_SLICER",),
    fields=(
        fr("engines_executed", pcoll()),
        fr("cases_total", pposint()),
        fr("cases_verified", pposint()),
        fr("algorithm_selected_candidates", ptrue()),
        fr("manual_override_substituted", pfalse()),
        fr("missing_duration_count", peq(0)),
        fr("missing_material_count", peq(0)),
    ),
    cross=(cr("complete_pairwise_denominator", _pairwise_cases), cr("pairwise_engine_executed", _engines_include_pairwise)),
)

REAL_SLICING_SMOKE = contract(
    "R_SMOKE", "real_slicing_smoke", "Real slicer smoke execution",
    kinds=("REAL_SLICER",),
    fields=(
        fr("slices_attempted", pposint()),
        fr("slices_succeeded", pposint()),
        fr("smoke_scope_disclosed", ptrue()),
        fr("manual_parameters_disclosed", ptrue()),
    ),
    scope="Honest smoke-test contract only; it never satisfies the pairwise qualification denominator of Gate R.",
)

GATE_S = contract(
    "S", "effective_settings_verification", "Effective slicing settings verification",
    kinds=("REAL_SLICER",),
    fields=(
        fr("artifacts_verified", pposint()),
        fr("settings_stage_verified", pcoll()),
        fr("generic_slice_ok_only", pfalse()),
    ),
    cross=(cr("complete_settings_stages", _settings_stage_values),),
)

GATE_T = contract(
    "T", "contoured_handle_regression", "Contoured handle slicing regression",
    kinds=("REAL_SLICER",),
    fields=(
        fr("materials_tested", pcoll()),
        fr("standard_reference_executed", ptrue()),
        fr("hybrid_executed", ptrue()),
        fr("counterfactual_evidence_present", ptrue()),
        fr("failed_slices_retained", ptrue()),
        fr("root_cause_class", penum(*ROOT_CAUSES)),
        fr("root_cause_supported_by_trace", ptrue()),
    ),
    cross=(cr("materials_tested_typed_list", lambda obs, receipt: (
        isinstance(obs.get("materials_tested"), list) and bool(obs.get("materials_tested"))
        and all(is_strict_str(material) and material.strip() for material in obs.get("materials_tested")),
        "materials_tested must be a non-empty list of material names",
    )), cr("root_cause_counterfactual_support", _root_cause_supported)),

)

GATE_U = contract(
    "U", "f1_typed_rejection", "F-1 typed rejection classification",
    kinds=("REAL_SLICER", "INTEGRATION_TEST"),
    fields=(
        fr("typed_rejections_verified", ptrue()),
        fr("real_geometry_evaluated", ptrue()),
        fr("dependency_rejections_excluded_from_expected", ptrue()),
        fr("all_rejection_rows_accounted", ptrue()),
    ),
    scope="Unit-test-only classifier evidence cannot satisfy full real-geometry F-1 qualification.",
)

GATE_V = contract(
    "V", "bed_arrangement", "Bed arrangement comparison",
    kinds=("REAL_SLICER",),
    fields=(
        fr("cases_compared", pposint()),
        fr("real_footprint_data_used", ptrue()),
        fr("alternative_layout_compared", ptrue()),
        fr("clearance_evaluated", ptrue()),
        fr("plate_bounds_checked", ptrue()),
        fr("nozzle_constraints_checked", ptrue()),
    ),
    cross=(cr("minimum_two_bed_cases", lambda obs, receipt: (is_strict_int(obs.get("cases_compared")) and obs.get("cases_compared") >= 2, "cases_compared must be >= 2")),),
)

GATE_W = contract(
    "W", "advanced_settings", "Advanced slicer settings audit",
    kinds=("REAL_SLICER",),
    fields=(
        fr("features_audited", pposint()),
        fr("per_feature_statuses", pcoll()),
        fr("single_feature_overgeneralized", pfalse()),
    ),
    cross=(cr("per_feature_denominator", _feature_statuses),),
)

GATE_Z = contract(
    "Z", "real_physical_print_lifecycle", "Real physical print lifecycle",
    kinds=("PHYSICAL_MANUFACTURING",),
    fields=(
        fr("manual_job_initiated", ptrue()),
        fr("occurrence_id", pstr()),
        fr("lifecycle_transitions", pcoll()),
        fr("persisted_outcome_verified", ptrue()),
        fr("evidence_classification", peq("PHYSICAL_MANUFACTURING")),
    ),
    cross=(cr("physical_lifecycle_terminal", _physical_lifecycle),),
    pending="PENDING_REAL_PHYSICAL_PRINT",
    next_action="Schedule and complete a manually initiated physical print, then persist its lifecycle outcome.",
)

MANUFACTURING_CONTRACTS = (
    GATE_Q, GATE_R, GATE_S, GATE_T, GATE_U, GATE_V, GATE_W, GATE_Z, REAL_SLICING_SMOKE,
)
