"""Physical print outcomes bound to the artifact that was actually printed.

Missing observations stay unknown. Legacy files keep their raw values, and the
old defaults (PLA, 0.4 mm, 0.20 mm, good, clean, easy) are not treated as
verified observations.
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 2
_LOCKS: dict[str, threading.Lock] = {}

LEGACY_DEFAULTS = {
    "material": "pla",
    "nozzle_mm": 0.4,
    "layer_height_mm": 0.20,
    "surface_quality": "good",
    "support_removal": "clean",
    "fit_accuracy": "good",
    "assembly_difficulty": "easy",
}


def _lock(path: Path) -> threading.Lock:
    key = str(path)
    if key not in _LOCKS:
        _LOCKS[key] = threading.Lock()
    return _LOCKS[key]


def _outcomes_path(project: Path) -> Path:
    return project / "reports" / "print_outcomes.json"


def _blank_observed() -> dict[str, bool]:
    return {name: False for name in (
        "material", "nozzle_mm", "nozzle_type", "layer_height_mm", "filament_variant",
        "surface_quality", "support_removal", "fit_accuracy", "assembly_difficulty",
        "fragile_features", "actual_duration_min", "actual_filament_g", "status",
        "stringing", "warping", "adhesion", "bridging", "overhang_quality",
        "fit_measurements", "joint_tolerances", "strength_observations",
    )}


def migrate_outcome(record: dict[str, Any]) -> dict[str, Any]:
    """Keep the historical record and stop treating legacy defaults as measurements."""
    if record.get("schema_version") == SCHEMA_VERSION and isinstance(record.get("observed_fields"), dict):
        return record
    migrated = dict(record)
    observed = _blank_observed()
    legacy = {}
    for field, default in LEGACY_DEFAULTS.items():
        if field not in migrated:
            continue
        value = migrated.get(field)
        same = value == default or (isinstance(default, float) and value is not None and abs(float(value) - default) < 1e-9)
        if same:
            legacy[field] = value
            observed[field] = False
        else:
            observed[field] = value not in (None, "")
    for field, value in migrated.items():
        if field in observed and field not in legacy and value not in (None, ""):
            observed[field] = True
    migrated["schema_version"] = SCHEMA_VERSION
    migrated["legacy_unverified"] = legacy
    migrated["observed_fields"] = observed
    migrated["legacy_values"] = {field: record.get(field) for field in legacy}
    migrated.setdefault("status", "unreported")
    migrated.setdefault("bound_to_current_publication", True)
    return migrated


def _read(project: Path) -> list[dict[str, Any]]:
    path = _outcomes_path(project)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    rows = data.get("outcomes") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        return []
    return [migrate_outcome(row) for row in rows if isinstance(row, dict)]


def _write(project: Path, rows: list[dict[str, Any]]) -> None:
    path = _outcomes_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {"schema_version": SCHEMA_VERSION, "outcomes": rows}
    temp = path.with_suffix(".json.tmp")
    with temp.open("w", encoding="utf-8") as handle:
        json.dump(body, handle, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, path)


def list_print_outcomes(project: Path) -> list[dict[str, Any]]:
    return _read(project)


def record_print_outcome(
    project: Path,
    *,
    actual_duration_min: float | None = None,
    actual_filament_g: float | None = None,
    surface_quality: str | None = None,
    fragile_features: str | None = None,
    support_removal: str | None = None,
    fit_accuracy: str | None = None,
    assembly_difficulty: str | None = None,
    material_behavior: str | None = None,
    unexpected_failures: str | None = None,
    photos: list[str] | None = None,
    notes: str = "",
    filament_variant: str | None = None,
    printer_config: dict[str, Any] | None = None,
    process_settings: dict[str, Any] | None = None,
    slicing_evidence: dict[str, Any] | None = None,
    calibration_id: str | None = None,
    material: str | None = None,
    nozzle_mm: float | None = None,
    nozzle_type: str | None = None,
    layer_height_mm: float | None = None,
    geometry_revision: str | None = None,
    geometry_checksum: str | None = None,
    slice_artifact_checksum: str | None = None,
    configuration_fingerprint: str | None = None,
    status: str | None = None,
    stringing: str | None = None,
    warping: str | None = None,
    adhesion: str | None = None,
    bridging: str | None = None,
    overhang_quality: str | None = None,
    fit_measurements: dict[str, Any] | None = None,
    joint_tolerances: dict[str, Any] | None = None,
    strength_observations: str | None = None,
    build_plate: str | None = None,
    predicted_duration_min: float | None = None,
) -> dict[str, Any]:
    """Store one outcome. Omitted qualitative fields stay unknown."""
    from studio.manifest import read_manifest

    supplied = {
        "material": material,
        "nozzle_mm": nozzle_mm,
        "nozzle_type": nozzle_type,
        "layer_height_mm": layer_height_mm,
        "filament_variant": filament_variant,
        "surface_quality": surface_quality,
        "support_removal": support_removal,
        "fit_accuracy": fit_accuracy,
        "assembly_difficulty": assembly_difficulty,
        "fragile_features": fragile_features,
        "actual_duration_min": actual_duration_min,
        "actual_filament_g": actual_filament_g,
        "status": status,
        "stringing": stringing,
        "warping": warping,
        "adhesion": adhesion,
        "bridging": bridging,
        "overhang_quality": overhang_quality,
        "fit_measurements": fit_measurements,
        "joint_tolerances": joint_tolerances,
        "strength_observations": strength_observations,
    }
    observed = _blank_observed()
    for field, value in supplied.items():
        observed[field] = value not in (None, "")
    man = read_manifest(project)
    explicit_artifact = any(value is not None for value in (geometry_revision, geometry_checksum, slice_artifact_checksum, configuration_fingerprint))
    record = {
        "schema_version": SCHEMA_VERSION,
        "outcome_id": time.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6],
        "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "status": status or "unreported",
        "geometry_revision": geometry_revision if geometry_revision is not None else man.get("published_revision"),
        "geometry_checksum": geometry_checksum if geometry_checksum is not None else man.get("manufacturing_checksum"),
        "slice_artifact": man.get("slice_artifact") if not explicit_artifact else None,
        "slice_artifact_checksum": slice_artifact_checksum if slice_artifact_checksum is not None else (None if explicit_artifact else man.get("slice_artifact_checksum")),
        "configuration_fingerprint": configuration_fingerprint,
        "bound_to_current_publication": not explicit_artifact,
        "printer": "Bambu Lab H2D",
        "build_plate": build_plate,
        "material": material,
        "filament_variant": filament_variant,
        "nozzle_mm": nozzle_mm,
        "nozzle_type": nozzle_type,
        "layer_height_mm": layer_height_mm,
        "calibration_id": calibration_id,
        "predicted_duration_min": predicted_duration_min,
        "actual_duration_min": actual_duration_min,
        "actual_filament_g": actual_filament_g,
        "surface_quality": surface_quality,
        "stringing": stringing,
        "warping": warping,
        "adhesion": adhesion,
        "bridging": bridging,
        "overhang_quality": overhang_quality,
        "fragile_features": fragile_features,
        "support_removal": support_removal,
        "fit_accuracy": fit_accuracy,
        "fit_measurements": fit_measurements,
        "joint_tolerances": joint_tolerances,
        "assembly_difficulty": assembly_difficulty,
        "strength_observations": strength_observations,
        "material_behavior": material_behavior,
        "unexpected_failures": unexpected_failures,
        "photos": list(photos or []),
        "notes": notes,
        "process_settings": process_settings,
        "slicing_evidence": slicing_evidence,
        "observed_fields": observed,
        "legacy_unverified": {},
        "printer_config_snapshot": None if not printer_config else {
            "printer_model": printer_config.get("printer_model"),
            "firmware_version": printer_config.get("firmware_version"),
            "connection_class": printer_config.get("connection_class"),
            "nozzles": printer_config.get("nozzles"),
            "build_plate": printer_config.get("build_plate"),
            "stale": printer_config.get("stale"),
        },
        "calibration_overwrite": False,
    }
    path = _outcomes_path(project)
    with _lock(path):
        rows = _read(project)
        rows.append(record)
        _write(project, rows)
    return record


def recommend_from_outcomes(
    records: list[dict[str, Any]],
    *,
    material: str = "pla",
    nozzle_mm: float = 0.4,
    min_evidence_count: int = 3,
    filament_variant: str | None = None,
    calibration_id: str | None = None,
) -> dict[str, Any]:
    from studio.optimizer.empirical import recommend_from_outcomes as recommend

    return recommend(
        [migrate_outcome(row) for row in records],
        material=material,
        nozzle_mm=nozzle_mm,
        min_evidence_count=min_evidence_count,
        filament_variant=filament_variant,
        calibration_id=calibration_id,
    )
