"""Contracts for local vision inference and calibrated visual detection."""

from __future__ import annotations

from studio.evidence.capabilities.common import contract, cr, digest_matches_referenced_artifact, fr, pbool, pcoll, peq, penum, pfalse, pfinite, pposint, prange, pstr, ptrue, sha256_rule
from studio.evidence.invariants import check_cardinality_bound, check_chronological_order, check_parent_child_identity
from studio.evidence.predicates import is_strict_int, is_strict_str

ASSESSMENTS = (
    "INSUFFICIENT_EVIDENCE",
    "NO_OBVIOUS_VISIBLE_FAILURE",
    "POSSIBLE_ANOMALY",
    "REPEATED_ANOMALY",
    "STRONG_VISIBLE_FAILURE_EVIDENCE",
)

_response_sha_field, _response_sha_cross = sha256_rule("response_sha256")
_frame_sha_field, _frame_sha_cross = sha256_rule("frame_sha256")
_model_sha_field, _model_sha_cross = sha256_rule("model_digest")


def _positive_inference_time(obs, receipt):
    return isinstance(obs.get("inference_s"), (int, float)) and not isinstance(obs.get("inference_s"), bool) and obs.get("inference_s") > 0, "inference_s must be finite and strictly positive"


def _single_frame_limitation_consistent(obs, receipt_or_context):
    receipt = receipt_or_context.get("receipt") if isinstance(receipt_or_context.get("receipt"), dict) else receipt_or_context
    limitations = receipt.get("limitations") or []
    if "single_live_frame_no_defect_labels" not in limitations:
        return True, ""
    frames = obs.get("frames_evaluated", 1)
    population = obs.get("labeled_physical_validation_population", 0)
    if frames != 1:
        return False, "single-frame limitation contradicts the evaluated frame count"
    if population not in (0, 1):
        return False, "single-frame/no-label limitation contradicts the labeled validation population"
    if obs.get("defect_labels_present") is True or obs.get("physical_labels_verified") is True:
        return False, "single-frame/no-label limitation contradicts disclosed defect labels"
    return True, ""


def _temporal_cross_field_integrity(obs, receipt):
    frames = obs.get("frames_evaluated")
    distinct = obs.get("distinct_frame_count")
    ok, message = check_cardinality_bound(distinct, frames, subset_label="distinct_frame_count", total_label="frames_evaluated", minimum=2)
    if not ok:
        return False, message

    timestamps = obs.get("frame_timestamps_utc")
    if timestamps is not None:
        if not isinstance(timestamps, list) or len(timestamps) != frames:
            return False, "frame_timestamps_utc cardinality does not match frames_evaluated"
        ok, message = check_chronological_order(timestamps, label="frame_timestamps_utc")
        if not ok:
            return False, message

    frame_ids = obs.get("frame_ids")
    if frame_ids is not None:
        if not isinstance(frame_ids, list) or len(frame_ids) != frames or any(not is_strict_str(value) or not value.strip() for value in frame_ids):
            return False, "frame_ids cardinality or typing does not match frames_evaluated"
        if len(set(frame_ids)) != distinct:
            return False, "frame_ids do not reconstruct distinct_frame_count"

    occurrence_ids = obs.get("frame_occurrence_ids")
    if occurrence_ids is not None:
        if not isinstance(occurrence_ids, list) or len(occurrence_ids) != frames or any(not is_strict_str(value) or not value.strip() for value in occurrence_ids):
            return False, "frame_occurrence_ids cardinality or typing does not match frames_evaluated"
        parent = obs.get("occurrence_id") or obs.get("capture_occurrence_id") or occurrence_ids[0]
        ok, message = check_parent_child_identity(
            parent,
            frame_ids if frame_ids is not None else [f"frame-{index}" for index in range(frames)],
            child_parent_id=occurrence_ids,
            parent_label="capture occurrence",
            child_label="frame identity",
        )
        if not ok:
            return False, message
        if len(set(occurrence_ids)) != 1:
            return False, "temporal frames do not belong to a single consistent capture occurrence"
    return True, ""


def _h7_population(obs, receipt):
    population = obs.get("labeled_physical_validation_population")
    frames = obs.get("frames_evaluated")
    labels = obs.get("physical_labels_verified")
    if not is_strict_int(population) or population < 20:
        return False, "H7 requires at least 20 labeled physical validation cases"
    if not is_strict_int(frames) or frames < 20:
        return False, "H7 cannot be established from one image or another sub-20 frame population"
    if labels is not True:
        return False, "physical labels were not independently verified"
    return True, ""


def _model_camera_occurrence_alignment(obs, receipt):
    camera_occurrence = obs.get("camera_occurrence_id", obs.get("capture_occurrence_id"))
    model_occurrence = obs.get("model_occurrence_id", obs.get("occurrence_id"))
    if camera_occurrence is None and model_occurrence is None:
        return True, ""
    return isinstance(camera_occurrence, str) and bool(camera_occurrence.strip()) and camera_occurrence == model_occurrence, "model response occurrence does not match the camera frame occurrence"


