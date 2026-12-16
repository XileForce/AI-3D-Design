"""Geometry-conditioned manufacturing parameter spaces.

Every excluded parameter carries a reason. The search does not build a
universal grid.
"""

from __future__ import annotations

from typing import Any

from studio.optimizer.compiler import compile_configuration
from studio.slicer import NOZZLE_PROCESS_MAP

INFILL_PATTERNS = ("gyroid", "cubic", "grid")


def _layer_choices(nozzle_mm: float) -> list[float]:
    table = NOZZLE_PROCESS_MAP.get(round(float(nozzle_mm), 1), {})
    return sorted(float(value) for value in table)


def _exclude(rows: list[dict[str, str]], parameter: str, reason: str) -> None:
    rows.append({"parameter": parameter, "reason": reason})


def build_parameter_space(config: dict[str, Any], brief: Any, features: dict[str, Any] | None = None) -> dict[str, Any]:
    features = features or {}
    inferred = features.get("inferred") or {}
    semantic = features.get("semantic") or {}
    exclusions: list[dict[str, str]] = []
    variables: list[dict[str, Any]] = []
    objective = str(config.get("objective") or "balanced")
    policy = str(config.get("support_policy") or getattr(brief, "support_policy", "automatic"))
    lock = dict(config.get("locked_structural") or {})
    text = f"{getattr(brief, 'description', '')} {getattr(brief, 'intended_use', '')} {getattr(brief, 'revision_instructions', '')}".lower()
    durability = bool(lock) or objective == "strength" or bool(getattr(brief, "expected_loads", "")) or any(
        token in text for token in ("durability", "durable", "strength")
    )

    layers = _layer_choices(float(config.get("nozzle_mm") or 0.4))
    current_layer = float(config["layer_height_mm"])
    if len(layers) <= 1:
        _exclude(exclusions, "layer_height_mm", "Only one layer height is compatible with the selected nozzle.")
    else:
        variables.append({"name": "layer_height_mm", "kind": "categorical", "domain": layers, "reason": "Compatible nozzle layer heights."})

    if durability:
        _exclude(exclusions, "wall_loops", "Structural protections are not reduced to save time or material. Wall count stays at the baseline floor.")
    else:
        floor = 2
        ceiling = max(int(config["wall_loops"]), floor)
        domain = sorted(set(range(floor, ceiling + 1)))
        if len(domain) <= 1:
            _exclude(exclusions, "wall_loops", "The baseline already uses the minimum wall count that this objective allows.")
        else:
            variables.append({"name": "wall_loops", "kind": "integer", "domain": domain, "reason": "Wall count can move within the non-structural floor."})

    thickness = float((inferred.get("extents_mm") or [0, 0, 99])[2] or 99)
    shells = (int(config["top_shell_layers"]) + int(config["bottom_shell_layers"])) * current_layer
    if inferred.get("thin_in_z") or thickness <= shells + current_layer:
        _exclude(exclusions, "infill_density_pct", "The part is thin relative to the shell stack, so infill density does not create a separate interior.")
        _exclude(exclusions, "infill_pattern", "Infill pattern is inactive when the geometry is effectively solid at the shell thickness.")
    elif durability and lock.get("infill_pattern"):
        _exclude(exclusions, "infill_pattern", f"The strength lock keeps the infill pattern at {lock['infill_pattern']}.")
        floor_infill = int(lock.get("min_infill_density_pct") or config["infill_density_pct"])
        domain = sorted({int(config["infill_density_pct"]), floor_infill})
        if len(domain) <= 1:
            _exclude(exclusions, "infill_density_pct", "Infill already sits on the structural floor.")
        else:
            variables.append({"name": "infill_density_pct", "kind": "integer", "domain": domain, "reason": "Infill may rise to the baseline but not fall through the structural floor."})
    else:
        current = int(config["infill_density_pct"])
        domain = sorted({max(5, current - 5), current, min(40, current + 5)})
        variables.append({"name": "infill_density_pct", "kind": "integer", "domain": domain, "reason": "A small infill neighborhood around the baseline."})
        if objective == "strength":
            _exclude(exclusions, "infill_pattern", "Strength keeps the baseline pattern. A different pattern is not assumed to be stronger.")
        else:
            variables.append({"name": "infill_pattern", "kind": "categorical", "domain": list(INFILL_PATTERNS), "reason": "Patterns already used by the studio presets."})

    _exclude(exclusions, "top_shell_layers", "Top and bottom shell thickness is recomputed from layer height so the physical shell does not shrink.")
    _exclude(exclusions, "bottom_shell_layers", "Bottom shell thickness is tied to the layer height change.")

    if policy == "strict_support_free" or semantic.get("assembly_orientation_locked"):
        _exclude(exclusions, "orientation", "Strict support-free uses the requested pose, or the assembly already declares orientations.")
    elif not features.get("orientation_alternatives"):
        _exclude(exclusions, "orientation", "No measured alternative orientation is available.")
    else:
        variables.append({"name": "orientation", "kind": "categorical", "domain": ["as_modeled", "alternative"], "reason": "One measured alternative pose can be compared."})

    if not semantic.get("visible_front"):
        _exclude(exclusions, "seam_position", "No visible front was declared, so seam position is not searched.")
    else:
        variables.append({"name": "seam_position", "kind": "categorical", "domain": ["back", "aligned"], "reason": "A declared visible front makes a seam preference meaningful."})

    ironing = str(((config.get("advanced_settings") or {}).get("overrides") or {}).get("ironing_type") or "no ironing")
    top_area = float(inferred.get("top_horizontal_area_mm2") or 0.0)
    material = str(config.get("material") or "").lower()
    if "tpu" in material or getattr(brief, "fit_critical_measurements", None) or "no ironing" in text:
        _exclude(exclusions, "ironing_type", "Ironing is inactive for flexible filament, a fit-critical measurement, or an explicit opt-out.")
    elif ironing == "no ironing" and top_area < 80.0:
        _exclude(exclusions, "ironing_type", "No meaningful horizontal top area was measured, so ironing is not searched.")
    else:
        variables.append({"name": "ironing_type", "kind": "categorical", "domain": ["no ironing", ironing if ironing != "no ironing" else "topmost"], "reason": "Ironing is compared only because a compatible top surface exists."})

    has_thin = bool(features.get("thin_features"))
    if not has_thin and objective != "visual_quality":
        _exclude(exclusions, "wall_generator", "No thin-feature evidence justified a wall-generator change.")
    else:
        variables.append({"name": "wall_generator", "kind": "categorical", "domain": ["classic", "arachne"], "reason": "Classic and Arachne are both verified process values."})

    contact_ratio = inferred.get("contact_ratio")
    if contact_ratio is None:
        _exclude(exclusions, "brim_type", "Bed contact was not measured, so brim strategy is left on the baseline.")
    elif float(contact_ratio) >= 0.25:
        _exclude(exclusions, "brim_type", "Bed contact is already a large share of the footprint, so a brim change is not useful.")
    else:
        variables.append({"name": "brim_type", "kind": "categorical", "domain": ["auto_brim", "brim"], "reason": "Contact is small enough that a brim is a stability candidate."})

    if policy == "strict_support_free":
        _exclude(exclusions, "support_strategy", "Strict support-free does not search support parameters.")
    elif policy == "dedicated_support_material":
        _exclude(exclusions, "support_strategy", "Dedicated support assignment is unverified, so support parameters are not searched.")
    else:
        _exclude(exclusions, "support_strategy", "Support type stays on the baseline. Removal access was not measured, so new support structures are not introduced.")

    if not features.get("layout_alternatives"):
        _exclude(exclusions, "layout", "Fewer than two printable components, so plate layout is not an alternative.")
    else:
        variables.append({"name": "layout", "kind": "categorical", "domain": ["native", "shelf", "quarter_turn"], "reason": "Verified single-plate layout alternatives."})

    if not getattr(brief, "hardware_changes_acceptable", False):
        _exclude(exclusions, "nozzle_mm", "Hardware changes are not accepted, so other nozzles are not searched.")
    else:
        _exclude(exclusions, "nozzle_mm", "Only the nozzle already selected for this configuration is treated as installed and compatible.")

    for name, reason in (
        ("nozzle_temperature", "Temperature stays on the profile or an explicit calibration."),
        ("filament_flow_ratio", "Flow ratio stays on the applicable calibration."),
        ("pressure_advance", "Pressure advance is not an ordinary search variable."),
        ("shrinkage_compensation", "Shrinkage compensation stays on the calibration profile."),
        ("max_volumetric_speed", "Volumetric flow limits stay on the filament profile."),
        ("ironing_flow", "Ironing flow, speed and spacing stay on the calibrated preset."),
        ("process_speeds", "Speeds are not searched. A speed change needs a separate approved experiment."),
        ("variable_layer_height", "Variable layer height is unsupported until the installed Bambu version can preserve and verify it."),
        ("filament_map_mode", "Filament assignment mode is not overridden."),
    ):
        _exclude(exclusions, name, reason)

    advanced = (config.get("advanced_settings") or {}).get("overrides") or {}
    if str(advanced.get("interlocking_beam") or "0") == "0":
        _exclude(exclusions, "interlocking_beam", "Beam interlocking stays off unless a permanent multi-material interface was declared.")
    if str(advanced.get("enable_wrapping_detection") or "1") == "1":
        _exclude(exclusions, "enable_wrapping_detection", "Clumping detection stays enabled for by-layer printing.")

    return {"variables": variables, "exclusions": exclusions, "objective": objective, "support_policy": policy}


