"""Bambu Studio 02.09.02.65 process capability matrix and geometry-aware ironing policy."""

from __future__ import annotations

from typing import Any

SUPPORTED_AND_VERIFIED = "SUPPORTED_AND_VERIFIED"
PRODUCTION_VERIFIED = "PRODUCTION_VERIFIED"
REAL_SLICER_VERIFIED = "REAL_SLICER_VERIFIED"
SUPPORTED_EXPERIMENTAL = "SUPPORTED_EXPERIMENTAL"
EXPERIMENTAL = "EXPERIMENTAL"
RESEARCH_ONLY = "RESEARCH_ONLY"
UNSUPPORTED = "UNSUPPORTED"
CALIBRATION_REQUIRED = "CALIBRATION_REQUIRED"
MANUAL_PREPARATION_REQUIRED = "MANUAL_PREPARATION_REQUIRED"

CAPABILITY_MATRIX: dict[str, dict[str, str]] = {
    "layer_height": {"status": PRODUCTION_VERIFIED, "legacy_status": SUPPORTED_AND_VERIFIED, "ownership": "automatically_optimized", "note": "Compiled into process JSON and verified in 3MF + G-code."},
    "wall_loops": {"status": PRODUCTION_VERIFIED, "legacy_status": SUPPORTED_AND_VERIFIED, "ownership": "automatically_optimized", "note": "Verified in Metadata/project_settings.config."},
    "top_shell_layers": {"status": PRODUCTION_VERIFIED, "legacy_status": SUPPORTED_AND_VERIFIED, "ownership": "automatically_selected", "note": "Recomputed from physical shell thickness on layer-height changes."},
    "bottom_shell_layers": {"status": PRODUCTION_VERIFIED, "legacy_status": SUPPORTED_AND_VERIFIED, "ownership": "automatically_selected", "note": "Recomputed from physical shell thickness on layer-height changes."},
    "sparse_infill_density": {"status": PRODUCTION_VERIFIED, "legacy_status": SUPPORTED_AND_VERIFIED, "ownership": "automatically_optimized", "note": "Verified in Metadata/project_settings.config."},
    "sparse_infill_pattern": {"status": PRODUCTION_VERIFIED, "legacy_status": SUPPORTED_AND_VERIFIED, "ownership": "automatically_optimized", "note": "Verified (`gyroid`, `cubic`, `grid`)."},
    "ironing_type": {"status": REAL_SLICER_VERIFIED, "legacy_status": SUPPORTED_AND_VERIFIED, "ownership": "automatically_optimized", "note": "Verified (`no ironing`, `top`, `topmost`, `solid`) + `; FEATURE: Ironing`."},
    "enable_wrapping_detection": {"status": PRODUCTION_VERIFIED, "legacy_status": SUPPORTED_AND_VERIFIED, "ownership": "automatically_selected", "note": "Verified for H2D by-layer clumping probing."},
    "interlocking_beam": {"status": REAL_SLICER_VERIFIED, "legacy_status": SUPPORTED_AND_VERIFIED, "ownership": "automatically_selected", "note": "Selective for permanent multi-material interfaces only."},
    "wall_generator": {"status": PRODUCTION_VERIFIED, "legacy_status": SUPPORTED_AND_VERIFIED, "ownership": "automatically_optimized", "note": "Verified (`classic`, `arachne`)."},
    "top_surface_pattern": {"status": PRODUCTION_VERIFIED, "legacy_status": SUPPORTED_AND_VERIFIED, "ownership": "derived_from_profiles", "note": "Verified (`monotonicline`)."},
    "detect_thin_wall": {"status": PRODUCTION_VERIFIED, "legacy_status": SUPPORTED_AND_VERIFIED, "ownership": "automatically_selected", "note": "Verified boolean flag."},
    "elefant_foot_compensation": {"status": PRODUCTION_VERIFIED, "legacy_status": SUPPORTED_AND_VERIFIED, "ownership": "derived_from_profiles", "note": "Verified scalar compensation."},
    "seam_position": {"status": PRODUCTION_VERIFIED, "legacy_status": SUPPORTED_AND_VERIFIED, "ownership": "automatically_optimized", "note": "Verified (`back`, `aligned`)."},
    "brim_type": {"status": PRODUCTION_VERIFIED, "legacy_status": SUPPORTED_AND_VERIFIED, "ownership": "automatically_optimized", "note": "Verified (`auto_brim`, `no_brim`, `brim`)."},
    "enable_support": {"status": PRODUCTION_VERIFIED, "legacy_status": SUPPORTED_AND_VERIFIED, "ownership": "automatically_selected", "note": "Verified (`0`/`1`) + G-code support segment count."},
    "support_type": {"status": PRODUCTION_VERIFIED, "legacy_status": SUPPORTED_AND_VERIFIED, "ownership": "automatically_selected", "note": "Verified (`normal(auto)`, `tree(auto)`)."},
    "print_sequence": {"status": REAL_SLICER_VERIFIED, "legacy_status": SUPPORTED_AND_VERIFIED, "ownership": "automatically_selected", "note": "Verified (`by layer`, `by object` with 96mm/47.4mm clearance)."},
    "filament_map_mode": {"status": PRODUCTION_VERIFIED, "legacy_status": SUPPORTED_AND_VERIFIED, "ownership": "derived_from_profiles", "note": "Verified (`Auto For Flush`)."},
    "dedicated_support_assignment": {"status": MANUAL_PREPARATION_REQUIRED, "legacy_status": UNSUPPORTED, "ownership": "explicitly_configured_by_user", "note": "Multi-material support filament routing remains manual in Bambu Studio."},
    # Experimental speed/brim overrides (supported in JSON, pending physical surface/strength correlation)
    "outer_wall_speed": {"status": EXPERIMENTAL, "legacy_status": SUPPORTED_EXPERIMENTAL, "ownership": "derived_from_profiles", "note": "Accepted by Bambu process JSON; physical surface/adhesion impact requires print test."},
    "inner_wall_speed": {"status": EXPERIMENTAL, "legacy_status": SUPPORTED_EXPERIMENTAL, "ownership": "derived_from_profiles", "note": "Accepted by Bambu process JSON; pending physical verification."},
    "top_surface_speed": {"status": EXPERIMENTAL, "legacy_status": SUPPORTED_EXPERIMENTAL, "ownership": "derived_from_profiles", "note": "Accepted by Bambu process JSON; pending physical verification."},
    "bridge_speed": {"status": EXPERIMENTAL, "legacy_status": SUPPORTED_EXPERIMENTAL, "ownership": "derived_from_profiles", "note": "Accepted by Bambu process JSON; pending physical verification."},
    "overhang_1_4_speed": {"status": EXPERIMENTAL, "legacy_status": SUPPORTED_EXPERIMENTAL, "ownership": "derived_from_profiles", "note": "Accepted by Bambu process JSON; pending physical verification."},
    "brim_width": {"status": EXPERIMENTAL, "legacy_status": SUPPORTED_EXPERIMENTAL, "ownership": "derived_from_profiles", "note": "Accepted by Bambu process JSON; pending physical verification."},
    "fuzzy_skin": {"status": RESEARCH_ONLY, "legacy_status": RESEARCH_ONLY, "ownership": "explicitly_configured_by_user", "note": "Only enabled when explicitly requested for texture."},
    "variable_layer_height": {
        "status": UNSUPPORTED,
        "legacy_status": UNSUPPORTED,
        "ownership": "unsupported_by_headless_tooling",
        "note": "Bambu Studio handles adaptive layer height via GUI interactive per-object slider (commented out in PrintConfig.cpp); no headless CLI toggle exists.",
    },
    "nozzle_temperature": {"status": CALIBRATION_REQUIRED, "legacy_status": CALIBRATION_REQUIRED, "ownership": "preserved_from_calibration", "note": "Stays on filament profile or explicit validated calibration."},
    "filament_flow_ratio": {"status": CALIBRATION_REQUIRED, "legacy_status": CALIBRATION_REQUIRED, "ownership": "preserved_from_calibration", "note": "Stays on filament profile or explicit validated calibration."},
    "pressure_advance": {"status": CALIBRATION_REQUIRED, "legacy_status": CALIBRATION_REQUIRED, "ownership": "preserved_from_calibration", "note": "Stays on filament profile or explicit validated calibration."},
    "shrinkage_compensation": {"status": CALIBRATION_REQUIRED, "legacy_status": CALIBRATION_REQUIRED, "ownership": "preserved_from_calibration", "note": "Stays on filament profile or explicit validated calibration."},
    "filament_max_volumetric_speed": {"status": CALIBRATION_REQUIRED, "legacy_status": CALIBRATION_REQUIRED, "ownership": "preserved_from_calibration", "note": "Stays on filament profile or explicit validated calibration."},
    "ironing_flow": {"status": CALIBRATION_REQUIRED, "legacy_status": CALIBRATION_REQUIRED, "ownership": "preserved_from_calibration", "note": "Calibrated ironing parameter preserved from preset."},
    "ironing_speed": {"status": CALIBRATION_REQUIRED, "legacy_status": CALIBRATION_REQUIRED, "ownership": "preserved_from_calibration", "note": "Calibrated ironing parameter preserved from preset."},
    "ironing_spacing": {"status": CALIBRATION_REQUIRED, "legacy_status": CALIBRATION_REQUIRED, "ownership": "preserved_from_calibration", "note": "Calibrated ironing parameter preserved from preset."},
}


