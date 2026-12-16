"""Track 6C selection, kept as the safe default inside the one optimizer.

The planner screen still returns the first feasible member of the preferred
objective family. Preparation still compares the baseline, ironing disabled,
and the verified layout alternatives. Adaptive search does not replace this
path until the workstation gate says so.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any


def track6c_planner_screen(
    project: Path,
    brief: Any,
    printer_config: dict[str, Any] | None = None,
    *,
    slice_runner: Any = None,
    plan: dict[str, Any] | None = None,
    objective: str | None = None,
) -> dict[str, Any]:
    from studio.planner import _candidates_for, _feasible, _layer_supported, geometry_consumption_estimate, plan_purpose_driven_manufacturing
    from studio.printer_intelligence import default_printer_config

    cfg = printer_config or default_printer_config()
    base = plan or plan_purpose_driven_manufacturing(brief, cfg, objective=objective)
    config = base["manufacturing_configuration"]
    evaluated: list[dict[str, Any]] = []
    for cand in _candidates_for(config):
        if not _layer_supported(cand["nozzle_mm"], cand["layer_height_mm"]):
            evaluated.append(
                {
                    "config": cand,
                    "metrics": {"verified": False, "source": "unsupported_layer_height"},
                    "feasible": False,
                    "slicer_verified": False,
                    "rejection_reason": "Layer height is not supported on the selected nozzle.",
                }
            )
            continue
        if slice_runner is not None:
            metrics = dict(slice_runner(project, cand) or {})
            metrics.setdefault("source", "slicer")
        else:
            estimate = None
            stl_files = list((project / "exports" / "stl").glob("*.stl")) if project else []
            if stl_files:
                estimate = geometry_consumption_estimate(stl_files[0], cand)
            metrics = estimate or {
                "estimated_time_minutes": None,
                "estimated_filament_grams": None,
                "verified": False,
                "authoritative": False,
                "source": "unavailable",
                "reason": "Print time and filament consumption require a verified Bambu Studio slice.",
            }
        ok, reason = _feasible(brief, metrics)
        evaluated.append(
            {
                "config": cand,
                "metrics": metrics,
                "feasible": ok,
                "slicer_verified": bool(metrics.get("verified")),
                "rejection_reason": None if ok else reason,
            }
        )
    feasible = [row for row in evaluated if row["feasible"] and row["slicer_verified"]]
    if not feasible:
        unverified = all(not row["slicer_verified"] for row in evaluated)
        return {
            "status": "verification_unavailable" if unverified else "constraints_unmet",
            "engine": "track6c",
            "resolved_objective": base["resolved_objective"],
            "selected": None,
            "alternatives": evaluated,
            "preserved_calibration_profile": base["preserved_calibration_profile"],
            "reason": (
                "No verified slicer statistics are available, so no configuration is recommended as successful."
                if unverified
                else "No candidate satisfies the hard time, material, and verification constraints."
            ),
        }
    family = [row for row in feasible if row["config"]["name"].split("_")[0] == base["resolved_objective"] or row["config"]["name"].startswith(base["resolved_objective"])]
    if not family and base["resolved_objective"] == "visual_quality":
        family = [row for row in feasible if row["config"]["name"].startswith("visual")]
    if not family and base["resolved_objective"] == "minimum_material":
        family = [row for row in feasible if row["config"]["name"].startswith("minimum")]
    selected = (family or feasible)[0]
    return {
        "status": "selected",
        "engine": "track6c",
        "resolved_objective": base["resolved_objective"],
        "selected": selected,
        "alternatives": evaluated,
        "preserved_calibration_profile": base["preserved_calibration_profile"],
        "reason": "Selected the first verified candidate in the preferred objective family.",
    }


def track6c_prepare(
    project: Path,
    brief: Any,
    candidates: list[dict[str, Any]],
    *,
    artifact_path: Any = None,
    force: bool = False,
    on_stage: Any = None,
) -> tuple[tuple[dict[str, Any], dict[str, Any]] | None, list[dict[str, Any]]]:
    """The Track 6C preparation comparison. The first feasible native candidate is incumbent."""
    from studio.planner import _feasible
    from studio.slicer import slice_artifact

    comparisons: list[dict[str, Any]] = []
    selected = None
    config = candidates[0]
    for index, candidate in enumerate(candidates, 1):
        mode = ("rotated" if candidate.get("quarter_turn") else "shelf") if "fixed_layout" in candidate else "native"
        ironing = candidate["advanced_settings"]["overrides"]["ironing_type"]
        if on_stage:
            on_stage(f"Checking slice {index}/{len(candidates)}", f"{mode} layout, {ironing}, {brief.support_policy}")
        try:
            report = slice_artifact(
                project,
                artifact_path=artifact_path,
                manufacturing_config=candidate,
                force=force,
                arrange=mode == "native",
                update_project=False,
            )
            stats = report["stats"]
            ok, reason = _feasible(brief, dict(stats, verified=report.get("verified")))
            spool = config["material_recommendation"].get("assigned_spool") or {}
            remaining = spool.get("estimated_remaining_grams")
            if brief.use_loaded_only and (remaining is None or float(remaining) < float(stats.get("filament_grams") or 0)):
                ok, reason = False, "Insufficient or unverified remaining filament."
            comparisons.append(dict(
                ironing=ironing, layout=mode, plates=stats.get("plate_count"),
                travel_mm=report.get("toolpath_inspection", {}).get("travel_mm"),
                seconds=stats.get("prediction_seconds"), grams=stats.get("filament_grams"),
                feasible=ok, reason=reason,
                ironing_moves=report.get("toolpath_inspection", {}).get("ironing_extrusion_segments"),
            ))
            if ok and selected and mode != "native":
                baseline = selected[1]["stats"]
                if (stats["plate_count"] < baseline["plate_count"] or (
                    stats["plate_count"] == baseline["plate_count"]
                    and stats["prediction_seconds"] < 0.98 * baseline["prediction_seconds"]
                    and stats["filament_grams"] <= baseline["filament_grams"]
                )):
                    selected = candidate, report
            if ok and selected is None:
                selected = candidate, report
        except (ValueError, RuntimeError, TimeoutError) as exc:
            comparisons.append(dict(layout=mode, ironing=ironing, error=str(exc)))
    return selected, comparisons
