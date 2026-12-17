"""Manufacturing Quality Contract and quality-preserving candidate evaluation (Track 7D.2).

Defines the immutable properties that optimization must preserve for a request,
separates requirement origins and severities, classifies ironing intent, and
evaluates candidate quality trade-offs without collapsing quality into an
arbitrary scalar score.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import Any

from studio.optimizer.capabilities import should_search_ironing
from studio.optimizer.geometry import classify_manufacturing_behavior

CONTRACT_VERSION = "7d2.mqc.1"

REQUIREMENT_ORIGINS = frozenset({
    "EXPLICIT_USER",
    "DESIGN_SPECIFICATION",
    "ASSEMBLY_INTERFACE",
    "MATERIAL_PROFILE",
    "PRINTER_CAPABILITY",
    "GEOMETRY_DERIVED",
    "PURPOSE_DERIVED",
    "SYSTEM_DEFAULT",
    "HISTORICAL_RECOMMENDATION",
})

REQUIREMENT_SEVERITIES = frozenset({
    "HARD_REQUIREMENT",
    "QUALITY_FLOOR",
    "PREFERRED_PROPERTY",
    "OPTIONAL_ENHANCEMENT",
    "UNKNOWN",
})

IRONING_STATES = frozenset({
    "REQUIRED",
    "PREFERRED",
    "AUTOMATIC",
    "DISABLED",
    "INAPPLICABLE",
})

QUALITY_EVIDENCE_CLASSES = frozenset({
    "PHYSICALLY_MEASURED",
    "SLICER_DERIVED",
    "GEOMETRY_DERIVED",
    "RESEARCH_INFORMED",
    "HEURISTIC",
    "UNKNOWN",
})

QUALITY_REQUIREMENTS_PRESERVED = "QUALITY_REQUIREMENTS_PRESERVED"
QUALITY_PROXY_IMPROVED = "QUALITY_PROXY_IMPROVED"
QUALITY_TRADEOFF = "QUALITY_TRADEOFF"
QUALITY_UNCERTAIN = "QUALITY_UNCERTAIN"
QUALITY_REQUIREMENT_VIOLATION = "QUALITY_REQUIREMENT_VIOLATION"

COMPARISON_OUTCOMES = frozenset({
    QUALITY_REQUIREMENTS_PRESERVED,
    QUALITY_PROXY_IMPROVED,
    QUALITY_TRADEOFF,
    QUALITY_UNCERTAIN,
    QUALITY_REQUIREMENT_VIOLATION,
})

SAVINGS_CATEGORIES = frozenset({
    "REQUIREMENTS_PRESERVED_SAVINGS",
    "QUALITY_PROXY_PRESERVED_SAVINGS",
    "PHYSICALLY_VALIDATED_SAVINGS",
    "OPTIONAL_QUALITY_TRADEOFF_SAVINGS",
    "UNVERIFIED_QUALITY_SAVINGS",
    "DISALLOWED_SAVINGS",
})


def _req(
    name: str,
    value: Any,
    *,
    origin: str,
    severity: str,
    reason: str,
) -> dict[str, Any]:
    if origin not in REQUIREMENT_ORIGINS:
        raise ValueError(f"Invalid requirement origin: {origin}")
    if severity not in REQUIREMENT_SEVERITIES:
        raise ValueError(f"Invalid requirement severity: {severity}")
    return {
        "name": name,
        "value": value,
        "origin": origin,
        "severity": severity,
        "reason": reason,
    }


def _contract_fingerprint(payload: dict[str, Any]) -> str:
    clean = {k: v for k, v in payload.items() if k != "contract_fingerprint"}
    raw = json.dumps(clean, sort_keys=True, default=str, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def resolve_ironing_intent(
    brief: Any,
    config: dict[str, Any],
    features: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve explicit ironing intent state: REQUIRED, PREFERRED, AUTOMATIC, DISABLED, INAPPLICABLE."""
    feats = features or {}
    inferred = feats.get("inferred") or {}
    text = " ".join(
        str(getattr(brief, k, "") or "")
        for k in ("description", "intended_use", "revision_instructions")
    ).lower()
    material = str(config.get("material") or getattr(brief, "material", "pla") or "pla").lower()
    objective = str(config.get("objective") or getattr(brief, "manufacturing_objective", "balanced") or "balanced").lower()
    surface_pref = str(getattr(brief, "surface_appearance", "") or "").lower()
    baseline_ironing = str(((config.get("advanced_settings") or {}).get("overrides") or {}).get("ironing_type") or "no ironing")

    contiguous = float(inferred.get("largest_contiguous_top_area_mm2") or inferred.get("top_horizontal_area_mm2") or 0.0)
    exposed = float(inferred.get("exposed_top_area_mm2") or inferred.get("top_horizontal_area_mm2") or contiguous)
    top_islands = int(inferred.get("top_horizontal_island_count") or (1 if contiguous > 0 else 0))

    if "no ironing" in text or "without ironing" in text or "disable ironing" in text:
        return {
            "state": "DISABLED",
            "origin": "EXPLICIT_USER",
            "severity": "HARD_REQUIREMENT",
            "baseline_ironing_type": baseline_ironing,
            "contiguous_top_area_mm2": round(contiguous, 2),
            "exposed_top_area_mm2": round(exposed, 2),
            "top_island_count": top_islands,
            "reason": "User explicitly disabled ironing.",
        }

    if "ironing" in text:
        return {
            "state": "REQUIRED",
            "origin": "EXPLICIT_USER",
            "severity": "HARD_REQUIREMENT",
            "baseline_ironing_type": baseline_ironing,
            "contiguous_top_area_mm2": round(contiguous, 2),
            "exposed_top_area_mm2": round(exposed, 2),
            "top_island_count": top_islands,
            "reason": "User explicitly requested ironing.",
        }

    if "tpu" in material or material == "pla_aero":
        return {
            "state": "DISABLED",
            "origin": "MATERIAL_PROFILE",
            "severity": "HARD_REQUIREMENT",
            "baseline_ironing_type": "no ironing",
            "contiguous_top_area_mm2": round(contiguous, 2),
            "exposed_top_area_mm2": round(exposed, 2),
            "top_island_count": top_islands,
            "reason": f"Ironing is disabled for material '{material}' to avoid foaming/drag artifacts.",
        }

    if getattr(brief, "fit_critical_measurements", None):
        return {
            "state": "DISABLED",
            "origin": "DESIGN_SPECIFICATION",
            "severity": "QUALITY_FLOOR",
            "baseline_ironing_type": baseline_ironing,
            "contiguous_top_area_mm2": round(contiguous, 2),
            "exposed_top_area_mm2": round(exposed, 2),
            "top_island_count": top_islands,
            "reason": "Ironing is disabled on fit-critical mating geometry.",
        }

    if contiguous < 120.0 and exposed < 160.0 and baseline_ironing == "no ironing":
        return {
            "state": "INAPPLICABLE",
            "origin": "GEOMETRY_DERIVED",
            "severity": "OPTIONAL_ENHANCEMENT",
            "baseline_ironing_type": baseline_ironing,
            "contiguous_top_area_mm2": round(contiguous, 2),
            "exposed_top_area_mm2": round(exposed, 2),
            "top_island_count": top_islands,
            "reason": f"Exposed horizontal top area ({exposed:.1f} mm^2) is too small/fragmented for ironing.",
        }

    decorative_cue = any(
        tok in text for tok in ("relief", "decorative", "display", "cosmetic", "trophy", "nameplate", "sign", "plaque")
    ) or str(getattr(brief, "purpose_kind", "") or "").lower() in {"decorative", "visual", "display"}

    if surface_pref == "high_detail" or objective == "visual_quality":
        return {
            "state": "REQUIRED" if baseline_ironing != "no ironing" else "PREFERRED",
            "origin": "EXPLICIT_USER" if surface_pref == "high_detail" else "PURPOSE_DERIVED",
            "severity": "HARD_REQUIREMENT" if baseline_ironing != "no ironing" else "PREFERRED_PROPERTY",
            "baseline_ironing_type": baseline_ironing,
            "contiguous_top_area_mm2": round(contiguous, 2),
            "exposed_top_area_mm2": round(exposed, 2),
            "top_island_count": top_islands,
            "reason": "High-detail/visual finish priority preserves top-surface ironing.",
        }

    if baseline_ironing != "no ironing" and (decorative_cue or (exposed >= 400.0 and contiguous >= 250.0)) and objective not in {"fastest", "minimum_material"}:
        return {
            "state": "PREFERRED",
            "origin": "PURPOSE_DERIVED" if decorative_cue else "GEOMETRY_DERIVED",
            "severity": "PREFERRED_PROPERTY",
            "baseline_ironing_type": baseline_ironing,
            "contiguous_top_area_mm2": round(contiguous, 2),
            "exposed_top_area_mm2": round(exposed, 2),
            "top_island_count": top_islands,
            "reason": (
                f"Baseline selected ironing ('{baseline_ironing}') on exposed horizontal surface ({exposed:.1f} mm^2); "
                "removing it is a visible finish trade-off rather than an equivalent-quality speedup."
            ),
        }

    ok, why = should_search_ironing(feats, brief, config)
    return {
        "state": "AUTOMATIC" if (ok or baseline_ironing != "no ironing") else "INAPPLICABLE",
        "origin": "GEOMETRY_DERIVED",
        "severity": "OPTIONAL_ENHANCEMENT",
        "baseline_ironing_type": baseline_ironing,
        "contiguous_top_area_mm2": round(contiguous, 2),
        "exposed_top_area_mm2": round(exposed, 2),
        "top_island_count": top_islands,
        "reason": why,
    }


