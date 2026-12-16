"""Hard manufacturing constraints. Unknown evidence is not a pass."""

from __future__ import annotations

from typing import Any

from studio.optimizer.contract import constraint_result
from studio.optimizer.compiler import LOCKED_PROCESS_KEYS


def _lock(config: dict[str, Any]) -> dict[str, Any]:
    return dict(config.get("locked_structural") or {})


def structural_floor_active(config: dict[str, Any], brief: Any) -> bool:
    objective = str(config.get("objective") or getattr(brief, "manufacturing_objective", "") or "")
    text = " ".join(
        str(getattr(brief, name, "") or "")
        for name in ("description", "intended_use", "expected_loads", "revision_instructions")
    ).lower()
    if _lock(config):
        return True
    if objective == "strength":
        return True
    if getattr(brief, "expected_loads", ""):
        return True
    return any(token in text for token in ("durability", "durable", "load", "strength"))


def pre_slice_constraints(config: dict[str, Any], brief: Any, *, geometry: dict[str, Any] | None = None, printer: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    geometry = geometry or {}
    inferred = geometry.get("inferred") or {}
    if inferred.get("triangle_count", 1) == 0:
        rows.append(constraint_result("valid_geometry", "fail", phase="pre_slice", detail="The mesh has no faces.", evidence_class="geometry_derived"))
    else:
        rows.append(constraint_result("valid_geometry", "pass", phase="pre_slice", detail="A mesh with faces is present.", evidence_class="geometry_derived"))

    policy = str(config.get("support_policy") or getattr(brief, "support_policy", "automatic"))
    blockers = list(geometry.get("blockers") or [])
    if policy == "strict_support_free":
        if blockers:
            rows.append(constraint_result(
                "strict_support_free_geometry",
                "fail",
                phase="pre_slice",
                detail="Strict support-free is blocked by measured geometry: " + ", ".join(blockers),
                evidence_class="geometry_derived",
            ))
        else:
            rows.append(constraint_result(
                "strict_support_free_geometry",
                "unknown" if geometry.get("blockers") is None else "pass",
                phase="pre_slice",
                detail="No geometry blockers were supplied." if geometry.get("blockers") is None else "Geometry screening found no strict-support blocker.",
                evidence_class="geometry_derived" if geometry.get("blockers") is not None else "unknown",
            ))
        if config.get("supports") or str(config.get("support_strategy")) not in {"none", "off"}:
            rows.append(constraint_result("strict_support_disabled", "fail", phase="pre_slice", detail="Strict support-free cannot enable supports.", evidence_class="slicer_compatibility"))
        else:
            rows.append(constraint_result("strict_support_disabled", "pass", phase="pre_slice", detail="Support generation is off. Extrusion still has to be checked after slicing.", evidence_class="slicer_compatibility"))

    lock = _lock(config)
    if structural_floor_active(config, brief):
        min_walls = int(lock.get("min_wall_loops") or config.get("wall_loops") or 2)
        min_infill = int(lock.get("min_infill_density_pct") or 0)
        pattern = lock.get("infill_pattern")
        if int(config.get("wall_loops") or 0) < min_walls:
            rows.append(constraint_result("structural_walls", "fail", phase="pre_slice", detail=f"Wall count {config.get('wall_loops')} is below the structural floor {min_walls}.", evidence_class="engineering_heuristic"))
        else:
            rows.append(constraint_result("structural_walls", "pass", phase="pre_slice", detail=f"Wall count stays at or above {min_walls}.", evidence_class="engineering_heuristic"))
        if int(config.get("infill_density_pct") or 0) < min_infill:
            rows.append(constraint_result("structural_infill", "fail", phase="pre_slice", detail=f"Infill {config.get('infill_density_pct')}% is below the structural floor {min_infill}%.", evidence_class="engineering_heuristic"))
        else:
            rows.append(constraint_result("structural_infill", "pass", phase="pre_slice", detail="Infill stays at or above the structural floor.", evidence_class="engineering_heuristic"))
        if pattern and str(config.get("infill_pattern")) != str(pattern):
            rows.append(constraint_result("structural_pattern", "fail", phase="pre_slice", detail=f"Infill pattern must stay {pattern}.", evidence_class="engineering_heuristic"))
    baseline_shell = config.get("baseline_shell_thickness_mm") or {}
    current_shell = config.get("shell_thickness_mm") or {}
    if baseline_shell and current_shell and structural_floor_active(config, brief):
        if float(current_shell.get("top") or 0) + 1e-6 < float(baseline_shell.get("top") or 0):
            rows.append(constraint_result("shell_thickness", "fail", phase="pre_slice", detail="Top shell thickness dropped below the baseline.", evidence_class="geometry_derived"))
        else:
            rows.append(constraint_result("shell_thickness", "pass", phase="pre_slice", detail="Physical shell thickness is preserved.", evidence_class="geometry_derived"))

    if getattr(brief, "use_loaded_only", False):
        spool = ((config.get("material_recommendation") or {}).get("assigned_spool") or {})
        if not spool:
            rows.append(constraint_result("filament_available", "fail", phase="pre_slice", detail="Loaded-only mode has no assigned spool.", evidence_class="unknown"))
        else:
            rows.append(constraint_result("filament_available", "pass", phase="pre_slice", detail="A loaded spool is assigned. Remaining quantity is checked after the slice.", evidence_class="slicer_derived"))
            if spool.get("estimated_remaining_grams") is None:
                rows.append(constraint_result("remaining_filament_known", "unknown", phase="pre_slice", detail="Remaining filament quantity is unverified. The slice cannot be accepted for loaded-only use until quantity is known.", evidence_class="unknown"))

    if policy == "dedicated_support_material":
        rows.append(constraint_result(
            "dedicated_support_assignment",
            "fail",
            phase="pre_slice",
            detail="MANUAL_BAMBU_STUDIO_PREPARATION_REQUIRED: actual model/support assignments unverified.",
            evidence_class="slicer_compatibility",
        ))

    materials = config.get("materials") or []
    if len(set(materials)) > 1:
        rows.append(constraint_result(
            "single_material",
            "fail",
            phase="pre_slice",
            detail="MANUAL_BAMBU_STUDIO_PREPARATION_REQUIRED: multiple material assignments unverified.",
            evidence_class="slicer_compatibility",
        ))

    for row in config.get("process_settings") or []:
        if row.get("key") in LOCKED_PROCESS_KEYS and row.get("status") == "supported":
            rows.append(constraint_result("calibration_lock", "fail", phase="pre_slice", detail=f"{row['key']} was marked supported. Calibration stays locked.", evidence_class="user_calibration"))
    if not any(row["name"] == "calibration_lock" for row in rows):
        rows.append(constraint_result("calibration_lock", "pass", phase="pre_slice", detail="Temperature, flow, pressure advance and shrinkage are not applied as overrides.", evidence_class="user_calibration"))

    nozzle = config.get("nozzle_mm")
    if nozzle is None:
        rows.append(constraint_result("nozzle_known", "unknown", phase="pre_slice", detail="Nozzle diameter is unknown.", evidence_class="unknown"))
    else:
        rows.append(constraint_result("nozzle_known", "pass", phase="pre_slice", detail=f"Nozzle {nozzle} mm is recorded.", evidence_class="slicer_compatibility"))
    if printer and printer.get("stale") is True:
        rows.append(constraint_result("printer_fresh", "unknown", phase="pre_slice", detail="Printer configuration is stale. Do not treat it as a current hardware match.", evidence_class="unknown"))
    if (geometry or {}).get("ironing_required"):
        ironing = str((((config.get("advanced_settings") or {}).get("overrides") or {}).get("ironing_type")) or "no ironing")
        if ironing == "no ironing":
            rows.append(constraint_result("required_finish", "fail", phase="pre_slice", detail="The request keeps ironing. A faster unironed candidate cannot replace it.", evidence_class="engineering_heuristic"))
        else:
            rows.append(constraint_result("required_finish", "pass", phase="pre_slice", detail="Ironing remains enabled for the requested finish.", evidence_class="engineering_heuristic"))
    return rows


def post_slice_constraints(config: dict[str, Any], brief: Any, report: dict[str, Any] | None) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not report:
        return [constraint_result("slicer_report", "unknown", phase="post_slice", detail="No slicer report exists.", evidence_class="unknown")]
    verified = bool(report.get("verified"))
    rows.append(constraint_result(
        "slicer_verified",
        "pass" if verified else "fail",
        phase="post_slice",
        detail="The slice passed the studio verification gate." if verified else "The slice is not verified.",
        evidence_class="slicer_derived" if verified else "unknown",
    ))
    stats = report.get("stats") or {}
    inspection = report.get("toolpath_inspection")
    if report.get("toolpath_partial"):
        rows.append(constraint_result("toolpath_complete", "unknown", phase="post_slice", detail="The toolpath report is partial.", evidence_class="unknown"))
        inspection = None
    elif isinstance(inspection, dict) and "support_extrusion_segments" in inspection:
        rows.append(constraint_result("toolpath_complete", "pass", phase="post_slice", detail="Toolpath inspection includes a support-extrusion count.", evidence_class="slicer_derived"))
    else:
        rows.append(constraint_result("toolpath_complete", "unknown", phase="post_slice", detail="Toolpath inspection is missing. Absent data is not zero support extrusion.", evidence_class="unknown"))
        inspection = None

    policy = str(config.get("support_policy") or "")
    if policy == "strict_support_free":
        support_segments = None if not isinstance(inspection, dict) else inspection.get("support_extrusion_segments")
        enabled = None
        for row in config.get("process_settings") or []:
            if row.get("key") == "enable_support":
                enabled = str(row.get("value"))
        if support_segments is None or enabled is None:
            rows.append(constraint_result("strict_support_extrusion", "unknown", phase="post_slice", detail="Support extrusion or the applied support setting is missing.", evidence_class="unknown"))
        elif int(support_segments) == 0 and enabled == "0":
            rows.append(constraint_result("strict_support_extrusion", "pass", phase="post_slice", detail="Support is off and no support extrusion was counted.", evidence_class="slicer_derived"))
        else:
            rows.append(constraint_result("strict_support_extrusion", "fail", phase="post_slice", detail=f"Support setting {enabled} with {support_segments} support segments.", evidence_class="slicer_derived"))

    applied = report.get("applied_settings")
    if isinstance(applied, dict) and "ok" in applied:
        if applied.get("ok") and not applied.get("missing") and not applied.get("mismatches"):
            rows.append(constraint_result("settings_applied", "pass", phase="post_slice", detail="verify_applied_settings matched the sliced project.", evidence_class="slicer_derived"))
        else:
            detail = "Applied settings disagree: missing %s mismatches %s." % (applied.get("missing"), applied.get("mismatches"))
            rows.append(constraint_result("settings_applied", "fail", phase="post_slice", detail=detail, evidence_class="slicer_derived"))
    else:
        rows.append(constraint_result(
            "settings_applied",
            "unknown",
            phase="post_slice",
            detail="verify_applied_settings did not return a structured result. A verified flag is not a substitute.",
            evidence_class="unknown",
        ))

    minutes = stats.get("prediction_seconds")
    grams = stats.get("filament_grams")
    if getattr(brief, "time_constraint_hours", None) is not None:
        if minutes is None:
            rows.append(constraint_result("time_limit", "unknown", phase="post_slice", detail="Print time is missing, so the time limit cannot pass.", evidence_class="unknown"))
        elif float(minutes) > float(brief.time_constraint_hours) * 3600.0:
            rows.append(constraint_result("time_limit", "fail", phase="post_slice", detail="Predicted time exceeds the requested limit.", evidence_class="slicer_derived"))
        else:
            rows.append(constraint_result("time_limit", "pass", phase="post_slice", detail="Predicted time is inside the requested limit.", evidence_class="slicer_derived"))
    if getattr(brief, "material_limit_grams", None) is not None:
        if grams is None:
            rows.append(constraint_result("material_limit", "unknown", phase="post_slice", detail="Filament mass is missing, so the material limit cannot pass.", evidence_class="unknown"))
        elif float(grams) > float(brief.material_limit_grams):
            rows.append(constraint_result("material_limit", "fail", phase="post_slice", detail="Filament mass exceeds the requested limit.", evidence_class="slicer_derived"))
        else:
            rows.append(constraint_result("material_limit", "pass", phase="post_slice", detail="Filament mass is inside the requested limit.", evidence_class="slicer_derived"))

    if getattr(brief, "use_loaded_only", False):
        spool = ((config.get("material_recommendation") or {}).get("assigned_spool") or {})
        remaining = spool.get("estimated_remaining_grams")
        if remaining is None or grams is None:
            rows.append(constraint_result("remaining_filament", "unknown", phase="post_slice", detail="Insufficient or unverified remaining filament.", evidence_class="unknown"))
        elif float(remaining) < float(grams):
            rows.append(constraint_result("remaining_filament", "fail", phase="post_slice", detail="Remaining filament is below the sliced mass.", evidence_class="slicer_derived"))
        else:
            rows.append(constraint_result("remaining_filament", "pass", phase="post_slice", detail="Reported remaining filament covers the sliced mass.", evidence_class="slicer_derived"))
    return rows


# Unknown results on these names block publication. Other unknowns are disclosed.
BLOCKING_UNKNOWNS = {
    "valid_geometry",
    "strict_support_free_geometry",
    "strict_support_disabled",
    "strict_support_extrusion",
    "structural_walls",
    "structural_infill",
    "structural_pattern",
    "shell_thickness",
    "filament_available",
    "remaining_filament_known",
    "remaining_filament",
    "dedicated_support_assignment",
    "single_material",
    "calibration_lock",
    "nozzle_known",
    "slicer_verified",
    "toolpath_complete",
    "settings_applied",
    "time_limit",
    "material_limit",
    "printer_fresh",
}


def summarize_constraints(rows: list[dict[str, Any]]) -> dict[str, Any]:
    status = "pass"
    blocking_unknown = [row for row in rows if row["status"] == "unknown" and row["name"] in BLOCKING_UNKNOWNS]
    if any(row["status"] == "fail" for row in rows):
        status = "fail"
    elif blocking_unknown:
        status = "unknown"
    return {
        "status": status,
        "passed": status == "pass",
        "results": rows,
        "blocking_unknowns": [row["name"] for row in blocking_unknown],
        "note": "Unknown constraint evidence is not treated as a pass.",
    }
