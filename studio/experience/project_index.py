"""Read-only project history for print identification. This module does not slice or print."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _load(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def manufacturing_from_report(report: dict[str, Any]) -> dict[str, Any]:
    configuration = report.get("configuration") if isinstance(report.get("configuration"), dict) else {}
    applied = report.get("applied_settings") if isinstance(report.get("applied_settings"), dict) else {}
    provenance = "EMBEDDED_SETTING" if applied.get("ok") is True else "PLANNED_SETTING"
    settings = []
    for name in (
        "layer_height_mm", "wall_loops", "infill_density_pct", "infill_pattern", "supports",
        "support_policy", "ironing_type", "brim_type", "wall_generator", "material", "nozzle_mm",
    ):
        if name in configuration and configuration[name] is not None:
            settings.append({"name": name, "value": configuration[name], "provenance": provenance})
    toolpath = report.get("toolpath_inspection") if isinstance(report.get("toolpath_inspection"), dict) else {}
    if "support_extrusion_segments" in toolpath:
        settings.append({
            "name": "support_extrusion_segments",
            "value": toolpath["support_extrusion_segments"],
            "provenance": "TOOLPATH_CONFIRMED_SETTING",
        })
    stats = report.get("stats") if isinstance(report.get("stats"), dict) else {}
    return {
        "engine": configuration.get("engine"),
        "printer_profile": configuration.get("printer_profile"),
        "process_profile": configuration.get("process_profile"),
        "material_profile": configuration.get("material_profile") or configuration.get("filament_variant"),
        "settings": settings,
        "estimated_duration_s": stats.get("prediction_seconds"),
        "estimated_filament_g": stats.get("filament_grams"),
        "applied_settings_verified": True if applied.get("ok") is True else False if applied else None,
        "configuration_fingerprint": report.get("settings_fingerprint"),
        "quality_contract_fingerprint": report.get("quality_contract_fingerprint"),
        "variable_layer_height": bool(report.get("variable_layer_height_applied")),
    }


def _candidate(project: Path, revision: str, report: dict[str, Any], *, current: bool) -> dict[str, Any]:
    configuration = report.get("configuration") if isinstance(report.get("configuration"), dict) else {}
    artifact = report.get("sliced_3mf_sha256")
    return {
        "project_id": project.name,
        "design_revision_id": revision,
        "manufacturing_revision_id": report.get("attempt_id") or revision,
        "geometry_sha256": report.get("artifact_sha256"),
        "sliced_artifact_sha256": artifact,
        "configuration_fingerprint": report.get("settings_fingerprint"),
        "quality_contract_fingerprint": report.get("quality_contract_fingerprint"),
        "material_family": configuration.get("material"),
        "material_variant": configuration.get("filament_variant"),
        "published_at": report.get("elapsed_s"),
        "is_current": current,
        "artifact_present": bool(artifact),
        "manufacturing": manufacturing_from_report(report),
    }


def load_candidates(project: Path) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    current = project / "reports" / "slice_report.json"
    report = _load(current)
    if report:
        found.append(_candidate(project, "current", report, current=True))
    archive = project / "archive"
    if archive.is_dir():
        for entry in sorted(archive.iterdir()):
            if not entry.is_dir() or entry.name in {"failed", "review"}:
                continue
            for relative in ("reports/slice_report.json", "slice_report.json"):
                archived = _load(entry / relative)
                if archived:
                    found.append(_candidate(project, entry.name, archived, current=False))
                    break
    return found