def should_search_ironing(features: dict[str, Any], brief: Any, config: dict[str, Any]) -> tuple[bool, str]:
    """Geometry-aware ironing policy checking contiguous top area, fragmentation, material, and locks."""
    text = f"{getattr(brief, 'description', '')} {getattr(brief, 'revision_instructions', '')}".lower()
    if "no ironing" in text or "without ironing" in text:
        return False, "Explicit user opt-out against ironing."
    if "tpu" in str(config.get("material") or "").lower():
        return False, "Ironing is inactive for flexible TPU filaments."
    if getattr(brief, "fit_critical_measurements", None):
        return False, "Ironing is inactive on fit-critical mating parts."
    inferred = features.get("inferred") or {}
    contiguous = float(inferred.get("largest_contiguous_top_area_mm2") or inferred.get("top_horizontal_area_mm2") or 0.0)
    exposed = float(inferred.get("exposed_top_area_mm2") or inferred.get("top_horizontal_area_mm2") or contiguous)
    objective = str(config.get("objective") or "balanced")
    if "ironing" in text:
        return True, "Ironing explicitly requested by user."
    if contiguous < 120.0 and exposed < 160.0:
        return False, f"Largest contiguous flat top ({contiguous:.1f} mm^2) is too small or fragmented for meaningful ironing."
    if objective in {"visual_quality", "precision"}:
        return True, f"Large contiguous horizontal top ({contiguous:.1f} mm^2) matches '{objective}' finish goal."
    if exposed >= 400.0 and contiguous >= 250.0:
        return True, f"Large exposed horizontal top ({contiguous:.1f} mm^2) justifies optional ironing trade-off."
    return False, f"Objective '{objective}' with {contiguous:.1f} mm^2 contiguous top does not justify ironing overhead."
