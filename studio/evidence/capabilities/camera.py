"""Contracts for live camera acquisition, decoding, persistence, and association."""

from __future__ import annotations

from studio.evidence.capabilities.common import contract, cr, digest_matches_referenced_artifact, fr, peq, penum, pfalse, pposint, pstr, ptrue, sha256_rule
from studio.evidence.invariants import check_artifact_declared_actual_equality

_frame_sha_field, _frame_sha_cross = sha256_rule("frame_sha256")
_e2_sha_field, _e2_sha_cross = sha256_rule("raw_frame_sha256")


def _frame_declared_actual_equality(obs, receipt_or_context):
    return check_artifact_declared_actual_equality(obs, receipt_or_context, decode_image=True)


def _persistent_declared_actual_equality(obs, receipt_or_context):
    return check_artifact_declared_actual_equality(
        obs,
        receipt_or_context,
        decode_image=False,
        size_key="byte_size",
        width_key="decoded_width",
        height_key="decoded_height",
        path_key="persisted_path",
    )


def _not_synthetic(obs, receipt):
    return obs.get("is_synthetic") is False, "synthetic or replay imagery cannot satisfy live camera evidence"


def _private_frame_limitation_evaluator(*, contract, receipts, all_receipts, evaluation, context):
    """Restrict private-frame limitations to sanitized review or an explicit scope."""
    if "private_frame_kept_local" not in evaluation.limitations:
        return evaluation
    scoped = bool((context or {}).get("private_frame_limitation_scoped"))
    for receipt in receipts:
        observations = receipt.get("observations") if isinstance(receipt.get("observations"), dict) else {}
        scoped = scoped or observations.get("private_frame_scope_disclosed") is True
    if evaluation.verification_level == "SANITIZED_INDEPENDENT_REVIEW" or scoped:
        return evaluation
    from copy import deepcopy
    from studio.evidence.findings import Finding

    downgraded = deepcopy(evaluation)
    downgraded.status = "INVALID_EVIDENCE"
    downgraded.limitations = []
    downgraded.findings.append(Finding(
        code="PRIVATE_FRAME_LIMITATION_OUT_OF_SCOPE",
        severity="ERROR",
        message="private_frame_kept_local is admissible only during sanitized independent review or within an explicitly disclosed scope",
        field="limitations",
        actual=["private_frame_kept_local"],
    ))
    return downgraded


def _occurrence_association(obs, receipt):
    occ = obs.get("occurrence_id")
    captured_occ = obs.get("capture_occurrence_id", occ)
    return isinstance(occ, str) and bool(occ.strip()) and occ == captured_occ, "frame occurrence association is absent or inconsistent"


GATE_E = contract(
    "E", "live_camera", "Live camera frame capture",
    kinds=("LIVE_CAMERA",),
    fields=(
        fr("captured", ptrue()),
        _frame_sha_field,
        fr("width", pposint()),
        fr("height", pposint()),
        fr("size_bytes", pposint()),
        fr("capture_classification", penum("active_print", "idle_chamber", "live_chamber")),
        fr("is_synthetic", pfalse()),
        fr("occurrence_id", pstr()),
    ),
    cross=(_frame_sha_cross, cr("not_synthetic", _not_synthetic), cr("frame_digest_matches_artifact", digest_matches_referenced_artifact("frame_sha256")), cr("frame_declared_actual_equality", _frame_declared_actual_equality)),
    require_artifact=True,
    allow_limitations=True,
    allowed_limitations=("private_frame_kept_local",),
    custom_evaluator=_private_frame_limitation_evaluator,
)

GATE_E1 = contract(
    "E1", "live_telemetry", "Live printer telemetry",
    kinds=("LIVE_TELEMETRY",),
    fields=(
        fr("telemetry_received", ptrue()),
        fr("printer_state", pstr()),
        fr("telemetry_timestamp_utc", pstr()),
        fr("is_replay", pfalse(), required=False),
    ),
)

GATE_E2 = contract(
    "E2", "real_camera_acquisition", "Real camera acquisition",
    kinds=("LIVE_CAMERA",),
    fields=(
        fr("camera_device_opened", ptrue()),
        fr("raw_frame_acquired", ptrue()),
        _e2_sha_field,
        fr("synthetic_source", pfalse(), required=False),
    ),
    cross=(_e2_sha_cross, cr("raw_frame_digest_matches_artifact", digest_matches_referenced_artifact("raw_frame_sha256"))),
    require_artifact=True,
)

GATE_E3 = contract(
    "E3", "valid_image_decoding", "Valid image decoding",
    kinds=("LIVE_CAMERA", "INTEGRATION_TEST"),
    fields=(
        fr("decode_succeeded", ptrue()),
        fr("decoded_width", pposint()),
        fr("decoded_height", pposint()),
        fr("pixel_format", pstr()),
        fr("decode_errors", peq(0)),
    ),
)

GATE_E4 = contract(
    "E4", "persistent_camera_storage", "Persistent camera storage",
    kinds=("LIVE_CAMERA", "INTEGRATION_TEST"),
    fields=(
        fr("frame_persisted", ptrue()),
        fr("storage_sha256_verified", ptrue()),
        fr("persisted_path", pstr()),
        fr("byte_size", pposint()),
    ),
    cross=(cr("persistent_declared_actual_equality", _persistent_declared_actual_equality),),
    require_artifact=True,
)

GATE_E5 = contract(
    "E5", "frame_occurrence_association", "Frame occurrence association",
    kinds=("LIVE_CAMERA", "INTEGRATION_TEST"),
    fields=(
        fr("occurrence_id", pstr()),
        fr("frame_id", pstr()),
        fr("association_persisted", ptrue()),
    ),
    cross=(cr("occurrence_association_consistent", _occurrence_association),),
)

CAMERA_CONTRACTS = (GATE_E, GATE_E1, GATE_E2, GATE_E3, GATE_E4, GATE_E5)
