"""Optional physical manufacturing feedback & print outcome records (Phase N)."""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any


def _outcomes_path(project: Path) -> Path:
    return project / "reports" / "print_outcomes.json"


def list_print_outcomes(project: Path) -> list[dict[str, Any]]:
    path = _outcomes_path(project)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def record_print_outcome(
    project: Path,
    *,
    actual_duration_min: float | None = None,
    surface_quality: str = "good",
    fragile_features: str = "",
    support_removal: str = "clean",
    fit_accuracy: str = "good",
    assembly_difficulty: str = "easy",
    material_behavior: str = "",
    unexpected_failures: str = "",
    photos: list[str] | None = None,
    notes: str = "",
    filament_variant: str | None = None,
    printer_config: dict[str, Any] | None = None,
    process_settings: dict[str, Any] | None = None,
    slicing_evidence: dict[str, Any] | None = None,
    calibration_id: str | None = None,
) -> dict[str, Any]:
    """Bind a user-supplied physical print outcome record to the published revision and slice."""
    from studio.manifest import read_manifest

    man = read_manifest(project)
    slice_rep_path = project / "reports" / "slice_report.json"
    slice_rep = {}
    if slice_rep_path.is_file():
        try:
            slice_rep = json.loads(slice_rep_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            slice_rep = {}
    prov = slice_rep.get("provenance") or {}

    record = {
        "outcome_id": time.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6],
        "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "geometry_revision": man.get("published_revision"),
        "geometry_checksum": man.get("manufacturing_checksum"),
        "slice_artifact": man.get("slice_artifact"),
        "slice_artifact_checksum": man.get("slice_artifact_checksum"),
        "printer": prov.get("machine_chain") or ["Bambu Lab H2D"],
        "material": prov.get("material") or man.get("material") or "pla",
        "nozzle_mm": prov.get("nozzle_mm") or 0.4,
        "layer_height_mm": prov.get("layer_height_mm") or 0.20,
        "actual_duration_min": actual_duration_min,
        "surface_quality": surface_quality,
        "fragile_features": fragile_features,
        "support_removal": support_removal,
        "fit_accuracy": fit_accuracy,
        "assembly_difficulty": assembly_difficulty,
        "material_behavior": material_behavior,
        "unexpected_failures": unexpected_failures,
        "photos": list(photos or []),
        "notes": notes,
        "filament_variant": filament_variant or prov.get("material") or man.get("material"),
        "process_settings": process_settings or prov,
        "slicing_evidence": slicing_evidence or {"verified": bool(slice_rep.get("verified")), "source": "slice_report" if slice_rep else "none"},
        "calibration_id": calibration_id,
        "printer_config_snapshot": None
        if not printer_config
        else {
            "printer_model": printer_config.get("printer_model"),
            "firmware_version": printer_config.get("firmware_version"),
            "connection_class": printer_config.get("connection_class"),
            "nozzles": printer_config.get("nozzles"),
            "build_plate": printer_config.get("build_plate"),
            "stale": printer_config.get("stale"),
        },
        "calibration_overwrite": False,
    }
    records = list_print_outcomes(project)
    records.append(record)
    out = _outcomes_path(project)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(records, indent=2), encoding="utf-8")
    return record


def recommend_from_outcomes(
    records: list[dict[str, Any]],
    *,
    material: str = "pla",
    nozzle_mm: float = 0.4,
    min_evidence_count: int = 3,
) -> dict[str, Any]:
    """Aggregate material/nozzle-specific print recommendations only when enough evidence exists."""
    matching = [
        r
        for r in records
        if str(r.get("material", "")).lower() == material.lower()
        and abs(float(r.get("nozzle_mm", 0.4)) - float(nozzle_mm)) < 0.05
    ]
    if len(matching) < min_evidence_count:
        return {
            "sufficient_evidence": False,
            "evidence_count": len(matching),
            "required_evidence_count": min_evidence_count,
            "recommendations": [],
            "note": f"Only {len(matching)}/{min_evidence_count} physical outcome(s) for {material} @ {nozzle_mm} mm nozzle; not generalizing from limited prints.",
        }

    recs: list[str] = []
    tight_fits = sum(1 for r in matching if str(r.get("fit_accuracy", "")).lower() in {"tight", "too_tight"})
    loose_fits = sum(1 for r in matching if str(r.get("fit_accuracy", "")).lower() in {"loose", "too_loose"})
    hard_supports = sum(1 for r in matching if str(r.get("support_removal", "")).lower() in {"difficult", "damaged"})
    fragile_hits = sum(1 for r in matching if str(r.get("fragile_features", "")).strip())

    if tight_fits >= 2:
        recs.append(f"Increase sliding clearance by +0.05 mm for {material} @ {nozzle_mm} mm nozzle (observed tight fit in {tight_fits}/{len(matching)} prints).")
    if loose_fits >= 2:
        recs.append(f"Decrease clearance by -0.05 mm for {material} @ {nozzle_mm} mm nozzle (observed loose fit in {loose_fits}/{len(matching)} prints).")
    if hard_supports >= 2:
        recs.append(f"Prefer tree(auto) supports or reorient to minimize support contact ({hard_supports}/{len(matching)} prints had support removal issues).")
    if fragile_hits >= 2:
        recs.append(f"Increase minimum decorative/wall thickness by +0.4 mm ({fragile_hits}/{len(matching)} prints reported fragile features).")

    return {
        "sufficient_evidence": True,
        "evidence_count": len(matching),
        "required_evidence_count": min_evidence_count,
        "recommendations": recs,
        "note": f"Aggregated from {len(matching)} physical print outcome(s) for {material} @ {nozzle_mm} mm nozzle. Calibration profiles are not modified.",
        "calibration_overwrite": False,
    }