def _alternative_layer(config: dict[str, Any], layers: list[float], objective: str) -> float | None:
    current = float(config["layer_height_mm"])
    others = [value for value in layers if abs(value - current) > 1e-6]
    if not others:
        return None
    if objective in {"visual_quality", "precision"}:
        finer = [value for value in others if value < current]
        return max(finer) if finer else None
    if objective in {"fastest", "minimum_material"}:
        thicker = [value for value in others if value > current]
        return min(thicker) if thicker else None
    # Balanced and strength: one neighboring compatible height, finer when it exists.
    finer = [value for value in others if value < current]
    return max(finer) if finer else min(others)


def propose_candidates(config: dict[str, Any], brief: Any, features: dict[str, Any] | None = None) -> dict[str, Any]:
    """A short, deterministic list. Not a Cartesian product."""
    features = features or {}
    space = build_parameter_space(config, brief, features)
    names = {row["name"] for row in space["variables"]}
    baseline = compile_configuration(config, {"name": "baseline", "family": "baseline"})
    baseline["baseline_shell_thickness_mm"] = dict(baseline["shell_thickness_mm"])
    proposals = [baseline]
    objective = str(config.get("objective") or "balanced")

    def add(assignment: dict[str, Any]) -> None:
        compiled = compile_configuration(config, assignment)
        compiled["baseline_shell_thickness_mm"] = dict(baseline["shell_thickness_mm"])
        if compiled["configuration_fingerprint"] == baseline["configuration_fingerprint"]:
            return
        if any(row["configuration_fingerprint"] == compiled["configuration_fingerprint"] for row in proposals):
            return
        proposals.append(compiled)

    if "layer_height_mm" in names:
        layer = _alternative_layer(config, _layer_choices(float(config["nozzle_mm"])), objective)
        if layer is not None:
            add({"name": "layer_alternative", "family": "layer", "layer_height_mm": layer})
    if "infill_density_pct" in names:
        current = int(config["infill_density_pct"])
        domain = next(row["domain"] for row in space["variables"] if row["name"] == "infill_density_pct")
        target = min(domain) if objective in {"minimum_material", "fastest"} else max(domain)
        if target != current:
            add({"name": "infill_alternative", "family": "infill", "infill_density_pct": target})
    if "infill_pattern" in names and str(config.get("infill_pattern")) != "cubic":
        add({"name": "pattern_alternative", "family": "pattern", "infill_pattern": "cubic"})
    if "orientation" in names:
        alternative = (features.get("orientation_alternatives") or [{}])[0]
        pose = (alternative.get("pose") or {}).get("rotation_deg")
        if pose is not None and not (alternative.get("blockers") or []):
            add({"name": "orientation_alternative", "family": "orientation", "rotation_deg": pose})
    if "ironing_type" in names:
        current = str(((config.get("advanced_settings") or {}).get("overrides") or {}).get("ironing_type") or "no ironing")
        other = "no ironing" if current != "no ironing" else "topmost"
        add({"name": "surface_alternative", "family": "surface", "ironing_type": other})
    if "wall_generator" in names:
        current = str(((config.get("advanced_settings") or {}).get("overrides") or {}).get("wall_generator") or "classic")
        add({"name": "wall_generator_alternative", "family": "wall_generator", "wall_generator": "arachne" if current != "arachne" else "classic"})
    if "brim_type" in names and str(config.get("brim_type")) != "brim":
        add({"name": "brim_alternative", "family": "brim", "brim_type": "brim"})
    layouts = features.get("layout_alternatives") or []
    if "layout" in names:
        for index, layout in enumerate(layouts[:2]):
            add({
                "name": "layout_alternative",
                "family": "layout",
                "layout_mode": "quarter_turn" if index else "shelf",
                "fixed_layout": layout,
                "quarter_turn": bool(index),
            })
    # One interaction: the layer alternative combined with the infill alternative, when both exist.
    layer_row = next((row for row in proposals if row.get("family") == "layer"), None)
    infill_row = next((row for row in proposals if row.get("family") == "infill"), None)
    if layer_row and infill_row:
        add({
            "name": "layer_infill_pair",
            "family": "interaction",
            "layer_height_mm": layer_row["layer_height_mm"],
            "infill_density_pct": infill_row["infill_density_pct"],
        })
    return {"baseline": baseline, "proposals": proposals, "space": space}
