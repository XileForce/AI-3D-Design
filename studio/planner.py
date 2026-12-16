"""Purpose-driven manufacturing planner.

Geometric improvements, engineering estimates, slicer-verified settings, and
physical test evidence stay separate. Print time and filament consumption come
from a verified Bambu Studio slice. A mesh-volume figure is labeled as a
non-authoritative estimate and is never selected as a successful plan.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from studio.intent import (
    DesignBrief,
    assess_brief_questions,
    infer_purpose_kind,
    normalize_manufacturing_objective,
    normalize_support_policy,
)
from studio.printer_intelligence import (
    default_printer_config,
    plan_dual_nozzle_assignment,
    recommend_loaded_material,
    recommend_support_filament,
)
from studio.slicer import NOZZLE_PROCESS_MAP

SimulationHook = Callable[[DesignBrief, dict[str, Any]], dict[str, Any]]
SliceRunner = Callable[[Path, dict[str, Any]], dict[str, Any]]

# Process keys Bambu Studio H2D presets actually accept as project overrides.
SUPPORTED_PROCESS_KEYS = {
    "layer_height",
    "wall_loops",
    "sparse_infill_density",
    "sparse_infill_pattern",
    "enable_support",
    "support_type",
    "seam_position",
    "brim_type",
    "top_shell_layers",
    "bottom_shell_layers",
    "ironing_type",
    "enable_wrapping_detection",
    "interlocking_beam",
    "wall_generator",
    "top_surface_pattern",
    "detect_thin_wall",
    "elefant_foot_compensation",
    "fuzzy_skin",
    "print_sequence",
    "filament_map_mode",
}
# Never applied as invented overrides. User calibration is referenced, not rewritten.
UNAPPLIED_OVERRIDE_KEYS = {
    "nozzle_temperature",
    "filament_flow_ratio",
    "pressure_advance",
    "shrinkage_compensation",
    "variable_layer_height",
}


def resolve_manufacturing_objective(brief: DesignBrief, requested: str | None = None) -> str:
    """Return a canonical objective. Unknown names raise. Automatic is inferred."""
    key = normalize_manufacturing_objective(requested if requested is not None else brief.manufacturing_objective)
    if key != "automatic":
        return key
    purpose = infer_purpose_kind(brief)
    if purpose == "precision" or brief.dimensional_accuracy in {"tight", "precision"}:
        return "precision"
    if purpose == "decorative" or brief.surface_appearance == "high_detail":
        return "visual_quality"
    if brief.expected_loads or brief.impact_resistance == "high" or purpose == "functional" and brief.expected_loads:
        return "strength"
    if purpose == "functional" and brief.impact_resistance == "high":
        return "strength"
    if brief.expected_loads:
        return "strength"
    if brief.material_limit_grams is not None and float(brief.material_limit_grams) <= 40:
        return "minimum_material"
    if brief.time_constraint_hours is not None and float(brief.time_constraint_hours) <= 2.5:
        return "fastest"
    if purpose == "functional":
        return "strength" if brief.expected_loads or brief.impact_resistance == "high" else "balanced"
    return "balanced"


def _objective_settings(brief: DesignBrief, objective: str, material: str) -> dict[str, Any]:
    """Settings that differ for every supported objective. Strength never sheds walls to save time."""
    purpose = infer_purpose_kind(brief)
    if objective == "strength":
        walls = 5 if brief.impact_resistance == "high" or brief.expected_loads else 4
        return {
            "layer_height_mm": 0.20,
            "wall_loops": walls,
            "top_shell_layers": 6,
            "bottom_shell_layers": 5,
            "infill_density_pct": 20,
            "infill_pattern": "gyroid",
            "seam_position": "back",
            "support_strategy": "normal_auto",
            "brim_type": "auto_brim",
            "orientation": "primary_load_in_xy",
            "variable_layer_height_proposed": False,
            "mating_clearance_mm": 0.25,
            "locked_structural": {"min_wall_loops": 4, "infill_pattern": "gyroid", "min_infill_density_pct": 15},
            "reasons": [
                "Wall count and gyroid infill follow the strength objective.",
                "The primary load direction is kept in the XY plane so layer lines are not the tensile path.",
                "Infill is not raised to a solid block; extra walls carry more of a printed part than infill percentage alone.",
            ],
        }
    if objective == "visual_quality":
        self_supporting_vessel = any(
            w in (brief.description or "").lower() for w in ("vase", "vessel", "planter", "cup", "bowl")
        )
        return {
            "layer_height_mm": 0.12,
            "wall_loops": 2,
            "top_shell_layers": 6,
            "bottom_shell_layers": 4,
            "infill_density_pct": 8,
            "infill_pattern": "cubic",
            "seam_position": "back",
            "support_strategy": "none" if self_supporting_vessel else "tree_auto",
            "brim_type": "no_brim",
            "orientation": "preserve_visible_faces",
            "variable_layer_height_proposed": True,
            "mating_clearance_mm": 0.30,
            "locked_structural": None,
            "reasons": [
                "A 0.12 mm layer on the installed or proposed nozzle favors surface detail.",
                "Internal infill is reduced because the part is decorative.",
                "The seam is placed on the back face. Variable layer height is proposed only and is not marked applied.",
            ],
        }
    if objective == "precision":
        tight = brief.dimensional_accuracy == "precision"
        return {
            "layer_height_mm": 0.16 if not tight else 0.12,
            "wall_loops": 3,
            "top_shell_layers": 5,
            "bottom_shell_layers": 4,
            "infill_density_pct": 15,
            "infill_pattern": "gyroid",
            "seam_position": "aligned",
            "support_strategy": "normal_auto",
            "brim_type": "outer_brim",
            "orientation": "fit_critical_holes_vertical",
            "variable_layer_height_proposed": False,
            "mating_clearance_mm": 0.20 if tight else 0.25,
            "locked_structural": None,
            "reasons": [
                "Fit-critical holes stay vertical. Horizontal holes are not treated as round.",
                f"Mating clearance is {0.20 if tight else 0.25:.2f} mm. That is a starting FDM gap, not a measured fit.",
                "Temperature, flow, pressure advance, and shrinkage are not overridden. A saved calibration profile is referenced only.",
            ],
        }
    if objective == "fastest":
        return {
            "layer_height_mm": 0.24 if purpose != "precision" else 0.20,
            "wall_loops": 2,
            "top_shell_layers": 4,
            "bottom_shell_layers": 3,
            "infill_density_pct": 10,
            "infill_pattern": "grid",
            "seam_position": "aligned",
            "support_strategy": "normal_auto",
            "brim_type": "no_brim",
            "orientation": "minimum_z",
            "variable_layer_height_proposed": False,
            "mating_clearance_mm": 0.25,
            "locked_structural": None,
            "reasons": ["Draft layer height and fewer walls shorten the print when strength is not the objective."],
        }
    if objective == "minimum_material":
        return {
            "layer_height_mm": 0.24,
            "wall_loops": 2,
            "top_shell_layers": 3,
            "bottom_shell_layers": 3,
            "infill_density_pct": 5,
            "infill_pattern": "gyroid",
            "seam_position": "aligned",
            "support_strategy": "tree_auto",
            "brim_type": "no_brim",
            "orientation": "minimum_support_contact",
            "variable_layer_height_proposed": False,
            "mating_clearance_mm": 0.25,
            "locked_structural": None,
            "reasons": ["Walls and infill are reduced to cut filament. This is not a strength configuration."],
        }
    return {
        "layer_height_mm": 0.20 if purpose != "decorative" else 0.16,
        "wall_loops": 3 if purpose != "decorative" else 2,
        "top_shell_layers": 5,
        "bottom_shell_layers": 4,
        "infill_density_pct": 15 if purpose != "decorative" else 10,
        "infill_pattern": "gyroid",
        "seam_position": "back",
        "support_strategy": "normal_auto" if purpose != "decorative" else "tree_auto",
        "brim_type": "auto_brim",
        "orientation": "largest_flat_face_on_bed",
        "variable_layer_height_proposed": False,
        "mating_clearance_mm": 0.25,
        "locked_structural": None,
        "reasons": ["Balanced uses the everyday 0.20 mm H2D process unless the part is decorative."],
    }


def _layer_supported(nozzle_mm: float, layer_mm: float) -> bool:
    table = NOZZLE_PROCESS_MAP.get(round(float(nozzle_mm), 1)) or {}
    return any(abs(float(layer_mm) - float(key)) < 0.001 for key in table)


def _nozzle_choice(brief: DesignBrief, objective: str, printer_config: dict[str, Any]) -> dict[str, Any]:
    nozzles = printer_config.get("nozzles") or {}
    installed = []
    for side in ("left", "right"):
        entry = nozzles.get(side) or {}
        diameter = entry.get("diameter_mm")
        if diameter is not None:
            installed.append({"side": side, "diameter_mm": float(diameter), "material": entry.get("material"), "provenance": entry.get("provenance")})
    preferred = 0.2 if objective == "visual_quality" else float(brief.nozzle_mm or 0.4)
    match = next((item for item in installed if abs(item["diameter_mm"] - preferred) < 0.05), None)
    if match:
        return {
            "nozzle_mm": match["diameter_mm"],
            "side": match["side"],
            "source": "installed",
            "hardware_change_required": False,
            "installed": installed,
        }
    fallback = installed[0] if installed else {"side": None, "diameter_mm": float(brief.nozzle_mm or 0.4), "material": None}
    change = objective == "visual_quality" and preferred == 0.2 and abs(float(fallback["diameter_mm"]) - 0.2) > 0.05
    use_change = bool(change and brief.hardware_changes_acceptable)
    chosen = preferred if use_change else float(fallback["diameter_mm"])
    if not _layer_supported(chosen, 0.12) and objective == "visual_quality":
        chosen = float(fallback["diameter_mm"])
        use_change = False
    return {
        "nozzle_mm": chosen,
        "side": fallback.get("side"),
        "source": "proposed_hardware_change" if use_change else "installed_or_requested",
        "hardware_change_required": bool(change and not use_change),
        "proposed_nozzle_mm": 0.2 if change else None,
        "installed": installed,
        "note": (
            "A 0.2 mm nozzle is not installed. The plan keeps the installed nozzle unless a hardware change is accepted."
            if change and not use_change
            else "Nozzle selection uses an installed nozzle or an explicitly accepted hardware change."
        ),
    }


def select_advanced_slicer_settings(
    brief: DesignBrief,
    *,
    objective: str,
    material: str,
    printability: dict[str, Any] | None = None,
    multi_material: bool = False,
    dedicated_support: bool = False,
    sequential_ok: bool = False,
    permanent_interface: bool = False,
) -> dict[str, Any]:
    """Select verified Bambu Studio 02.09.02.65 H2D advanced surface & protection settings."""
    mat_low = str(material or "pla").lower()
    metrics = (printability or {}).get("surface_metrics") or {}
    findings = (printability or {}).get("findings") or []
    exposed_top = float(metrics.get("exposed_horizontal_top_area_mm2", 0.0) or 0.0)
    topmost_top = float(metrics.get("topmost_horizontal_area_mm2", 0.0) or 0.0)
    has_thin = any(f.get("category") in {"thin_features", "nozzle_challenge"} for f in findings)

    # 1. Adaptive ironing: never universal; requires large exposed horizontal surface + compatible material + visual/precision goal
    ironing_compat = not ("tpu" in mat_low)
    intent = f"{brief.description} {brief.surface_appearance} {brief.revision_instructions}".lower()
    visible = objective in {"visual_quality", "precision"} or any(
        word in intent for word in ("decorative", "display base", "smooth", "enable ironing"))
    if ironing_compat and visible and not brief.fit_critical_measurements and not any(
        word in intent for word in ("no ironing", "disable ironing", "hidden surface", "without ironing")
    ) and (exposed_top >= 120.0 or topmost_top >= 80.0):
        ironing_type = "topmost" if topmost_top >= 80.0 and exposed_top < topmost_top * 1.4 else "top"
        ironing_reason = f"Exposed top horizontal area ({exposed_top:.1f} mm^2) benefits from '{ironing_type}' ironing."
    else:
        ironing_type = "no ironing"
        ironing_reason = "Ironing disabled by default (insufficient flat exposed area, non-surface objective, or flexible material)."

    # 2. Clumping detection by probing: default enabled for by-layer, incompatible with sequential by-object
    print_sequence = "by object" if sequential_ok else "by layer"
    if print_sequence == "by layer":
        clumping = "1"
        clumping_reason = "Clumping detection enabled by default for layer-by-layer H2D printing."
    else:
        clumping = "0"
        clumping_reason = "Clumping detection disabled when sequential by-object printing is active."

    # 3. Beam interlocking: selective for permanent multi-material interfaces only
    interlocking = "1" if (multi_material and permanent_interface and not dedicated_support) else "0"
    interlocking_reason = (
        "Enabled for permanent multi-material mechanical interface."
        if interlocking == "1"
        else "Disabled for single-material or removable support interface printing."
    )


    # 5. Wall generator & surface settings
    wall_generator = "arachne" if (has_thin or objective == "visual_quality") else "classic"
    detect_thin_wall = "1" if has_thin else "0"
    top_surface_pattern = "monotonicline"

    overrides = {
        "ironing_type": ironing_type,
        "enable_wrapping_detection": clumping,
        "interlocking_beam": interlocking,
        "wall_generator": wall_generator,
        "top_surface_pattern": top_surface_pattern,
        "detect_thin_wall": detect_thin_wall,
        "print_sequence": print_sequence,
        "fuzzy_skin": "none",
    }
    return {
        "overrides": overrides,
        "reasons": {
            "ironing_type": ironing_reason,
            "enable_wrapping_detection": clumping_reason,
            "interlocking_beam": interlocking_reason,
            "wall_generator": f"Selected '{wall_generator}' based on thin-feature findings and objective '{objective}'.",
        },
        "note": "Calibrated ironing flow/speed/spacing/inset are preserved from user/system presets and never invented.",
    }


def _process_settings(settings: dict[str, Any]) -> list[dict[str, Any]]:
    proposed = [
        ("layer_height", f"{float(settings['layer_height_mm']):.2f}", "supported"),
        ("wall_loops", str(int(settings["wall_loops"])), "supported"),
        ("top_shell_layers", str(int(settings["top_shell_layers"])), "supported"),
        ("bottom_shell_layers", str(int(settings["bottom_shell_layers"])), "supported"),
        ("sparse_infill_density", f"{int(settings['infill_density_pct'])}%", "supported"),
        ("sparse_infill_pattern", str(settings["infill_pattern"]), "supported"),
        ("seam_position", str(settings["seam_position"]), "supported"),
        ("brim_type", str(settings["brim_type"]), "supported"),
        ("enable_support", "0" if settings["support_strategy"] in {"none", "off"} else "1", "supported"),
        ("support_type", "tree(auto)" if "tree" in str(settings["support_strategy"]) else "normal(auto)", "supported"),
        ("variable_layer_height", "proposed" if settings.get("variable_layer_height_proposed") else "off", "unsupported"),
        ("nozzle_temperature", "preserved-calibration-only", "unsupported"),
        ("filament_flow_ratio", "preserved-calibration-only", "unsupported"),
        ("pressure_advance", "preserved-calibration-only", "unsupported"),
        ("shrinkage_compensation", "not-applied", "unsupported"),
    ]
    for adv_k, adv_v in (settings.get("advanced_overrides") or {}).items():
        proposed.append((str(adv_k), str(adv_v), "supported"))
    rows = []
    for key, value, status in proposed:
        if status == "supported" and key not in SUPPORTED_PROCESS_KEYS:
            status = "unsupported"
        rows.append({"key": key, "value": value, "status": status})
    return rows


def _feature_requests(objective: str, purpose: str) -> list[str]:
    if objective == "strength":
        return ["structural_gusset"]
    if objective == "precision" or purpose == "precision":
        return ["counterbored_hole", "heat_set_insert_boss"]
    if purpose == "hybrid":
        return ["keyed_alignment_socket", "keyed_alignment_pin"]
    return []


def geometry_consumption_estimate(stl_path: Path, config: dict[str, Any]) -> dict[str, Any] | None:
    """Volume-based figure with an explicit uncertainty statement. Not a slicer result."""
    if not stl_path.is_file():
        return None
    try:
        import trimesh
        from studio.specs import profile

        mesh = trimesh.load(stl_path, force="mesh", process=False)
        volume = float(getattr(mesh, "volume", 0.0) or 0.0)
        if volume <= 0:
            return None
        rec = profile(str(config.get("material") or "pla"))
        density = float(rec.get("filament_density") or 1.24) / 1000.0
        infill = float(config.get("infill_density_pct") or 15) / 100.0
        fill = min(1.0, 0.18 + 0.82 * infill)
        speed = float(rec.get("filament_max_volumetric_speed") or 12.0)
        grams = volume * density * fill
        minutes = (volume * fill / speed) / 60.0 if speed > 0 else None
    except Exception:
        return None
    return {
        "estimated_filament_grams": round(grams, 1),
        "estimated_time_minutes": None if minutes is None else round(minutes, 1),
        "source": "geometric_volume_estimate",
        "authoritative": False,
        "verified": False,
        "uncertainty": (
            "Computed from mesh volume, the filament density, and the profile volumetric cap. "
            "Travel, acceleration, cooling, and supports are ignored. This is not a Bambu Studio result."
        ),
    }


def build_manufacturing_configuration(
    brief: DesignBrief,
    printer_config: dict[str, Any],
    *,
    objective: str,
    material_rec: dict[str, Any],
    preserved_calibration: dict[str, Any] | None,
    printability: dict[str, Any] | None = None,
) -> dict[str, Any]:
    settings = dict(_objective_settings(brief, objective, material_rec["recommended_material"]))
    support_policy = normalize_support_policy(getattr(brief, "support_policy", "automatic"))
    material = material_rec["recommended_material"]
    support_mat_rec = None
    if support_policy == "strict_support_free":
        settings["support_strategy"] = "none"
        settings["reasons"] = list(settings["reasons"]) + ["Strict support-free policy active: generated supports disabled."]
    elif support_policy == "prefer_support_free":
        has_blocking_overhang = any(
            f.get("category") in {"horizontal_lip", "floating_region", "shallow_overhang", "bed_contact_stability"}
            for f in ((printability or {}).get("findings") or [])
        )
        settings["support_strategy"] = "tree_auto" if has_blocking_overhang else "none"
    elif support_policy == "dedicated_support_material":
        support_mat_rec = recommend_support_filament(material, printer_config, support_policy=support_policy)
        settings["support_strategy"] = "tree_auto"
        settings["reasons"] = list(settings["reasons"]) + [support_mat_rec.get("note", "Dedicated support filament evaluated.")]

    multi_material = bool(len(getattr(brief, "materials", []) or []) > 1)
    dedicated_sup = bool(support_mat_rec and support_mat_rec.get("loaded_match"))
    adv = select_advanced_slicer_settings(
        brief,
        objective=objective,
        material=material,
        printability=printability,
        multi_material=multi_material,
        dedicated_support=dedicated_sup,
    )
    settings["advanced_overrides"] = adv["overrides"]

    nozzle = _nozzle_choice(brief, objective, printer_config)
    spool = material_rec.get("assigned_spool") or {}
    if spool.get("routing_known") and spool.get("nozzle_target") in {"left","right"}:
        side = spool["nozzle_target"]
        routed = (printer_config.get("nozzles") or {}).get(side) or {}
        if routed.get("diameter_mm"):
            nozzle.update(side=side, nozzle_mm=float(routed["diameter_mm"]), source="reported_routing")
    nozzle["routing_verified"] = bool(spool.get("routing_known") and spool.get("nozzle_target") == nozzle.get("side"))
    layer = float(settings["layer_height_mm"])
    if not _layer_supported(nozzle["nozzle_mm"], layer):
        compatible = sorted(NOZZLE_PROCESS_MAP.get(round(float(nozzle["nozzle_mm"]), 1), {}))
        replacement = min(compatible, key=lambda item: abs(item - layer)) if compatible else layer
        settings = dict(settings)
        settings["layer_height_mm"] = replacement
        settings["reasons"] = list(settings["reasons"]) + [
            f"{layer:.2f} mm is not a supported layer height for a {nozzle['nozzle_mm']} mm nozzle. Using {replacement:.2f} mm."
        ]
        layer = replacement
    plate = (printer_config.get("build_plate") or {}).get("selected")
    process = _process_settings(settings)
    from studio.slicer import MATERIAL_FILAMENT_MAP

    return {
        "objective": objective,
        "support_policy": support_policy,
        "support_material_recommendation": support_mat_rec,
        "dedicated_support": {"recommended":bool(support_mat_rec),
                              "available":bool((support_mat_rec or {}).get("loaded_match")),
                              "assigned":False, "assignment_verified":False, "slicing_verified":False},
        "printer_profile": "Bambu Lab H2D",
        "nozzle_mm": nozzle["nozzle_mm"],
        "nozzle": nozzle,
        "material": material,
        "filament_preset": MATERIAL_FILAMENT_MAP.get(material),
        "filament_variant": (material_rec.get("assigned_spool") or {}).get("brand") or material,
        "build_plate": plate,
        "build_plate_required": plate is None,
        "layer_height_mm": layer,
        "wall_loops": int(settings["wall_loops"]),
        "top_shell_layers": int(settings["top_shell_layers"]),
        "bottom_shell_layers": int(settings["bottom_shell_layers"]),
        "infill_density_pct": int(settings["infill_density_pct"]),
        "infill_pattern": settings["infill_pattern"],
        "support_strategy": settings["support_strategy"],
        "supports": settings["support_strategy"] not in {"none", "off"},
        "seam_position": settings["seam_position"],
        "orientation": settings["orientation"],
        "brim_type": settings["brim_type"],
        "mating_clearance_mm": settings["mating_clearance_mm"],
        "advanced_settings": adv,
        "process_settings": process,
        "supported_process_overrides": [row for row in process if row["status"] == "supported"],
        "unsupported_process_overrides": [row for row in process if row["status"] != "supported"],
        "calibration_profile": preserved_calibration,
        "calibration_applied_as_override": False,
        "variable_layer_height_proposed": bool(settings["variable_layer_height_proposed"]),
        "variable_layer_height_applied": False,
        "locked_structural": settings["locked_structural"],
        "reasons": settings["reasons"],
        "hardware_change_required": bool(nozzle.get("hardware_change_required") or material_rec.get("status") == "blocker"),
        "material_recommendation": material_rec,
    }


def _candidates_for(config: dict[str, Any]) -> list[dict[str, Any]]:
    """Up to three purpose-specific configurations. Strength candidates keep the structural lock."""
    objective = config["objective"]
    base = {
        "material": config["material"],
        "nozzle_mm": config["nozzle_mm"],
        "infill_pattern": config["infill_pattern"],
        "support_strategy": config["support_strategy"],
        "seam_position": config["seam_position"],
        "orientation": config["orientation"],
        "brim_type": config["brim_type"],
        "top_shell_layers": config["top_shell_layers"],
        "bottom_shell_layers": config["bottom_shell_layers"],
    }
    lock = config.get("locked_structural") or {}
    if objective == "strength":
        min_walls = int(lock.get("min_wall_loops") or 4)
        pattern = str(lock.get("infill_pattern") or "gyroid")
        min_infill = int(lock.get("min_infill_density_pct") or 15)
        rows = [
            ("strength_walls", 0.20, max(min_walls, config["wall_loops"]), max(min_infill, 20)),
            ("strength_layer_bond", 0.16, max(min_walls, 4), max(min_infill, 20)),
            ("strength_reinforcement", 0.20, max(min_walls, 4), max(min_infill, 25)),
        ]
        return [{**base, "name": name, "layer_height_mm": layer, "wall_loops": walls, "infill_density_pct": infill, "infill_pattern": pattern} for name, layer, walls, infill in rows]
    if objective == "visual_quality":
        rows = [
            ("visual_fine_layers", min(0.12, config["layer_height_mm"]), config["wall_loops"], config["infill_density_pct"]),
            ("visual_seam_control", 0.16, config["wall_loops"], config["infill_density_pct"]),
            ("visual_low_infill", 0.16, max(2, config["wall_loops"]), min(8, config["infill_density_pct"])),
        ]
    elif objective == "precision":
        rows = [
            ("precision_vertical_fit", config["layer_height_mm"], config["wall_loops"], config["infill_density_pct"]),
            ("precision_standard_layer", 0.20, config["wall_loops"], config["infill_density_pct"]),
            ("precision_fine_layer", 0.12, config["wall_loops"], config["infill_density_pct"]),
        ]
    elif objective == "fastest":
        rows = [
            ("fastest_draft", 0.24, config["wall_loops"], config["infill_density_pct"]),
            ("fastest_standard", 0.20, config["wall_loops"], config["infill_density_pct"]),
            ("fastest_fewer_walls", 0.24, max(2, config["wall_loops"]), max(8, config["infill_density_pct"] - 2)),
        ]
    elif objective == "minimum_material":
        rows = [
            ("minimum_material_sparse", 0.24, 2, 5),
            ("minimum_material_light", 0.20, 2, 8),
            ("minimum_material_shells", 0.24, 3, 5),
        ]
    else:
        rows = [
            ("balanced_standard", config["layer_height_mm"], config["wall_loops"], config["infill_density_pct"]),
            ("balanced_finer", 0.16, config["wall_loops"], config["infill_density_pct"]),
            ("balanced_draft", 0.24, max(2, config["wall_loops"] - 1), max(10, config["infill_density_pct"] - 5)),
        ]
    return [
        {**base, "name": name, "layer_height_mm": layer, "wall_loops": walls, "infill_density_pct": infill}
        for name, layer, walls, infill in rows[:3]
    ]


def _feasible(brief: DesignBrief, metrics: dict[str, Any]) -> tuple[bool, str]:
    if not metrics.get("verified"):
        return False, "Slice is not verified."
    if metrics.get("prediction_seconds") is None and metrics.get("estimated_time_minutes") is None:
        return False, "Verified slice is missing print time."
    if metrics.get("filament_grams") is None and metrics.get("estimated_filament_grams") is None:
        return False, "Verified slice is missing filament consumption."
    minutes = metrics.get("estimated_time_minutes")
    if minutes is None and metrics.get("prediction_seconds") is not None:
        minutes = float(metrics["prediction_seconds"]) / 60.0
    grams = metrics.get("estimated_filament_grams")
    if grams is None and metrics.get("filament_grams") is not None:
        grams = metrics.get("filament_grams")
    if brief.time_constraint_hours is not None and minutes is not None:
        if float(minutes) > float(brief.time_constraint_hours) * 60.0:
            return False, "Print time exceeds the requested limit."
    if brief.material_limit_grams is not None and grams is not None:
        if float(grams) > float(brief.material_limit_grams):
            return False, "Filament consumption exceeds the requested budget."
    return True, "Within the requested limits."


def plan_purpose_driven_manufacturing(
    brief: DesignBrief,
    printer_config: dict[str, Any] | None = None,
    *,
    parts: list[dict[str, Any]] | None = None,
    use_loaded_only: bool | None = None,
    objective: str | None = None,
    simulation_hook: SimulationHook | None = None,
    printability: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Plan geometry intent and one validated manufacturing configuration."""
    cfg = printer_config or default_printer_config()
    purpose = infer_purpose_kind(brief)
    resolved = resolve_manufacturing_objective(brief, objective)
    questions = assess_brief_questions(brief)
    loaded_only = brief.use_loaded_only if use_loaded_only is None else bool(use_loaded_only)
    material_rec = recommend_loaded_material(
        brief,
        cfg,
        use_loaded_only=loaded_only,
        estimated_grams=brief.estimated_filament_grams,
    )
    chosen = material_rec["recommended_material"]
    cal_profiles = cfg.get("calibration_profiles") or {}
    preserved = cal_profiles.get(chosen) or cal_profiles.get(str(chosen).upper())
    configuration = build_manufacturing_configuration(
        brief,
        cfg,
        objective=resolved,
        material_rec=material_rec,
        preserved_calibration=preserved,
        printability=printability,
    )
    features = _feature_requests(resolved, purpose)
    improvements = list(configuration["reasons"])
    if features:
        improvements.append("Use the feature library functions: " + ", ".join(features) + ".")
    if questions:
        improvements.append("Missing fit or environment information is listed in clarifying_questions.")
    plan = {
        "purpose_kind": purpose,
        "requested_objective": normalize_manufacturing_objective(objective if objective is not None else brief.manufacturing_objective),
        "resolved_objective": resolved,
        "support_policy": configuration["support_policy"],
        "support_material_recommendation": configuration.get("support_material_recommendation"),
        "clarifying_questions": questions,
        "blocking_questions": bool(questions) and resolved in {"strength", "precision"} and not brief.fit_critical_measurements and not brief.known_dimensions_mm,
        "material_recommendation": material_rec,
        "preserved_calibration_profile": preserved,
        "nozzle_plan": plan_dual_nozzle_assignment(parts, cfg) if parts else None,
        "print_settings": {
            "material": configuration["material"],
            "layer_height_mm": configuration["layer_height_mm"],
            "variable_layer_height": False,
            "variable_layer_height_proposed": configuration["variable_layer_height_proposed"],
            "wall_loops": configuration["wall_loops"],
            "infill_density_pct": configuration["infill_density_pct"],
            "infill_pattern": configuration["infill_pattern"],
            "seam_position": configuration["seam_position"],
            "support_strategy": configuration["support_strategy"],
            "mating_clearance_mm": configuration["mating_clearance_mm"],
            "gusset_thickness_mm": 3.2 if resolved == "strength" else None,
        },
        "advanced_settings": configuration["advanced_settings"],
        "manufacturing_configuration": configuration,
        "required_feature_functions": features,
        "evidence": {
            "geometric_improvements": improvements,
            "engineering_estimates": {
                "load_rating": "unverified",
                "note": "Wall count and infill are manufacturing choices. They are not an FEA result or a physical load rating.",
            },
            "slicer_verified_settings": None,
            "physical_test_evidence": {
                "status": "none_performed",
                "required_checks": ["Fit check", "Load test"] if resolved in {"strength", "precision"} else ["Visual inspection"],
            },
        },
    }
    if simulation_hook is not None:
        plan["structural_simulation"] = simulation_hook(brief, plan)
    else:
        plan["structural_simulation"] = {
            "status": "not_configured",
            "note": "Extension hook available for a future structural solver.",
        }
    return plan


