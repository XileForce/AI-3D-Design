"""Advanced Bambu Studio manufacturing settings capability registry (Track 8C)."""

from __future__ import annotations

from typing import Any

CAPABILITY_REGISTRY: list[dict[str, Any]] = [
    {"feature": "layer_height", "status": "SUPPORTED", "verifiable_in_artifact": True, "notes": "Verified in project_settings.config and G-code."},
    {"feature": "wall_loops", "status": "SUPPORTED", "verifiable_in_artifact": True, "notes": "Verified in project_settings.config."},
    {"feature": "sparse_infill_density", "status": "SUPPORTED", "verifiable_in_artifact": True, "notes": "Verified in project_settings.config."},
    {"feature": "sparse_infill_pattern", "status": "SUPPORTED", "verifiable_in_artifact": True, "notes": "Verified in project_settings.config."},
    {"feature": "brim_type", "status": "SUPPORTED", "verifiable_in_artifact": True, "notes": "Verified in G-code brim extrusion moves."},
    {"feature": "brim_width", "status": "SUPPORTED", "verifiable_in_artifact": True, "notes": "Verified in project_settings.config."},
    {"feature": "brim_object_gap", "status": "SUPPORTED", "verifiable_in_artifact": True, "notes": "Verified in project_settings.config."},
    {"feature": "enable_support", "status": "SUPPORTED", "verifiable_in_artifact": True, "notes": "Verified in G-code support extrusion moves."},
    {"feature": "support_type", "status": "SUPPORTED", "verifiable_in_artifact": True, "notes": "Verified in project_settings.config."},
    {"feature": "ironing_type", "status": "CONDITIONALLY_SUPPORTED", "verifiable_in_artifact": True, "notes": "Disabled for foaming/flexible materials; verified in G-code."},
    {"feature": "wall_generator", "status": "SUPPORTED", "verifiable_in_artifact": True, "notes": "Arachne/Classic verified in project_settings.config."},
    {"feature": "reduce_crossing_wall", "status": "SUPPORTED", "verifiable_in_artifact": True, "notes": "Added in Track 8C base commit for PLA Aero ooze reduction."},
    {"feature": "enable_wrapping_detection", "status": "SUPPORTED", "verifiable_in_artifact": True, "notes": "H2D clumping detection flag."},
    {"feature": "interlocking_beam", "status": "CONDITIONALLY_SUPPORTED", "verifiable_in_artifact": True, "notes": "Multi-material interfaces only."},
    {"feature": "initial_layer_print_height", "status": "SUPPORTED", "verifiable_in_artifact": True, "notes": "Verified in plate_1.json and config."},
    {"feature": "initial_layer_speed", "status": "SUPPORTED", "verifiable_in_artifact": True, "notes": "Verified in G-code header."},
    {"feature": "initial_layer_infill_speed", "status": "SUPPORTED", "verifiable_in_artifact": True, "notes": "Verified in G-code header."},
    {"feature": "elefant_foot_compensation", "status": "SUPPORTED", "verifiable_in_artifact": True, "notes": "Verified in project_settings.config."},
    {"feature": "variable_layer_height", "status": "EXPOSED_BUT_UNVERIFIED", "verifiable_in_artifact": False, "notes": "Headless CLI cannot apply adaptive layer height; never marked applied."},
    {"feature": "nozzle_temperature", "status": "UNSUPPORTED", "verifiable_in_artifact": True, "notes": "Preserved from calibrated filament preset; never invented as optimizer override."},
    {"feature": "filament_flow_ratio", "status": "UNSUPPORTED", "verifiable_in_artifact": True, "notes": "Preserved from calibrated filament preset; never invented as optimizer override."},
    {"feature": "pressure_advance", "status": "UNSUPPORTED", "verifiable_in_artifact": False, "notes": "Preserved from calibration only."},
    {"feature": "printer_calibration_control", "status": "PRINTER_CONTROL_ONLY", "verifiable_in_artifact": False, "notes": "Out of optimizer scope; read-only."},
    {"feature": "start_pause_cancel_print", "status": "PRINTER_CONTROL_ONLY", "verifiable_in_artifact": False, "notes": "Strictly prohibited."},
]


def recommend_dynamic_ironing(
    *,
    exposed_top_area_mm2: float,
    material: str,
    surface_intent: str = "standard",
    extra_time_budget_s: float | None = None,
) -> dict[str, Any]:
    """Conservative ironing eligibility check. Never overrides foaming/flexible lockouts."""
    mat = (material or "").lower()
    if "aero" in mat or "tpu" in mat:
        return {"enable": False, "ironing_type": "no ironing", "reason": f"Incompatible material '{material}'."}
    if exposed_top_area_mm2 < 50.0:
        return {"enable": False, "ironing_type": "no ironing", "reason": "Insufficient exposed horizontal top area."}
    if surface_intent in {"visual", "presentation", "high"} and (extra_time_budget_s is None or extra_time_budget_s >= 60.0):
        return {"enable": True, "ironing_type": "top", "reason": "Exposed top surface with visual intent."}
    return {"enable": False, "ironing_type": "no ironing", "reason": "Standard intent defaults to no ironing."}


def summarize_registry() -> dict[str, Any]:
    counts: dict[str, int] = {}
    for row in CAPABILITY_REGISTRY:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return {"counts": counts, "total": len(CAPABILITY_REGISTRY), "features": CAPABILITY_REGISTRY}
