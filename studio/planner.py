"""Purpose-driven design and manufacturing planner + bounded slicing optimization.

Keeps geometric improvements, unverified engineering estimates, slicer-verified
settings, and physical test evidence strictly separated. Never invents load ratings.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable

from studio.intent import DesignBrief, assess_brief_questions, infer_purpose_kind
from studio.printer_intelligence import (
    default_printer_config,
    plan_dual_nozzle_assignment,
    recommend_loaded_material,
)

SimulationHook = Callable[[DesignBrief, dict[str, Any]], dict[str, Any]]


def _resolve_objective(brief: DesignBrief, requested: str | None) -> str:
    obj = str(requested or brief.manufacturing_objective or "automatic").strip().lower()
    if obj in {"maximum_visual_quality", "fastest_acceptable", "balanced", "automatic"}:
        if obj == "automatic":
            purpose = infer_purpose_kind(brief)
            if purpose == "decorative" or brief.surface_appearance == "high_detail":
                return "maximum_visual_quality"
            if brief.time_constraint_hours is not None and brief.time_constraint_hours <= 2.5:
                return "fastest_acceptable"
            return "balanced"
        return obj
    return "balanced"


def plan_purpose_driven_manufacturing(
    brief: DesignBrief,
    printer_config: dict[str, Any] | None = None,
    *,
    parts: list[dict[str, Any]] | None = None,
    use_loaded_only: bool = False,
    objective: str | None = None,
    simulation_hook: SimulationHook | None = None,
) -> dict[str, Any]:
    """Jointly plan geometry improvements and manufacturing settings from intended use."""
    cfg = printer_config or default_printer_config()
    purpose = infer_purpose_kind(brief)
    resolved_obj = _resolve_objective(brief, objective)
    questions = assess_brief_questions(brief)

    material_rec = recommend_loaded_material(
        brief,
        cfg,
        use_loaded_only=use_loaded_only,
        estimated_grams=brief.material_limit_grams,
    )
    chosen_material = material_rec["recommended_material"]

    # Installed calibration overrides for the chosen material (never silently discard user calibration)
    cal_profiles = cfg.get("calibration_profiles") or {}
    preserved_calibration = cal_profiles.get(chosen_material) or cal_profiles.get(chosen_material.upper())

    # Joint geometry & manufacturing plan
    geometric_improvements: list[str] = []
    wall_loops = 3
    infill_pct = 15
    infill_pattern = "gyroid"
    layer_height_mm = 0.20
    variable_layer_height = False
    seam_position = "aligned"
    support_strategy = "normal_auto"
    clearance_mm = 0.25
    shrinkage_comp_pct = 0.0

    if purpose == "functional":
        geometric_improvements.extend(
            [
                "Add load-bearing ribs or gussets aligned with primary load path.",
                "Apply fillets at internal stress-concentration corners.",
                "Orient primary tensile/bending axis along XY layer planes rather than Z layer lines.",
            ]
        )
        wall_loops = 4 if brief.impact_resistance == "high" or brief.expected_loads else 3
        infill_pattern = "gyroid" if brief.impact_resistance == "high" else "cubic"
        infill_pct = 25 if brief.expected_loads else 20
        layer_height_mm = 0.20
        seam_position = "back"
    elif purpose == "precision":
        geometric_improvements.extend(
            [
                "Apply explicit mating clearances (0.25 mm sliding / 0.15 mm snug) and bed-edge chamfer (0.4 mm).",
                "Prefer vertical bore axes for roundness; use teardrop crowns for horizontal holes.",
            ]
        )
        wall_loops = 3
        infill_pattern = "gyroid"
        infill_pct = 20
        layer_height_mm = 0.16 if brief.dimensional_accuracy == "precision" else 0.20
        clearance_mm = 0.20 if brief.dimensional_accuracy == "precision" else 0.25
        if chosen_material in {"abs", "asa"}:
            shrinkage_comp_pct = 0.4
    elif purpose == "decorative":
        geometric_improvements.extend(
            [
                "Preserve fine surface relief and avoid unnecessary structural bulk.",
                "Place rear/underside flat or keyed base to minimize visible support scars.",
            ]
        )
        wall_loops = 2
        infill_pattern = "adaptive_cubic"
        infill_pct = 10
        layer_height_mm = 0.12 if resolved_obj == "maximum_visual_quality" else 0.16
        variable_layer_height = resolved_obj == "maximum_visual_quality"
        seam_position = "back"
        support_strategy = "tree_auto"
    else:  # hybrid
        geometric_improvements.extend(
            [
                "Keep functional interface in exact parametric CAD with 0.25 mm assembly clearance.",
                "Keep organic/artistic geometry as high-detail mesh mated via keyed socket.",
            ]
        )
        wall_loops = 3
        infill_pattern = "gyroid"
        infill_pct = 15
        layer_height_mm = 0.16
        support_strategy = "tree_auto"

    if resolved_obj == "fastest_acceptable":
        layer_height_mm = max(layer_height_mm, 0.24)
        variable_layer_height = False
    elif resolved_obj == "maximum_visual_quality":
        layer_height_mm = min(layer_height_mm, 0.12)

    nozzle_plan = None
    if parts:
        nozzle_plan = plan_dual_nozzle_assignment(parts, cfg)

    plan = {
        "purpose_kind": purpose,
        "requested_objective": str(objective or brief.manufacturing_objective or "automatic"),
        "resolved_objective": resolved_obj,
        "clarifying_questions": questions,
        "material_recommendation": material_rec,
        "preserved_calibration_profile": preserved_calibration,
        "nozzle_plan": nozzle_plan,
        "print_settings": {
            "material": chosen_material,
            "layer_height_mm": layer_height_mm,
            "variable_layer_height": variable_layer_height,
            "wall_loops": wall_loops,
            "infill_density_pct": infill_pct,
            "infill_pattern": infill_pattern,
            "seam_position": seam_position,
            "support_strategy": support_strategy,
            "mating_clearance_mm": clearance_mm,
            "shrinkage_compensation_pct": shrinkage_comp_pct,
        },
        "evidence": {
            "geometric_improvements": geometric_improvements,
            "engineering_estimates": {
                "load_rating": "unverified",
                "note": "Wall count and infill choices are manufacturing heuristics, not FEA or physical load ratings.",
            },
            "slicer_verified_settings": None,
            "physical_test_evidence": {
                "status": "none_performed",
                "required_checks": ["Fit/clearance check", "Load/stress test"] if purpose in {"functional", "precision"} else ["Visual surface inspection"],
            },
        },
    }

    if simulation_hook is not None:
        plan["structural_simulation"] = simulation_hook(brief, plan)
    else:
        plan["structural_simulation"] = {
            "status": "not_configured",
            "note": "Extension hook available for future FEA/structural simulation.",
        }
    return plan


def optimize_slicing_configurations(
    project: Path,
    brief: DesignBrief,
    printer_config: dict[str, Any] | None = None,
    *,
    slice_runner: Callable[[Path, dict[str, Any]], dict[str, Any]] | None = None,
    objective: str | None = None,
) -> dict[str, Any]:
    """Compare up to 3 bounded candidate print configurations using live or mocked slicer."""
    base_plan = plan_purpose_driven_manufacturing(brief, printer_config, objective=objective)
    base_settings = dict(base_plan["print_settings"])
    purpose = base_plan["purpose_kind"]

    # Bounded to 3 distinct configurations
    candidates: list[dict[str, Any]] = [
        {
            "name": "maximum_visual_quality",
            "layer_height_mm": min(0.12, base_settings["layer_height_mm"]),
            "wall_loops": base_settings["wall_loops"],
            "infill_density_pct": base_settings["infill_density_pct"],
            "infill_pattern": base_settings["infill_pattern"],
            "variable_layer_height": True,
        },
        {
            "name": "balanced",
            "layer_height_mm": 0.20 if purpose != "decorative" else 0.16,
            "wall_loops": base_settings["wall_loops"],
            "infill_density_pct": base_settings["infill_density_pct"],
            "infill_pattern": base_settings["infill_pattern"],
            "variable_layer_height": False,
        },
        {
            "name": "fastest_acceptable",
            "layer_height_mm": 0.24 if purpose != "precision" else 0.20,
            "wall_loops": max(2, base_settings["wall_loops"] - (1 if purpose == "decorative" else 0)),
            "infill_density_pct": max(10, base_settings["infill_density_pct"] - 5),
            "infill_pattern": base_settings["infill_pattern"],
            "variable_layer_height": False,
        },
    ]

    evaluated: list[dict[str, Any]] = []
    for cand in candidates:
        if slice_runner is not None:
            metrics = slice_runner(project, cand)
            verified = bool(metrics.get("verified", True))
        else:
            # Deterministic analytical estimate when no slicer binary is invoked
            lh = cand["layer_height_mm"]
            est_minutes = round(45.0 * (0.20 / lh) * (1.0 + cand["infill_density_pct"] / 100.0), 1)
            est_grams = round(28.0 * (0.85 + cand["infill_density_pct"] / 100.0), 1)
            metrics = {
                "estimated_time_minutes": est_minutes,
                "estimated_filament_grams": est_grams,
                "verified": False,
                "source": "analytical_estimate",
            }
            verified = False

        # Never violate time or material constraints if explicitly set
        feasible = True
        if brief.time_constraint_hours is not None and metrics.get("estimated_time_minutes") is not None:
            if float(metrics["estimated_time_minutes"]) > float(brief.time_constraint_hours) * 60.0:
                feasible = False
        if brief.material_limit_grams is not None and metrics.get("estimated_filament_grams") is not None:
            if float(metrics["estimated_filament_grams"]) > float(brief.material_limit_grams):
                feasible = False

        evaluated.append(
            {
                "config": cand,
                "metrics": metrics,
                "feasible": feasible,
                "slicer_verified": verified,
            }
        )

    resolved = base_plan["resolved_objective"]
    feasible_rows = [row for row in evaluated if row["feasible"]] or evaluated
    selected = next((r for r in feasible_rows if r["config"]["name"] == resolved), feasible_rows[0])

    return {
        "resolved_objective": resolved,
        "selected": selected,
        "alternatives": evaluated,
        "preserved_calibration_profile": base_plan["preserved_calibration_profile"],
    }


def record_print_outcome(
    project: Path,
    *,
    status: str,
    notes: str = "",
    dimension_error_mm: float | None = None,
    bed_adhesion_ok: bool | None = None,
    surface_quality_rating: int | None = None,
) -> dict[str, Any]:
    """Record a user-reported physical print outcome to inform future iterations."""
    reports = project / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    path = reports / "print_outcomes.json"
    existing: list[dict[str, Any]] = []
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                existing = loaded
        except (OSError, json.JSONDecodeError):
            existing = []
    entry = {
        "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "status": status,
        "notes": notes,
        "dimension_error_mm": dimension_error_mm,
        "bed_adhesion_ok": bed_adhesion_ok,
        "surface_quality_rating": surface_quality_rating,
    }
    existing.append(entry)
    path.write_text(json.dumps(existing, indent=2), encoding="utf-8")
    return entry
