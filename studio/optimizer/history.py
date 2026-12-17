"""Sanitized empirical optimization history DB with leakage prevention and strict outcome separation."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "7c.1"


def default_history_path() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "AI-3D-Design" / "optimization_history.jsonl"


def sanitize_history_record(
    *,
    fixture_id: str | None = None,
    geometry_sha256: str | None = None,
    geometry_features: dict[str, Any] | None = None,
    material: str,
    filament_variant: str | None = None,
    nozzle_mm: float,
    printer_profile: str = "Bambu Lab H2D",
    slicer_version: str | None = None,
    calibration_id: str | None = None,
    objective: str = "balanced",
    config_fingerprint: str | None = None,
    effective_config: dict[str, Any] | None = None,
    prediction_seconds: float | None = None,
    filament_grams: float | None = None,
    support_grams: float | None = None,
    optimization_runtime_s: float | None = None,
    verified: bool = False,
    rejection_reason: str | None = None,
    selected: bool = False,
) -> dict[str, Any]:
    """Create a sanitized record with zero large meshes, credentials, or physical print claims."""
    inferred = (geometry_features or {}).get("inferred") or (geometry_features or {})
    compact_geom = {
        k: inferred.get(k)
        for k in (
            "triangle_count",
            "extents_mm",
            "volume_mm3",
            "surface_area_mm2",
            "build_height_mm",
            "bed_contact_area_mm2",
            "exposed_top_area_mm2",
            "overhang_area_mm2",
        )
        if inferred.get(k) is not None
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "evidence_class": "optimization_history",
        "fixture_id": fixture_id,
        "geometry_sha256": geometry_sha256,
        "geometry_features": compact_geom,
        "material": str(material or "pla").lower(),
        "filament_variant": filament_variant,
        "nozzle_mm": round(float(nozzle_mm), 2),
        "printer_profile": printer_profile,
        "slicer_version": slicer_version,
        "calibration_id": calibration_id,
        "objective": objective,
        "config_fingerprint": config_fingerprint,
        "effective_config": effective_config or {},
        "prediction_seconds": prediction_seconds,
        "filament_grams": filament_grams,
        "support_grams": support_grams,
        "optimization_runtime_s": optimization_runtime_s,
        "verified": bool(verified),
        "rejection_reason": rejection_reason,
        "selected": bool(selected),
    }


def append_history_record(record: dict[str, Any], *, history_path: Path | None = None) -> Path:
    path = history_path or default_history_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, sort_keys=True, default=str) + "\n")
    return path


def load_history_records(*, history_path: Path | None = None) -> list[dict[str, Any]]:
    path = history_path or default_history_path()
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        clean = line.strip()
        if not clean:
            continue
        try:
            obj = json.loads(clean)
            if isinstance(obj, dict) and obj.get("schema_version") == SCHEMA_VERSION:
                rows.append(obj)
        except json.JSONDecodeError:
            continue
    return rows


def query_compatible_history(
    records: list[dict[str, Any]],
    *,
    material: str,
    nozzle_mm: float,
    objective: str | None = None,
    slicer_version: str | None = None,
    calibration_id: str | None = None,
    exclude_fixture_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Retrieve compatible historical optimization records while preventing held-out benchmark leakage."""
    excluded = {str(x) for x in (exclude_fixture_ids or set()) if x}
    mat_low = str(material or "pla").lower()
    out: list[dict[str, Any]] = []
    for rec in records:
        fid = rec.get("fixture_id")
        if fid and str(fid) in excluded:
            continue
        if str(rec.get("material") or "").lower() != mat_low:
            continue
        if abs(float(rec.get("nozzle_mm") or 0.0) - float(nozzle_mm)) > 0.05:
            continue
        if objective and rec.get("objective") and str(rec.get("objective")) != str(objective):
            continue
        if slicer_version and rec.get("slicer_version") and str(rec.get("slicer_version")) != str(slicer_version):
            continue
        if calibration_id and rec.get("calibration_id") and str(rec.get("calibration_id")) != str(calibration_id):
            continue
        out.append(rec)
    return out
