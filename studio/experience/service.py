"""Record physical feedback and advisory diagnoses. No print is started and no calibration is written."""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path
from typing import Any

_FEEDBACK_LOCK = threading.RLock()

from studio.experience.diagnostics import diagnose, joint_context_from_measurements, label_defects
from studio.experience.feedback import extract_feedback
from studio.experience.guidance import capture_guidance
from studio.experience.identity import resolve_identity
from studio.experience.learning import compare_bundles, summarize_experience
from studio.experience.photos import (
    annotation_display,
    hamming,
    prepare_image,
    shared_metadata,
    write_derivative,
)
from studio.experience.schema import (
    EVIDENCE_STATES,
    FIT_CLASSES,
    INTERVENTIONS,
    QUICK_RATINGS,
    RATING_SATISFACTION,
    SCHEMA_VERSION,
    SEVERITIES,
    SETTING_PROVENANCE,
    ExperienceError,
)
from studio.experience.store import ExperienceStore, new_id
from studio.experience.taxonomy import CATEGORY_DEFECTS, describe_defect

PRINT_COMMANDS_ISSUED = 0
EXTERNAL_TRANSFERS = 0


def default_experience_root() -> Path:
    override = os.environ.get("AI3D_EXPERIENCE_ROOT")
    if override:
        return Path(override)
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "AI-3D-Design" / "experience"


def open_store(root: Path | str | None = None, *, profile: str | None = None) -> ExperienceStore:
    chosen = profile or ("production" if root is None else "evaluation")
    return ExperienceStore(root or default_experience_root(), profile=chosen)