def derive_quality_contract(
    brief: Any,
    config: dict[str, Any],
    features: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Derive an immutable Manufacturing Quality Contract before candidate exploration."""
    feats = features or {}
    inferred = feats.get("inferred") or {}
    behaviors = classify_manufacturing_behavior(feats, brief)["classifications"]
    text = " ".join(
        str(getattr(brief, k, "") or "")
        for k in ("description", "intended_use", "expected_loads", "revision_instructions")
    ).lower()

    material = str(config.get("material") or getattr(brief, "material", "pla") or "pla").lower()
    variant = str(config.get("filament_variant") or "")
    nozzle_mm = float(config.get("nozzle_mm") or getattr(brief, "nozzle_mm", 0.4) or 0.4)
    objective = str(config.get("objective") or getattr(brief, "manufacturing_objective", "balanced") or "balanced").lower()
    support_policy = str(config.get("support_policy") or getattr(brief, "support_policy", "automatic") or "automatic")
    purpose = str(getattr(brief, "purpose_kind", "auto") or "auto").lower()

    ironing_intent = resolve_ironing_intent(brief, config, feats)
    lock = dict(config.get("locked_structural") or {})
    structural_active = bool(lock) or objective == "strength" or bool(getattr(brief, "expected_loads", "")) or any(
        tok in text for tok in ("durability", "durable", "load", "strength", "bracket", "structural", "mount")
    )
    thin_risk = bool(inferred.get("thin_wall_risk") or feats.get("thin_features") or "thin_wall_enclosure" in behaviors)
    fine_detail = (
        objective in {"visual_quality", "precision"}
        or getattr(brief, "surface_appearance", "") == "high_detail"
        or any(tok in text for tok in ("miniature", "fine", "relief", "sculpture", "decorative", "bezel", "facade"))
    )
    lightweight_aero = material == "pla_aero" or any(tok in text for tok in ("aero", "aircraft", "wing", "fairing", "lightweight"))

    base_lh = float(config.get("layer_height_mm") or 0.20)
    explicit_speed = objective == "fastest" and getattr(brief, "surface_appearance", "") != "high_detail"
    max_lh = base_lh if ((fine_detail and not explicit_speed) or objective in {"visual_quality", "precision"}) else min(0.28, round(nozzle_mm * 0.7, 2))
    min_walls = int(lock.get("min_wall_loops") or config.get("wall_loops") or 2) if structural_active else 2
    min_infill = int(lock.get("min_infill_density_pct") or (config.get("infill_density_pct") if structural_active else 10) or 10)
    shell_mm = dict(config.get("baseline_shell_thickness_mm") or config.get("shell_thickness_mm") or {})

    user_priorities = [objective]
    if getattr(brief, "surface_appearance", ""):
        user_priorities.append(f"surface:{getattr(brief, 'surface_appearance')}")
    if structural_active:
        user_priorities.append("structural_integrity")
    if lightweight_aero:
        user_priorities.append("lightweight_mass")

    dimensional_reqs = [
        _req(
            "fit_critical_measurements",
            dict(getattr(brief, "fit_critical_measurements", None) or {}),
            origin="EXPLICIT_USER" if getattr(brief, "fit_critical_measurements", None) else "SYSTEM_DEFAULT",
            severity="HARD_REQUIREMENT" if getattr(brief, "fit_critical_measurements", None) else "OPTIONAL_ENHANCEMENT",
            reason="Explicit mating dimensions must not be altered by slicing overrides.",
        ),
        _req(
            "required_dimensions_mm",
            dict(getattr(brief, "required_dimensions_mm", None) or {}),
            origin="DESIGN_SPECIFICATION" if getattr(brief, "required_dimensions_mm", None) else "SYSTEM_DEFAULT",
            severity="HARD_REQUIREMENT" if getattr(brief, "required_dimensions_mm", None) else "OPTIONAL_ENHANCEMENT",
            reason="Declared part dimensions remain fixed during manufacturing optimization.",
        ),
    ]

    structural_reqs = [
        _req(
            "min_wall_loops",
            min_walls,
            origin="EXPLICIT_USER" if (objective == "strength" or getattr(brief, "expected_loads", "")) else ("PURPOSE_DERIVED" if structural_active else "SYSTEM_DEFAULT"),
            severity="HARD_REQUIREMENT" if structural_active else "QUALITY_FLOOR",
            reason="Outer wall loops govern bending and perimeter integrity.",
        ),
        _req(
            "min_infill_density_pct",
            min_infill,
            origin="PURPOSE_DERIVED" if structural_active else "SYSTEM_DEFAULT",
            severity="HARD_REQUIREMENT" if bool(lock.get("min_infill_density_pct")) else "QUALITY_FLOOR",
            reason="Minimum internal support and compressive backing.",
        ),
        _req(
            "min_top_shell_mm",
            float(shell_mm.get("top") or 0.8),
            origin="GEOMETRY_DERIVED",
            severity="QUALITY_FLOOR",
            reason="Physical top shell thickness must be preserved across layer-height changes.",
        ),
    ]

    surface_reqs = [
        _req(
            "ironing_intent",
            ironing_intent["state"],
            origin=ironing_intent["origin"],
            severity=ironing_intent["severity"],
            reason=ironing_intent["reason"],
        ),
        _req(
            "max_layer_height_mm",
            max_lh,
            origin="EXPLICIT_USER" if objective in {"visual_quality", "precision"} else ("PURPOSE_DERIVED" if fine_detail else "PRINTER_CAPABILITY"),
            severity="QUALITY_FLOOR" if fine_detail else "OPTIONAL_ENHANCEMENT",
            reason="Bounds staircase cusp height on sloped and detailed surfaces.",
        ),
    ]

    visible_reqs = [
        _req(
            "visible_top_surface_protection",
            ironing_intent["state"] in {"REQUIRED", "PREFERRED"},
            origin=ironing_intent["origin"],
            severity="HARD_REQUIREMENT" if ironing_intent["state"] == "REQUIRED" else ("PREFERRED_PROPERTY" if ironing_intent["state"] == "PREFERRED" else "OPTIONAL_ENHANCEMENT"),
            reason="Visible top finish must not be silently downgraded for speed.",
        ),
        _req(
            "seam_visibility_control",
            str(config.get("seam_position") or "aligned"),
            origin="PURPOSE_DERIVED" if fine_detail else "SYSTEM_DEFAULT",
            severity="PREFERRED_PROPERTY" if fine_detail else "OPTIONAL_ENHANCEMENT",
            reason="Aligned/back seam reduces visible surface scars.",
        ),
    ]

    feature_reqs = [
        _req(
            "thin_feature_preservation",
            thin_risk,
            origin="GEOMETRY_DERIVED" if thin_risk else "SYSTEM_DEFAULT",
            severity="QUALITY_FLOOR" if thin_risk else "OPTIONAL_ENHANCEMENT",
            reason="Thin walls require Arachne or detect_thin_wall continuity.",
        ),
    ]

    support_reqs = [
        _req(
            "support_policy",
            support_policy,
            origin="EXPLICIT_USER" if support_policy != "automatic" else "SYSTEM_DEFAULT",
            severity="HARD_REQUIREMENT" if support_policy in {"strict_support_free", "dedicated_support_material"} else "PREFERRED_PROPERTY",
            reason="Strict support-free forbids support settings and any support extrusion segments.",
        ),
    ]

    orientation_reqs = [
        _req(
            "orientation_locked",
            bool(support_policy == "strict_support_free" or (feats.get("semantic") or {}).get("assembly_orientation_locked")),
            origin="ASSEMBLY_INTERFACE" if (feats.get("semantic") or {}).get("assembly_orientation_locked") else "SYSTEM_DEFAULT",
            severity="HARD_REQUIREMENT" if (feats.get("semantic") or {}).get("assembly_orientation_locked") else "OPTIONAL_ENHANCEMENT",
            reason="Assembly orientation locks prevent reorientation.",
        ),
    ]

    assembly_reqs = [
        _req(
            "multi_material_manual_gate",
            len(set(config.get("materials") or [material])) > 1,
            origin="PRINTER_CAPABILITY",
            severity="HARD_REQUIREMENT",
            reason="Unverified multi-material routing requires manual Bambu Studio preparation.",
        ),
    ]

    calibration_reqs = [
        _req(
            "calibration_locked",
            True,
            origin="MATERIAL_PROFILE",
            severity="HARD_REQUIREMENT",
            reason=(
                "PLA Aero foaming parameters (flow_ratio, temperature, volumetric cap) are strictly locked."
                if material == "pla_aero"
                else "Temperature, flow ratio, pressure advance, and shrinkage stay on the authorized profile."
            ),
        ),
        _req(
            "material_history_isolation",
            material == "pla_aero",
            origin="MATERIAL_PROFILE",
            severity="HARD_REQUIREMENT",
            reason="PLA Aero never inherits generic PLA historical recommendations or calibration.",
        ),
    ]

    allowed_tradeoffs = {
        "allow_disable_ironing_for_speed": ironing_intent["state"] in {"AUTOMATIC", "DISABLED", "INAPPLICABLE"} and objective in {"fastest", "minimum_material"},
        "allow_coarser_layer_for_speed": (not fine_detail) and objective in {"balanced", "fastest", "minimum_material"},
        "allow_lower_infill_for_speed": not structural_active,
        "allow_support_introduction": support_policy in {"automatic", "prefer_support_free"},
    }

    payload: dict[str, Any] = {
        "contract_version": CONTRACT_VERSION,
        "manufacturing_purpose": purpose if purpose != "auto" else (behaviors[0] if behaviors else "general_part"),
        "geometry_classifications": behaviors,
        "user_priorities": user_priorities,
        "material_identity": {
            "material": material,
            "filament_variant": variant,
            "foaming_material": material == "pla_aero",
        },
        "hardware_compatibility": {
            "printer_profile": str(config.get("printer_profile") or "Bambu Lab H2D"),
            "nozzle_mm": nozzle_mm,
        },
        "dimensional_requirements": dimensional_reqs,
        "structural_requirements": structural_reqs,
        "surface_finish_requirements": surface_reqs,
        "visible_surface_requirements": visible_reqs,
        "feature_preservation_requirements": feature_reqs,
        "support_requirements": support_reqs,
        "orientation_constraints": orientation_reqs,
        "assembly_constraints": assembly_reqs,
        "calibration_constraints": calibration_reqs,
        "quality_preferences": {
            "ironing_intent": ironing_intent,
            "fine_detail": fine_detail,
            "structural_active": structural_active,
            "thin_feature_risk": thin_risk,
            "lightweight_aero": lightweight_aero,
        },
        "optimization_permissions": {
            "historical_can_relax_contract": False,
            "can_modify_calibration": False,
            "can_regenerate_geometry": False,
        },
        "allowed_tradeoffs": allowed_tradeoffs,
        "evidence_requirements": [
            "applied_settings_verified",
            "toolpath_inspection_present",
            "checksum_matches_published_artifact",
        ],
    }
    payload["contract_fingerprint"] = _contract_fingerprint(payload)
    return payload


def evaluate_candidate_quality(
    baseline_row: dict[str, Any],
    candidate_row: dict[str, Any],
    contract: dict[str, Any],
) -> dict[str, Any]:
    """Multidimensional quality assessment comparing candidate against baseline under contract.

    Never collapses quality into a single arbitrary weighted score.
    """
    b_cfg = baseline_row.get("full_config") or baseline_row.get("config") or {}
    c_cfg = candidate_row.get("full_config") or candidate_row.get("config") or {}
    b_adv = ((b_cfg.get("advanced_settings") or {}).get("overrides") or {})
    c_adv = ((c_cfg.get("advanced_settings") or {}).get("overrides") or {})

    b_iron = str(b_adv.get("ironing_type") or "no ironing")
    c_iron = str(c_adv.get("ironing_type") or "no ironing")
    iron_intent = ((contract.get("quality_preferences") or {}).get("ironing_intent") or {})
    iron_state = str(iron_intent.get("state") or "AUTOMATIC")
    allowed = contract.get("allowed_tradeoffs") or {}

    b_lh = float(b_cfg.get("layer_height_mm") or 0.20)
    c_lh = float(c_cfg.get("layer_height_mm") or 0.20)
    b_walls = int(b_cfg.get("wall_loops") or 2)
    c_walls = int(c_cfg.get("wall_loops") or 2)
    b_infill = int(b_cfg.get("infill_density_pct") or 15)
    c_infill = int(c_cfg.get("infill_density_pct") or 15)

    b_stair = ((baseline_row.get("objectives") or {}).get("stair_proxy_mm") or {}).get("value")
    c_stair = ((candidate_row.get("objectives") or {}).get("stair_proxy_mm") or {}).get("value")
    b_sup = ((baseline_row.get("objectives") or {}).get("support_contact_segments") or {}).get("value")
    c_sup = ((candidate_row.get("objectives") or {}).get("support_contact_segments") or {}).get("value")

    b_tp = (baseline_row.get("report") or {}).get("toolpath_inspection") or {}
    c_tp = (candidate_row.get("report") or {}).get("toolpath_inspection") or {}
    b_iron_segs = b_tp.get("ironing_extrusion_segments")
    c_iron_segs = c_tp.get("ironing_extrusion_segments")

    violations: list[str] = []
    tradeoffs: list[str] = []
    improvements: list[str] = []
    uncertainties: list[str] = []

    # 1. Ironing / horizontal finish dimension
    ironing_removed = (b_iron != "no ironing" and c_iron == "no ironing") or (
        b_iron_segs is not None and c_iron_segs is not None and int(b_iron_segs) > 0 and int(c_iron_segs) == 0
    )
    ironing_added = (b_iron == "no ironing" and c_iron != "no ironing") or (
        b_iron_segs is not None and c_iron_segs is not None and int(b_iron_segs) == 0 and int(c_iron_segs) > 0
    )

    if iron_state == "REQUIRED" and c_iron == "no ironing":
        violations.append("Ironing is REQUIRED by the quality contract but candidate disabled it.")
    elif iron_state == "DISABLED" and c_iron != "no ironing":
        violations.append("Ironing is DISABLED by the quality contract but candidate enabled it.")
    elif ironing_removed:
        if iron_state == "PREFERRED" or not allowed.get("allow_disable_ironing_for_speed"):
            tradeoffs.append(
                f"Candidate disabled ironing ('{b_iron}' -> '{c_iron}', segments {b_iron_segs} -> {c_iron_segs}); "
                "equivalent visible surface finish is not established."
            )
    elif ironing_added and iron_state in {"REQUIRED", "PREFERRED"}:
        improvements.append(f"Candidate enabled ironing ('{c_iron}') matching finish preference.")

    # 2. Layer height & stair-step inclination dimension
    max_lh = next(
        (float(r["value"]) for r in (contract.get("surface_finish_requirements") or []) if r.get("name") == "max_layer_height_mm"),
        0.28,
    )
    if c_lh > max_lh + 1e-6:
        violations.append(f"Layer height {c_lh:.2f} mm exceeds contract quality floor {max_lh:.2f} mm.")
    elif b_stair is not None and c_stair is not None:
        if float(c_stair) > float(b_stair) + 1e-6:
            if not allowed.get("allow_coarser_layer_for_speed"):
                tradeoffs.append(f"Coarser layer height ({b_lh:.2f} -> {c_lh:.2f} mm) increases stair-step proxy.")
        elif float(c_stair) + 1e-6 < float(b_stair):
            improvements.append(f"Finer layer height ({b_lh:.2f} -> {c_lh:.2f} mm) reduces geometric stair-step proxy.")

    # 3. Structural & shell dimensions
    min_walls = next(
        (int(r["value"]) for r in (contract.get("structural_requirements") or []) if r.get("name") == "min_wall_loops"),
        2,
    )
    if c_walls < min_walls:
        violations.append(f"Wall loops ({c_walls}) below contract minimum ({min_walls}).")
    elif c_walls < b_walls and not allowed.get("allow_lower_infill_for_speed"):
        tradeoffs.append(f"Reduced wall loops ({b_walls} -> {c_walls}).")

    min_infill = next(
        (int(r["value"]) for r in (contract.get("structural_requirements") or []) if r.get("name") == "min_infill_density_pct"),
        10,
    )
    if c_infill < min_infill:
        violations.append(f"Infill density ({c_infill}%) below contract minimum ({min_infill}%).")

    b_shell = b_cfg.get("shell_thickness_mm") or {}
    c_shell = c_cfg.get("shell_thickness_mm") or {}
    if b_shell.get("top") and c_shell.get("top") and float(c_shell["top"]) + 1e-6 < float(b_shell["top"]):
        tradeoffs.append(f"Top physical shell thickness decreased ({b_shell['top']} -> {c_shell['top']} mm).")

    # 4. Support policy & support burden
    sup_policy = next(
        (str(r["value"]) for r in (contract.get("support_requirements") or []) if r.get("name") == "support_policy"),
        "automatic",
    )
    if sup_policy == "strict_support_free":
        if c_cfg.get("supports") or (c_sup is not None and float(c_sup) > 0):
            violations.append("Strict support-free contract violated by support settings or extrusion.")
    elif b_sup is not None and c_sup is not None:
        if float(c_sup) > float(b_sup) * 1.15 + 10:
            tradeoffs.append(f"Support contact segments increased ({int(b_sup)} -> {int(c_sup)}).")
        elif float(c_sup) + 10 < float(b_sup) * 0.9:
            improvements.append(f"Support contact segments decreased ({int(b_sup)} -> {int(c_sup)}).")

    # 5. Thin-feature preservation
    if (contract.get("quality_preferences") or {}).get("thin_feature_risk"):
        b_wg = str(b_adv.get("wall_generator") or "classic")
        c_wg = str(c_adv.get("wall_generator") or "classic")
        if b_wg == "arachne" and c_wg != "arachne":
            tradeoffs.append("Changed wall generator from Arachne to Classic on thin-feature geometry.")

    if not candidate_row.get("verified"):
        uncertainties.append("Candidate is not slicer-verified.")

    if violations:
        outcome = "QUALITY_REQUIREMENT_VIOLATION"
        savings_category = "DISALLOWED_SAVINGS"
    elif uncertainties:
        outcome = "QUALITY_UNCERTAIN"
        savings_category = "UNVERIFIED_QUALITY_SAVINGS"
    elif tradeoffs:
        outcome = "QUALITY_TRADEOFF"
        savings_category = "OPTIONAL_QUALITY_TRADEOFF_SAVINGS"
    elif improvements:
        outcome = "QUALITY_PROXY_IMPROVED"
        savings_category = "QUALITY_PROXY_PRESERVED_SAVINGS"
    else:
        outcome = "QUALITY_REQUIREMENTS_PRESERVED"
        savings_category = "REQUIREMENTS_PRESERVED_SAVINGS"

    dimensions = {
        "surface_inclination": {
            "baseline_layer_mm": b_lh,
            "candidate_layer_mm": c_lh,
            "baseline_stair_mm": b_stair,
            "candidate_stair_mm": c_stair,
            "evidence_class": "GEOMETRY_DERIVED" if c_stair is not None else "UNKNOWN",
        },
        "horizontal_finish": {
            "ironing_intent": iron_state,
            "baseline_ironing": b_iron,
            "candidate_ironing": c_iron,
            "baseline_ironing_segments": b_iron_segs,
            "candidate_ironing_segments": c_iron_segs,
            "evidence_class": "SLICER_DERIVED" if c_iron_segs is not None else "HEURISTIC",
        },
        "shell_and_structural": {
            "baseline_walls": b_walls,
            "candidate_walls": c_walls,
            "baseline_infill_pct": b_infill,
            "candidate_infill_pct": c_infill,
            "evidence_class": "SLICER_DERIVED",
        },
        "support_burden": {
            "support_policy": sup_policy,
            "baseline_support_segments": b_sup,
            "candidate_support_segments": c_sup,
            "evidence_class": "SLICER_DERIVED" if c_sup is not None else "UNKNOWN",
        },
        "physical_finish_and_strength": {
            "status": "not_measured",
            "evidence_class": "UNKNOWN",
        },
    }

    return {
        "outcome": outcome,
        "savings_category": savings_category,
        "contract_fingerprint": contract.get("contract_fingerprint"),
        "violations": violations,
        "tradeoffs": tradeoffs,
        "improvements": improvements,
        "uncertainties": uncertainties,
        "dimensions": dimensions,
    }