def optimize_slicing_configurations(
    project: Path,
    brief: DesignBrief,
    printer_config: dict[str, Any] | None = None,
    *,
    slice_runner: SliceRunner | None = None,
    plan: dict[str, Any] | None = None,
    objective: str | None = None,
) -> dict[str, Any]:
    """Score a bounded, objective-specific set. Infeasible rows are not promoted."""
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
    preferred = next((row for row in feasible if row["config"]["name"].startswith(base["resolved_objective"]) or row["config"]["name"].startswith("balanced") or row["config"]["name"].startswith("visual") or row["config"]["name"].startswith("precision") or row["config"]["name"].startswith("fastest") or row["config"]["name"].startswith("minimum") or row["config"]["name"].startswith("strength")), feasible[0])
    # Prefer the candidate whose name matches the objective family and keeps structural locks.
    family = [row for row in feasible if row["config"]["name"].split("_")[0] == base["resolved_objective"] or row["config"]["name"].startswith(base["resolved_objective"])]
    if not family and base["resolved_objective"] == "visual_quality":
        family = [row for row in feasible if row["config"]["name"].startswith("visual")]
    if not family and base["resolved_objective"] == "minimum_material":
        family = [row for row in feasible if row["config"]["name"].startswith("minimum")]
    selected = (family or feasible)[0]
    return {
        "status": "selected",
        "resolved_objective": base["resolved_objective"],
        "selected": selected,
        "alternatives": evaluated,
        "preserved_calibration_profile": base["preserved_calibration_profile"],
        "reason": "Selected from verified candidates that satisfy the hard constraints.",
    }


def write_plan(project: Path, plan: dict[str, Any]) -> None:
    reports = project / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "manufacturing_plan.json").write_text(json.dumps(plan, indent=2), encoding="utf-8")
    config = plan.get("manufacturing_configuration")
    if isinstance(config, dict):
        (reports / "manufacturing_config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