def _fingerprint(rating: str | None, text: str, categories: list[str], defects: list[dict[str, Any]], revision_id: str | None) -> str:
    payload = {
        "rating": rating,
        "text": text.strip(),
        "revision": revision_id,
        "categories": sorted(categories),
        "defects": sorted(
            (item.get("code"), item.get("severity"), (item.get("wording") or "").strip())
            for item in defects
        ),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def _check_choice(value: str | None, allowed: tuple[str, ...], label: str) -> None:
    if value is not None and value not in allowed:
        raise ExperienceError(f"Unknown {label}: {value}")


def record_feedback(
    store: ExperienceStore,
    *,
    candidates: list[dict[str, Any]] | None = None,
    identity: dict[str, Any] | None = None,
    rating: str | None = None,
    text: str = "",
    categories: list[str] | None = None,
    defects: list[dict[str, Any]] | None = None,
    material: dict[str, Any] | None = None,
    printer: dict[str, Any] | None = None,
    environment: dict[str, Any] | None = None,
    measurements: list[dict[str, Any]] | None = None,
    overrides: list[dict[str, Any]] | None = None,
    fit_class: str | None = None,
    intended_behavior: str | None = None,
    synthetic: bool = False,
) -> dict[str, Any]:
    if synthetic and store.profile == "production":
        raise ExperienceError("Synthetic records cannot enter the production experience store.")
    _check_choice(rating, QUICK_RATINGS, "rating")
    _check_choice(fit_class, FIT_CLASSES, "fit classification")
    query = dict(identity or {})
    resolution = resolve_identity(list(candidates or []), query)
    extracted = extract_feedback(text)
    stated = [_normalize_defect(item, source="user_stated") for item in (defects or [])]
    for category in categories or []:
        code = CATEGORY_DEFECTS.get(category)
        if code:
            stated.append(_normalize_defect({"code": code, "wording": text, "severity": "UNKNOWN"}, source="user_stated"))
    inferred = [
        _normalize_defect({"code": item["code"], "wording": text, "severity": "UNKNOWN"}, source="extracted")
        for item in extracted["observations"]
        if item.get("kind") == "defect"
    ]
    observations = stated + inferred
    fingerprint = _fingerprint(rating, text or "", list(categories or []), stated, query.get("design_revision_id"))
    submission_id = str(query.get("submission_id") or "") or None
    with _FEEDBACK_LOCK:
        existing = store.find_submission(submission_id) if submission_id else None
        if existing and not synthetic:
            prior = store.one(
                "SELECT feedback_fingerprint FROM physical_outcomes WHERE submission_id = ? ORDER BY created_at DESC LIMIT 1",
                (submission_id,),
            )
            if prior and prior.get("feedback_fingerprint") and prior.get("feedback_fingerprint") != fingerprint:
                raise ExperienceError("submission_id_payload_mismatch")
            bundle = store.bundle(existing["attempt_id"])
            return {
                "duplicate": True,
                "physical_print_id": existing["physical_print_id"],
                "attempt_id": existing["attempt_id"],
                "identity": resolution,
                "diagnosis": diagnose(_context_from_bundle(bundle or {}, rating=rating, fit_class=fit_class)),
                "extracted": extracted,
                "automatic_manufacturing_change": False,
                "automatic_calibration_change": False,
                "print_commands_issued": PRINT_COMMANDS_ISSUED,
            }
        occurrence_id = str(query.get("occurrence_id") or "")
        prior_print = store.find_occurrence_print(occurrence_id) if occurrence_id else None
        if prior_print and prior_print.get("attempt_id") and not synthetic:
            return _revise_feedback_unlocked(
                store,
                prior=prior_print,
                rating=rating,
                text=text,
                fingerprint=fingerprint,
                submission_id=submission_id,
                fit_class=fit_class,
            )
        return _record_feedback_unlocked(
            store, resolution=resolution, query=query, rating=rating, text=text,
            extracted=extracted, observations=observations, fingerprint=fingerprint,
            submission_id=submission_id, material=material, printer=printer,
            environment=environment, measurements=measurements, overrides=overrides,
            fit_class=fit_class, intended_behavior=intended_behavior, synthetic=synthetic,
        )


def _revise_feedback_unlocked(
    store: ExperienceStore,
    *,
    prior: dict[str, Any],
    rating: str | None,
    text: str,
    fingerprint: str,
    submission_id: str | None,
    fit_class: str | None,
) -> dict[str, Any]:
    now = time.time()
    outcome_id = new_id("oc")
    evidence_state = "REPORTED" if rating or text.strip() else "UNKNOWN"
    counts = 1 if rating in {"excellent", "good", "acceptable"} and evidence_state == "REPORTED" else 0
    completed = None if rating is None else (0 if rating == "failed" else 1)
    with store.transaction() as conn:
        store.insert(conn, "physical_outcomes", {
            "outcome_id": outcome_id,
            "attempt_id": prior["attempt_id"],
            "evidence_state": evidence_state,
            "quick_rating": rating,
            "user_satisfaction": RATING_SATISFACTION.get(rating) if rating else None,
            "print_completed": completed,
            "original_text": text,
            "notes": text or None,
            "feedback_fingerprint": fingerprint,
            "counts_toward_learning": counts,
            "created_at": now,
            "submission_id": submission_id,
        })
    bundle = store.bundle(prior["attempt_id"])
    return {
        "duplicate": False,
        "revised": True,
        "physical_print_id": prior["physical_print_id"],
        "attempt_id": prior["attempt_id"],
        "outcome_id": outcome_id,
        "identity": {"level": "UNRESOLVED", "confidence": "UNRESOLVED"},
        "diagnosis": diagnose(_context_from_bundle(bundle or {}, rating=rating, fit_class=fit_class)),
        "automatic_manufacturing_change": False,
        "automatic_calibration_change": False,
        "print_commands_issued": PRINT_COMMANDS_ISSUED,
    }


def _record_feedback_unlocked(
    store: ExperienceStore,
    *,
    resolution: dict[str, Any],
    query: dict[str, Any],
    rating: str | None,
    text: str,
    extracted: dict[str, Any],
    observations: list[dict[str, Any]],
    fingerprint: str,
    submission_id: str | None,
    material: dict[str, Any] | None,
    printer: dict[str, Any] | None,
    environment: dict[str, Any] | None,
    measurements: list[dict[str, Any]] | None,
    overrides: list[dict[str, Any]] | None,
    fit_class: str | None,
    intended_behavior: str | None,
    synthetic: bool,
) -> dict[str, Any]:
    authoritative = resolution.get("confidence") in {"EXACT_ARTIFACT", "EXPLICITLY_CONFIRMED_REVISION"}
    identified = resolution["matches"][0] if authoritative else None
    inherit = bool(authoritative and resolution["inherit_manufacturing"] and identified and identified.get("manufacturing"))
    if resolution["basis"] == "timestamp":
        inherit = False
    attempt_number = store.attempt_count(
        sliced_artifact_sha256=(identified or {}).get("sliced_artifact_sha256"),
        design_revision_id=(identified or {}).get("design_revision_id"),
        project_id=query.get("project_id") or (identified or {}).get("project_id"),
    )
    now = time.time()
    print_id = new_id("pp")
    attempt_id = new_id("at")
    outcome_id = new_id("oc")
    printer_id = material_id = environment_id = manufacturing_id = None
    settings = _inherited_settings(identified if inherit else None, overrides or [])
    evidence_state = "REPORTED" if rating or text.strip() or observations else "UNKNOWN"
    counts = 1 if rating in {"excellent", "good", "acceptable"} and not synthetic and evidence_state == "REPORTED" else 0
    completed = None if rating is None else (0 if rating == "failed" else 1)
    status = "unknown" if rating is None else ("failed" if rating == "failed" else "completed")
    with store.transaction() as conn:
        if printer:
            printer_id = new_id("prn")
            store.insert(conn, "printer_snapshots", _printer_row(printer_id, printer, now))
        if material:
            material_id = new_id("mat")
            store.insert(conn, "material_snapshots", _material_row(material_id, material, now))
        if environment:
            environment_id = new_id("env")
            store.insert(conn, "environment_snapshots", _environment_row(environment_id, environment, now))
        if settings or (inherit and identified and identified.get("manufacturing")):
            manufacturing_id = new_id("mfg")
            store.insert(conn, "manufacturing_snapshots", _manufacturing_row(
                manufacturing_id,
                identified.get("manufacturing") if inherit and identified else {},
                settings,
                now,
            ))
        store.insert(conn, "physical_prints", {
            "physical_print_id": print_id,
            "schema_version": SCHEMA_VERSION,
            "project_id": query.get("project_id") or (identified or {}).get("project_id"),
            "design_revision_id": None if identified is None else identified.get("design_revision_id"),
            "manufacturing_revision_id": None if identified is None else identified.get("manufacturing_revision_id"),
            "geometry_sha256": None if identified is None else identified.get("geometry_sha256"),
            "sliced_artifact_sha256": (identified or {}).get("sliced_artifact_sha256") or query.get("sliced_artifact_sha256"),
            "configuration_fingerprint": None if not inherit or identified is None else identified.get("configuration_fingerprint"),
            "quality_contract_fingerprint": None if not inherit or identified is None else identified.get("quality_contract_fingerprint"),
            "printer_snapshot_id": printer_id,
            "material_snapshot_id": material_id,
            "environment_snapshot_id": environment_id,
            "manufacturing_snapshot_id": manufacturing_id,
            "attempt_number": attempt_number,
            "started_at": query.get("started_at"),
            "completed_at": query.get("completed_at"),
            "outcome_status": status,
            "evidence_provenance": query.get("source") or "user_feedback",
            "identity_level": resolution["level"],
            "identity_json": json.dumps(resolution, sort_keys=True, default=str),
            "inherited_manufacturing": 1 if inherit else 0,
            "synthetic": 1 if synthetic else 0,
            "created_at": now,
            "occurrence_id": str(query.get("occurrence_id") or new_id("occr")),
            "association_confidence": resolution.get("confidence"),
        })
        store.insert(conn, "print_attempts", {
            "attempt_id": attempt_id,
            "physical_print_id": print_id,
            "attempt_number": attempt_number,
            "status": status,
            "started_at": query.get("started_at"),
            "completed_at": query.get("completed_at"),
            "synthetic": 1 if synthetic else 0,
        })
        store.insert(conn, "physical_outcomes", {
            "outcome_id": outcome_id,
            "attempt_id": attempt_id,
            "evidence_state": evidence_state,
            "quick_rating": rating,
            "user_satisfaction": RATING_SATISFACTION.get(rating) if rating else None,
            "print_completed": completed,
            "original_text": text,
            "notes": text or None,
            "feedback_fingerprint": fingerprint,
            "counts_toward_learning": counts,
            "created_at": now,
            "submission_id": submission_id,
        })
        if rating or fit_class:
            store.insert(conn, "user_assessments", {
                "assessment_id": new_id("ua"),
                "attempt_id": attempt_id,
                "source": "user_stated",
                "evidence_state": "REPORTED",
                "rating": rating,
                "fit_class": fit_class,
                "body_json": "{}",
                "created_at": now,
            })
        if extracted["fit_class"] and extracted["fit_class"] != fit_class:
            store.insert(conn, "user_assessments", {
                "assessment_id": new_id("ua"),
                "attempt_id": attempt_id,
                "source": "extracted",
                "evidence_state": "INFERRED",
                "rating": extracted["suggested_rating"],
                "fit_class": extracted["fit_class"],
                "body_json": json.dumps({"confirmed": False}),
                "created_at": now,
            })
        for item in observations:
            store.insert(conn, "defect_observations", {
                "observation_id": new_id("df"),
                "attempt_id": attempt_id,
                "defect_code": item["code"],
                "severity": item["severity"],
                "evidence_state": item["evidence_state"],
                "source": item["source"],
                "original_wording": item.get("wording"),
                "location_json": json.dumps(item.get("location") or {}, sort_keys=True),
                "created_at": now,
            })
        for measurement in measurements or []:
            _insert_measurement(store, conn, attempt_id, measurement, now)
    diagnosis = diagnose_attempt(store, attempt_id, rating=rating, fit_class=fit_class or extracted["fit_class"], intended_behavior=intended_behavior)
    guidance = capture_guidance(defects=observations, photos=[], rating=rating)
    return {
        "duplicate": False,
        "physical_print_id": print_id,
        "attempt_id": attempt_id,
        "outcome_id": outcome_id,
        "attempt_number": attempt_number,
        "identity": resolution,
        "inherited_manufacturing": inherit,
        "extracted": extracted,
        "diagnosis": diagnosis,
        "guidance": guidance,
        "evidence_state": evidence_state,
        "automatic_manufacturing_change": False,
        "automatic_calibration_change": False,
        "print_commands_issued": PRINT_COMMANDS_ISSUED,
        "transmitted_externally": EXTERNAL_TRANSFERS,
    }


def _normalize_defect(item: dict[str, Any], *, source: str) -> dict[str, Any]:
    code = str(item.get("code") or "unlisted")
    severity = str(item.get("severity") or "UNKNOWN")
    _check_choice(severity, SEVERITIES, "severity")
    state = str(item.get("evidence_state") or ("REPORTED" if source == "user_stated" else "INFERRED"))
    _check_choice(state, EVIDENCE_STATES, "evidence state")
    describe_defect(code)
    return {
        "code": code,
        "severity": severity,
        "evidence_state": state,
        "source": source,
        "wording": item.get("wording") or item.get("original_wording"),
        "location": item.get("location") or {},
    }


def _inherited_settings(candidate: dict[str, Any] | None, overrides: list[dict[str, Any]]) -> list[dict[str, Any]]:
    settings = []
    if candidate and candidate.get("manufacturing"):
        for item in candidate["manufacturing"].get("settings") or []:
            provenance = item.get("provenance") or "PLANNED_SETTING"
            _check_choice(provenance, SETTING_PROVENANCE, "setting provenance")
            settings.append({"name": item.get("name"), "value": item.get("value"), "provenance": provenance})
    for item in overrides:
        settings.append({
            "name": item.get("name"),
            "value": item.get("value"),
            "provenance": "USER_REPORTED_OVERRIDE",
        })
    return settings


def _printer_row(row_id: str, printer: dict[str, Any], now: float) -> dict[str, Any]:
    layout = {}
    if printer.get("diameter_mm") is not None:
        layout["diameter_mm"] = printer["diameter_mm"]
    if printer.get("nozzles"):
        layout["nozzles"] = printer["nozzles"]
    if printer.get("material"):
        layout["nozzle_material"] = printer["material"]
    return {
        "printer_snapshot_id": row_id,
        "schema_version": SCHEMA_VERSION,
        "printer_profile": printer.get("printer_profile"),
        "firmware_version": printer.get("firmware_version"),
        "build_plate": printer.get("build_plate"),
        "nozzle_layout_json": json.dumps(layout, sort_keys=True),
        "maintenance_notes": printer.get("maintenance_notes"),
        "created_at": now,
    }


def _material_row(row_id: str, material: dict[str, Any], now: float) -> dict[str, Any]:
    return {
        "material_snapshot_id": row_id,
        "schema_version": SCHEMA_VERSION,
        "material_family": material.get("material_family"),
        "manufacturer": material.get("manufacturer"),
        "product_line": material.get("product_line"),
        "variant": material.get("variant"),
        "color": material.get("color"),
        "spool_id": material.get("spool_id"),
        "lot": material.get("lot"),
        "profile_id": material.get("profile_id"),
        "drying_state": material.get("drying_state"),
        "drying_history_json": json.dumps(material.get("drying_history")) if material.get("drying_history") is not None else None,
        "storage_conditions": material.get("storage_conditions"),
        "opened_on": material.get("opened_on"),
        "moisture_concern": material.get("moisture_concern"),
        "condition_notes": material.get("condition_notes"),
        "created_at": now,
    }


def _environment_row(row_id: str, environment: dict[str, Any], now: float) -> dict[str, Any]:
    return {
        "environment_snapshot_id": row_id,
        "schema_version": SCHEMA_VERSION,
        "ambient_temperature_c": environment.get("ambient_temperature_c"),
        "relative_humidity_pct": environment.get("relative_humidity_pct"),
        "chamber_temperature_c": environment.get("chamber_temperature_c"),
        "chamber_humidity_pct": environment.get("chamber_humidity_pct"),
        "build_plate_cleanliness": environment.get("build_plate_cleanliness"),
        "adhesion_treatment": environment.get("adhesion_treatment"),
        "enclosure_state": environment.get("enclosure_state"),
        "draft_exposure": environment.get("draft_exposure"),
        "filament_drying_history": environment.get("filament_drying_history"),
        "created_at": now,
    }


def _manufacturing_row(row_id: str, manufacturing: dict[str, Any], settings: list[dict[str, Any]], now: float) -> dict[str, Any]:
    manufacturing = manufacturing or {}
    return {
        "manufacturing_snapshot_id": row_id,
        "schema_version": SCHEMA_VERSION,
        "engine": manufacturing.get("engine"),
        "configuration_version": manufacturing.get("configuration_version"),
        "printer_profile": manufacturing.get("printer_profile"),
        "process_profile": manufacturing.get("process_profile"),
        "material_profile": manufacturing.get("material_profile"),
        "settings_json": json.dumps(settings, sort_keys=True, default=str),
        "estimated_duration_s": manufacturing.get("estimated_duration_s"),
        "estimated_filament_g": manufacturing.get("estimated_filament_g"),
        "applied_settings_verified": manufacturing.get("applied_settings_verified"),
        "toolpath_json": json.dumps({
            **dict(manufacturing.get("toolpath") or {}),
            **({"geometry_warnings": list(manufacturing.get("geometry_warnings") or [])} if manufacturing.get("geometry_warnings") else {}),
        }, sort_keys=True),
        "quality_contract_json": json.dumps(manufacturing.get("quality_contract") or {}),
        "configuration_fingerprint": manufacturing.get("configuration_fingerprint"),
        "quality_contract_fingerprint": manufacturing.get("quality_contract_fingerprint"),
        "created_at": now,
    }


def _insert_measurement(store: ExperienceStore, conn: Any, attempt_id: str, measurement: dict[str, Any], now: float) -> None:
    from studio.experience.measurements import evaluate_dimension

    analysis = evaluate_dimension(measurement)
    store.insert(conn, "dimensional_measurements", {
        "measurement_id": measurement.get("measurement_id") or new_id("ms"),
        "attempt_id": attempt_id,
        "feature_id": measurement.get("feature_id"),
        "component_id": measurement.get("component_id"),
        "measurement_type": measurement.get("measurement_type"),
        "nominal_mm": measurement.get("nominal_mm"),
        "measured_mm": measurement.get("measured_mm"),
        "measurement_uncertainty_mm": measurement.get("measurement_uncertainty_mm"),
        "instrument_type": measurement.get("instrument_type"),
        "measurement_method": measurement.get("measurement_method"),
        "measurement_direction": measurement.get("measurement_direction"),
        "location": measurement.get("measurement_location") or measurement.get("location"),
        "repeat_number": measurement.get("repeat_number"),
        "analysis_json": json.dumps(analysis, sort_keys=True),
        "observed_at": measurement.get("observed_at"),
        "created_at": now,
    })


def add_measurement(store: ExperienceStore, attempt_id: str, measurement: dict[str, Any]) -> dict[str, Any]:
    with store.transaction() as conn:
        _insert_measurement(store, conn, attempt_id, measurement, time.time())
    return {"stored": True, "attempt_id": attempt_id}


def _context_from_bundle(bundle: dict[str, Any], *, rating: str | None, fit_class: str | None, intended_behavior: str | None = None) -> dict[str, Any]:
    measurements = bundle.get("measurements") or []
    parsed = []
    for item in measurements:
        parsed.append(item)
    joint = joint_context_from_measurements(parsed, fit_class=fit_class, intended_behavior=intended_behavior)
    defects = []
    for item in bundle.get("defects") or []:
        defects.append({
            "code": item.get("code") or item.get("defect_code"),
            "severity": item.get("severity"),
            "source": item.get("source"),
            "wording": item.get("wording") or item.get("original_wording"),
        })
    return {
        "rating": rating or (bundle.get("outcome") or {}).get("quick_rating"),
        "material_family": bundle.get("material_family"),
        "material_variant": bundle.get("material_variant"),
        "defects": label_defects(defects),
        "settings": [] if bundle.get("settings_corrupt") else bundle.get("settings") or [],
        "geometry_warnings": list(bundle.get("geometry_warnings") or []),
        "fit_class": fit_class,
        "joint": joint,
        "manufacturing": {},
    }


def diagnose_attempt(
    store: ExperienceStore,
    attempt_id: str,
    *,
    rating: str | None = None,
    fit_class: str | None = None,
    intended_behavior: str | None = None,
    geometry_warnings: list[str] | None = None,
) -> dict[str, Any]:
    bundle = store.bundle(attempt_id)
    if bundle is None:
        raise ExperienceError("That print attempt is not in the local store.")
    context = _context_from_bundle(bundle, rating=rating, fit_class=fit_class, intended_behavior=intended_behavior)
    if geometry_warnings:
        context["geometry_warnings"] = list(geometry_warnings)
    # Warnings stored on the identity record when the caller passes them through the print.
    result = diagnose(context)
    now = time.time()
    with store.transaction() as conn:
        conn.execute("DELETE FROM diagnostic_hypotheses WHERE attempt_id = ?", (attempt_id,))
        for hypothesis in result["hypotheses"]:
            conn.execute(
                """
                INSERT INTO diagnostic_hypotheses (hypothesis_id, attempt_id, body_json, confirmed, created_at)
                VALUES (?, ?, ?, 0, ?)
                """,
                (new_id("hy"), attempt_id, json.dumps(hypothesis, sort_keys=True), now),
            )
        conn.execute("DELETE FROM learning_recommendations WHERE attempt_id = ?", (attempt_id,))
        store.insert(conn, "learning_recommendations", {
            "recommendation_id": new_id("lr"),
            "attempt_id": attempt_id,
            "text": result["presentation"]["summary"],
            "evidence_class": "USER_REPORTED_OUTCOME",
            "strength": result["presentation"]["confidence_plain"],
            "statistics_json": "{}",
            "automatic_override": 0,
            "created_at": now,
            "synthetic": 1 if bundle.get("synthetic") else 0,
            "evidence_basis_json": json.dumps({"confirmed_causes": []}),
            "advisory_only": 1,
        })
    result["automatic_manufacturing_change"] = False
    result["automatic_calibration_change"] = False
    return result


def ingest_photo(
    store: ExperienceStore,
    attempt_id: str,
    data: bytes,
    *,
    filename: str = "",
    description: str | None = None,
    component_id: str | None = None,
    viewpoint: str | None = None,
    scale_reference: bool = False,
    captured_at: float | None = None,
) -> dict[str, Any]:
    if store.bundle(attempt_id) is None:
        raise ExperienceError("That print attempt is not in the local store.")
    prepared = prepare_image(data, filename=filename)
    existing = store.one("SELECT photo_id FROM photographic_evidence WHERE sha256 = ? AND attempt_id = ?", (prepared["sha256"], attempt_id))
    if existing:
        return {"duplicate": True, "photo_id": existing["photo_id"], "transmitted_externally": False, "defects_implied": False}
    hashes = store.read("SELECT photo_id, average_hash, sha256 FROM photographic_evidence")
    near = [
        row["photo_id"]
        for row in hashes
        if row.get("average_hash") is not None and row["sha256"] != prepared["sha256"] and hamming(int(row["average_hash"]), int(prepared["average_hash"])) <= 4
    ]
    relative = store.write_original(prepared["sha256"], prepared["format"], prepared["original_bytes"])
    thumb = f"thumbs/{prepared['sha256'][:2]}/{prepared['sha256']}.jpg"
    display = f"display/{prepared['sha256'][:2]}/{prepared['sha256']}.jpg"
    write_derivative(prepared["oriented"], store.safe_attachment(thumb), max_edge=256)
    write_derivative(prepared["oriented"], store.safe_attachment(display), max_edge=1600)
    photo_id = new_id("ph")
    now = time.time()
    with store.transaction() as conn:
        store.insert(conn, "photographic_evidence", {
            "photo_id": photo_id,
            "attempt_id": attempt_id,
            "sha256": prepared["sha256"],
            "relative_path": relative,
            "thumb_path": thumb,
            "display_path": display,
            "format": prepared["format"],
            "width": prepared["width"],
            "height": prepared["height"],
            "file_width": prepared["file_width"],
            "file_height": prepared["file_height"],
            "display_name": prepared["display_name"],
            "average_hash": str(prepared["average_hash"]),
            "quality_json": json.dumps(prepared["quality"], sort_keys=True),
            "viewpoint": viewpoint,
            "component_id": component_id,
            "description": description,
            "scale_reference": 1 if scale_reference else 0,
            "captured_at": captured_at,
            "imported_at": now,
            "synthetic": 0,
        })
    original_path = store.safe_attachment(relative)
    return {
        "duplicate": False,
        "near_duplicate_ids": near,
        "photo_id": photo_id,
        "sha256": prepared["sha256"],
        "width": prepared["width"],
        "height": prepared["height"],
        "file_width": prepared["file_width"],
        "file_height": prepared["file_height"],
        "quality": prepared["quality"],
        "original_unchanged": hashlib.sha256(original_path.read_bytes()).hexdigest() == prepared["sha256"],
        "transmitted_externally": False,
        "defects_implied": False,
        "shared_metadata": shared_metadata({
            "sha256": prepared["sha256"],
            "width": prepared["width"],
            "height": prepared["height"],
            "viewpoint": viewpoint,
            "component_id": component_id,
            "processing_version": prepared["processing_version"],
            "quality_limitations": prepared["quality"]["limitations"],
        }),
    }


def add_annotation(store: ExperienceStore, photo_id: str, annotation: dict[str, Any]) -> dict[str, Any]:
    photo = store.one("SELECT * FROM photographic_evidence WHERE photo_id = ?", (photo_id,))
    if photo is None:
        raise ExperienceError("That photograph is not in the local store.")
    kind = annotation.get("kind")
    if kind not in {"rect", "polygon", "point"}:
        raise ExperienceError("Annotation kind must be rect, polygon, or point.")
    if annotation.get("severity"):
        _check_choice(str(annotation["severity"]), SEVERITIES, "severity")
    stored = {
        "kind": kind,
        "x": annotation.get("x"),
        "y": annotation.get("y"),
        "width": annotation.get("width"),
        "height": annotation.get("height"),
        "points": annotation.get("points"),
    }
    annotation_id = new_id("an")
    with store.transaction() as conn:
        store.insert(conn, "annotations", {
            "annotation_id": annotation_id,
            "photo_id": photo_id,
            "kind": kind,
            "geometry_json": json.dumps(stored, sort_keys=True),
            "defect_code": annotation.get("defect_code"),
            "severity": annotation.get("severity"),
            "component_id": annotation.get("component_id"),
            "comment": annotation.get("comment"),
            "created_at": time.time(),
        })
    display = annotation_display(
        stored,
        image_width=int(photo["width"]),
        image_height=int(photo["height"]),
        display_width=int(annotation.get("display_width") or photo["width"]),
        display_height=int(annotation.get("display_height") or photo["height"]),
    )
    saved = store.one("SELECT geometry_json FROM annotations WHERE annotation_id = ?", (annotation_id,))
    return {
        "annotation_id": annotation_id,
        "stored_geometry": json.loads(saved["geometry_json"]) if saved else stored,
        "display_geometry": display,
    }


def record_correction(store: ExperienceStore, attempt_id: str, action: dict[str, Any]) -> dict[str, Any]:
    category = str(action.get("category") or "")
    _check_choice(category, INTERVENTIONS, "intervention")
    status = str(action.get("status") or "proposed")
    if status not in {"proposed", "accepted", "rejected", "implemented"}:
        raise ExperienceError("Unknown corrective-action status.")
    action_id = new_id("ca")
    with store.transaction() as conn:
        store.insert(conn, "corrective_actions", {
            "action_id": action_id,
            "attempt_id": attempt_id,
            "category": category,
            "summary": str(action.get("summary") or ""),
            "reasoning": action.get("reasoning"),
            "expected_improvement": action.get("expected_improvement"),
            "disadvantages": action.get("disadvantages"),
            "status": status,
            "implementation_evidence": action.get("implementation_evidence"),
            "follow_attempt_id": action.get("follow_attempt_id"),
            "automatic": 0,
            "created_at": time.time(),
        })
    return {"action_id": action_id, "automatic": False, "applied_to_manufacturing": False}


def compare_attempts(store: ExperienceStore, earlier_attempt_id: str, later_attempt_id: str, *, controlled: bool = False) -> dict[str, Any]:
    earlier = store.bundle(earlier_attempt_id)
    later = store.bundle(later_attempt_id)
    if earlier is None or later is None:
        raise ExperienceError("Both prints need to be in the local store before they can be compared.")
    result = compare_bundles(earlier, later, controlled=controlled)
    comparison_id = new_id("cmp")
    with store.transaction() as conn:
        store.insert(conn, "follow_up_comparisons", {
            "comparison_id": comparison_id,
            "earlier_attempt_id": earlier_attempt_id,
            "later_attempt_id": later_attempt_id,
            "body_json": json.dumps(result, sort_keys=True),
            "created_at": time.time(),
        })
    result["comparison_id"] = comparison_id
    return result


def relevant_experience(store: ExperienceStore, query: dict[str, Any]) -> dict[str, Any]:
    summary = summarize_experience(store.experience_rows(include_synthetic=False), query)
    summary["transmitted_externally"] = False
    return summary


def geometry_warnings_for(candidate: dict[str, Any] | None) -> list[str]:
    if not candidate:
        return []
    manufacturing = candidate.get("manufacturing") or {}
    return list(manufacturing.get("geometry_warnings") or [])
