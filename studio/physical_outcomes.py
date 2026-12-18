"""Track 8 readiness: Physical print outcome schema and storage (Phase 15).

Strictly independent from optimization evaluation records. Successful slicing
never implies successful printing. Unknown measurements remain None.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

PHYSICAL_OUTCOME_SCHEMA_VERSION = "8.0-prep"


@dataclass
class PhysicalPrintOutcome:
    outcome_id: str = field(default_factory=lambda: f"phys-{uuid.uuid4().hex[:12]}")
    schema_version: str = PHYSICAL_OUTCOME_SCHEMA_VERSION
    evidence_class: str = "physical_print_outcome"
    recorded_at: float = field(default_factory=time.time)

    # Exact revision & artifact lineage
    project_name: str = ""
    published_revision: int | None = None
    geometry_sha256: str | None = None
    sliced_3mf_sha256: str | None = None
    settings_fingerprint: str | None = None
    quality_contract_fingerprint: str | None = None

    # Hardware, material & calibration context
    printer_profile: str = "Bambu Lab H2D"
    nozzle_mm: float | None = None
    build_plate: str | None = None
    material_brand: str | None = None
    material_variant: str | None = None
    calibration_profile: str | None = None
    ironing_type: str | None = None
    manufacturing_settings: dict[str, Any] = field(default_factory=dict)

    # Estimates vs actuals (preserve unknown as None)
    estimated_print_duration_s: float | None = None
    actual_print_duration_s: float | None = None
    estimated_material_g: float | None = None
    actual_material_g: float | None = None

    # Physical inspection & user feedback (None = unknown / not measured)
    print_completed: bool | None = None
    user_satisfaction: int | None = None  # 1..5 when supplied
    dimensional_measurements_mm: dict[str, float] = field(default_factory=dict)
    assembly_fit: str | None = None
    surface_quality: str | None = None
    support_removal_quality: str | None = None
    bed_adhesion: str | None = None
    stringing_severity: str | None = None
    warping_severity: str | None = None
    failure_description: str | None = None
    photo_paths: list[str] = field(default_factory=list)
    notes: str | None = None
    evidence_state: str = "UNKNOWN"
    outcome_status: str | None = None
    attempt_number: int | None = None
    design_revision_id: str | None = None
    manufacturing_revision_id: str | None = None
    evidence_provenance: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def default_physical_outcomes_path() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "AI-3D-Design" / "physical_outcomes.jsonl"


def create_outcome_from_slice_report(
    report: dict[str, Any],
    *,
    project_name: str = "",
    published_revision: int | None = None,
    actual_print_duration_s: float | None = None,
    actual_material_g: float | None = None,
    print_completed: bool | None = None,
    user_satisfaction: int | None = None,
    dimensional_measurements_mm: dict[str, float] | None = None,
    surface_quality: str | None = None,
    support_removal_quality: str | None = None,
    bed_adhesion: str | None = None,
    stringing_severity: str | None = None,
    warping_severity: str | None = None,
    failure_description: str | None = None,
    photo_paths: list[str] | None = None,
    notes: str | None = None,
) -> PhysicalPrintOutcome:
    """Create a Track 8 physical outcome record linked to an exact sliced artifact."""
    stats = report.get("stats") or {}
    cfg = report.get("configuration") or {}
    prov = report.get("provenance") or {}
    return PhysicalPrintOutcome(
        project_name=project_name or str(report.get("project") or ""),
        published_revision=published_revision if published_revision is not None else cfg.get("geometry_revision"),
        geometry_sha256=report.get("artifact_sha256"),
        sliced_3mf_sha256=report.get("sliced_3mf_sha256"),
        settings_fingerprint=report.get("settings_fingerprint"),
        quality_contract_fingerprint=report.get("quality_contract_fingerprint"),
        printer_profile=str(cfg.get("printer_profile") or "Bambu Lab H2D"),
        evidence_state="REPORTED" if print_completed is not None or user_satisfaction is not None else "UNKNOWN",
        outcome_status="completed" if print_completed is True else ("failed" if print_completed is False else None),
        evidence_provenance="physical_outcome_record",
        nozzle_mm=cfg.get("nozzle_mm") or prov.get("nozzle_mm"),
        material_brand=cfg.get("material_brand"),
        material_variant=cfg.get("filament_variant") or prov.get("filament_variant"),
        calibration_profile=cfg.get("calibration_fingerprint") or cfg.get("calibration_id"),
        manufacturing_settings={
            k: cfg.get(k)
            for k in ("layer_height_mm", "wall_loops", "infill_density_pct", "infill_pattern", "supports", "support_policy", "advanced_settings")
            if k in cfg
        },
        estimated_print_duration_s=stats.get("prediction_seconds"),
        actual_print_duration_s=actual_print_duration_s,
        estimated_material_g=stats.get("filament_grams"),
        actual_material_g=actual_material_g,
        print_completed=print_completed,
        user_satisfaction=user_satisfaction,
        dimensional_measurements_mm=dict(dimensional_measurements_mm or {}),
        surface_quality=surface_quality,
        support_removal_quality=support_removal_quality,
        bed_adhesion=bed_adhesion,
        stringing_severity=stringing_severity,
        warping_severity=warping_severity,
        failure_description=failure_description,
        photo_paths=list(photo_paths or []),
        notes=notes,
    )


def append_physical_outcome(outcome: PhysicalPrintOutcome, *, path: Path | None = None) -> Path:
    target = path or default_physical_outcomes_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(outcome.as_dict(), sort_keys=True, default=str) + "\n")
    return target


def load_physical_outcomes(*, path: Path | None = None) -> list[dict[str, Any]]:
    target = path or default_physical_outcomes_path()
    if not target.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        clean = line.strip()
        if not clean:
            continue
        try:
            obj = json.loads(clean)
            if isinstance(obj, dict) and obj.get("evidence_class") == "physical_print_outcome":
                rows.append(obj)
        except json.JSONDecodeError:
            continue
    return rows