GATE_H = contract(
    "H", "vision_inference", "Local vision model inference",
    kinds=("LOCAL_MODEL_INFERENCE",),
    fields=(
        fr("model", pstr()),
        fr("model_digest", pstr()),
        _response_sha_field,
        fr("inference_s", pfinite()),
        fr("schema_valid", ptrue()),
        fr("assessment", penum(*ASSESSMENTS)),
        _frame_sha_field,
    ),
    cross=(_response_sha_cross, _frame_sha_cross, cr("inference_time_positive", _positive_inference_time), cr("response_digest_matches_artifact", digest_matches_referenced_artifact("response_sha256")), cr("single_frame_limitation_consistent", _single_frame_limitation_consistent), cr("model_camera_occurrence_alignment", _model_camera_occurrence_alignment)),
    require_artifact=True,
    allow_limitations=True,
    allowed_limitations=("single_live_frame_no_defect_labels",),
)

GATE_H1 = contract(
    "H1", "vision_model_discovery", "Vision model discovery",
    kinds=("LOCAL_MODEL_INFERENCE", "INTEGRATION_TEST"),
    fields=(
        fr("model_discovered", ptrue()),
        fr("model_path", pstr()),
        fr("model_digest", pstr()),
        fr("model_loadable", ptrue()),
    ),
    cross=(_model_sha_cross,),
)

GATE_H2 = contract(
    "H2", "vision_model_execution", "Vision model execution",
    kinds=("LOCAL_MODEL_INFERENCE",),
    fields=(
        fr("model", pstr()),
        fr("execution_completed", ptrue()),
        fr("inference_s", pfinite()),
        fr("runtime_backend", pstr()),
    ),
    cross=(cr("inference_time_positive", _positive_inference_time),),
)

GATE_H3 = contract(
    "H3", "vision_structured_output", "Vision structured output",
    kinds=("LOCAL_MODEL_INFERENCE",),
    fields=(
        fr("schema_valid", ptrue()),
        fr("assessment", penum(*ASSESSMENTS)),
        fr("parse_errors", peq(0)),
        fr("response_sha256", pstr()),
    ),
    cross=(_response_sha_cross,),
)

GATE_H4 = contract(
    "H4", "vision_camera_inference", "Vision inference over live camera frame",
    kinds=("LOCAL_MODEL_INFERENCE",),
    fields=(
        fr("frame_sha256", pstr()),
        fr("live_frame_input_verified", ptrue()),
        fr("synthetic_frame_input", pfalse(), required=False),
        fr("assessment", penum(*ASSESSMENTS)),
    ),
    cross=(_frame_sha_cross,),
)

GATE_H5 = contract(
    "H5", "vision_automatic_observer_inspection", "Automatic observer vision inspection",
    kinds=("LOCAL_MODEL_INFERENCE", "LIVE_TELEMETRY"),
    fields=(
        fr("observer_triggered", ptrue()),
        fr("automatic_invocation", ptrue()),
        fr("manual_invocation", pfalse(), required=False),
        fr("inspection_record_persisted", ptrue()),
    ),
)

GATE_H6 = contract(
    "H6", "vision_temporal_inspection", "Temporal vision inspection",
    kinds=("LOCAL_MODEL_INFERENCE",),
    fields=(
        fr("frames_evaluated", pposint()),
        fr("temporal_sequence_verified", ptrue()),
        fr("distinct_frame_count", pposint()),
    ),
    cross=(cr("temporal_population_at_least_two", lambda obs, receipt: (
        is_strict_int(obs.get("frames_evaluated")) and obs.get("frames_evaluated") >= 2
        and is_strict_int(obs.get("distinct_frame_count")) and obs.get("distinct_frame_count") >= 2,
        "temporal inspection requires at least two distinct frames",
    )), cr("temporal_cross_field_integrity", _temporal_cross_field_integrity)),
)

GATE_H7 = contract(
    "H7", "vision_calibrated_detection", "Calibrated physical defect detection",
    kinds=("LOCAL_MODEL_INFERENCE",),
    fields=(
        fr("labeled_physical_validation_population", prange(20, None)),
        fr("frames_evaluated", prange(20, None)),
        fr("physical_labels_verified", ptrue()),
    ),
    cross=(cr("h7_population_reconstruction", _h7_population),),
    scope="A single live frame and the single_live_frame_no_defect_labels limitation can never satisfy calibrated detection.",
)

VISION_CONTRACTS = (GATE_H, GATE_H1, GATE_H2, GATE_H3, GATE_H4, GATE_H5, GATE_H6, GATE_H7)
