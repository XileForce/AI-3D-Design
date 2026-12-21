"""Build one complete manufacturing configuration from a baseline and an assignment.

Changing layer height updates shell layer counts and the process rows together.
Temperature, flow, pressure advance and shrinkage stay untouched.
"""

from __future__ import annotations

import math
from copy import deepcopy
from typing import Any

from studio.optimizer.contract import fingerprint

LOCKED_PROCESS_KEYS = {
    "nozzle_temperature",
    "filament_flow_ratio",
    "pressure_advance",
    "shrinkage_compensation",
    "variable_layer_height",
}

EFFECTIVE_FIELDS = (
    "material",
    "nozzle_mm",
    "layer_height_mm",
    "wall_loops",
    "top_shell_layers",
    "bottom_shell_layers",
    "infill_density_pct",
    "infill_pattern",
    "seam_position",
    "brim_type",
    "support_strategy",
    "supports",
    "rotation_deg",
    "layout_mode",
)


def shell_layers_for_height(baseline_layers: int, baseline_height: float, new_height: float, *, floor: int) -> int:
    """Keep the physical shell thickness when the layer height changes."""
    if new_height <= 0:
        raise ValueError("Layer height must be positive.")
    thickness = max(0.0, float(baseline_layers) * float(baseline_height))
    needed = math.ceil(thickness / float(new_height) - 1e-9)
    return max(int(floor), int(needed))


def effective_settings(config: dict[str, Any]) -> dict[str, Any]:
    advanced = ((config.get("advanced_settings") or {}).get("overrides") or {})
    process = {
        row["key"]: row["value"]
        for row in config.get("process_settings") or []
        if row.get("status") == "supported" and row.get("key") not in LOCKED_PROCESS_KEYS
    }
    body = {name: config.get(name) for name in EFFECTIVE_FIELDS}
    body["advanced"] = {key: advanced.get(key) for key in (
        "ironing_type", "enable_wrapping_detection", "interlocking_beam", "wall_generator", "print_sequence"
    )}
    body["supported_process"] = process
    return body


def configuration_fingerprint(config: dict[str, Any]) -> str:
    return fingerprint(effective_settings(config))


def _sync_process(config: dict[str, Any]) -> None:
    advanced = ((config.get("advanced_settings") or {}).get("overrides") or {})
    support_on = config.get("support_strategy") not in {"none", "off"} and bool(config.get("supports", True))
    if config.get("support_policy") == "strict_support_free":
        support_on = False
        config["supports"] = False
        config["support_strategy"] = "none"
    from studio.slicer import compile_brim_type

    brim = compile_brim_type(str(config.get("brim_type") or "auto_brim"))
    values = {
        "layer_height": f"{float(config['layer_height_mm']):.2f}",
        "wall_loops": str(int(config["wall_loops"])),
        "top_shell_layers": str(int(config["top_shell_layers"])),
        "bottom_shell_layers": str(int(config["bottom_shell_layers"])),
        "sparse_infill_density": f"{int(config['infill_density_pct'])}%",
        "sparse_infill_pattern": str(config["infill_pattern"]),
        "seam_position": str(config.get("seam_position") or "aligned"),
        "brim_type": brim["applied"] or str(config.get("brim_type") or "auto_brim"),
        "enable_support": "1" if support_on else "0",
        "support_type": "tree(auto)" if "tree" in str(config.get("support_strategy")) else "normal(auto)",
        "ironing_type": str(advanced.get("ironing_type") or "no ironing"),
        "enable_wrapping_detection": str(advanced.get("enable_wrapping_detection") or "0"),
        "interlocking_beam": str(advanced.get("interlocking_beam") or "0"),
        "wall_generator": str(advanced.get("wall_generator") or "classic"),
    }
    rows = list(config.get("process_settings") or [])
    seen = set()
    for row in rows:
        key = row.get("key")
        if key in values and row.get("status") == "supported":
            row["value"] = values[key]
            seen.add(key)
        if key in LOCKED_PROCESS_KEYS:
            row["status"] = "unsupported"
    for key, value in values.items():
        if key not in seen and key not in LOCKED_PROCESS_KEYS:
            rows.append({"key": key, "value": value, "status": "supported"})
    config["process_settings"] = rows
    config["supports"] = support_on


def compile_configuration(baseline: dict[str, Any], assignment: dict[str, Any] | None = None) -> dict[str, Any]:
    config = deepcopy(baseline)
    assignment = dict(assignment or {})
    base_layer = float(config["layer_height_mm"])
    base_top = int(config["top_shell_layers"])
    base_bottom = int(config["bottom_shell_layers"])
    if "layer_height_mm" in assignment:
        config["layer_height_mm"] = float(assignment["layer_height_mm"])
    new_layer = float(config["layer_height_mm"])
    floor_top = int(assignment.get("min_top_shell_layers") or 3)
    floor_bottom = int(assignment.get("min_bottom_shell_layers") or 3)
    config["top_shell_layers"] = shell_layers_for_height(base_top, base_layer, new_layer, floor=floor_top)
    config["bottom_shell_layers"] = shell_layers_for_height(base_bottom, base_layer, new_layer, floor=floor_bottom)
    for key in ("wall_loops", "infill_density_pct"):
        if key in assignment:
            config[key] = int(assignment[key])
    for key in ("infill_pattern", "seam_position", "brim_type", "support_strategy"):
        if key in assignment:
            config[key] = assignment[key]
    if "supports" in assignment:
        config["supports"] = bool(assignment["supports"])
    if assignment.get("rotation_deg") is not None:
        config["rotation_deg"] = list(assignment["rotation_deg"])
    if assignment.get("layout_mode"):
        config["layout_mode"] = assignment["layout_mode"]
    if assignment.get("fixed_layout") is not None:
        config["fixed_layout"] = assignment["fixed_layout"]
        config["quarter_turn"] = bool(assignment.get("quarter_turn"))
    advanced = config.setdefault("advanced_settings", {}).setdefault("overrides", {})
    for key in ("ironing_type", "wall_generator", "enable_wrapping_detection", "interlocking_beam"):
        if key in assignment:
            advanced[key] = str(assignment[key])
    # Locked calibration fields are never taken from an assignment.
    for key in ("nozzle_temperature", "filament_flow_ratio", "pressure_advance", "shrinkage_compensation"):
        assignment.pop(key, None)
    config["family"] = assignment.get("family") or config.get("family") or "baseline"
    config["name"] = assignment.get("name") or config.get("name") or "baseline"
    for meta in ("stage", "reason", "parent", "interaction_order_stage"):
        if assignment.get(meta) is not None:
            config[meta] = assignment.get(meta)
        elif config.get(meta) is None and baseline.get(meta) is not None:
            config[meta] = baseline.get(meta)
    _sync_process(config)
    config["configuration_fingerprint"] = configuration_fingerprint(config)
    config["shell_thickness_mm"] = {
        "top": round(config["top_shell_layers"] * new_layer, 4),
        "bottom": round(config["bottom_shell_layers"] * new_layer, 4),
    }
    return config
