"""Separate the identity of a slice from the identity of a search policy.

A different effort or objective can reuse a slice. A different geometry,
profile, calibration, support policy, or slicer version cannot.
"""

from __future__ import annotations

from typing import Any

from studio.optimizer.compiler import effective_settings
from studio.optimizer.contract import fingerprint


def slice_identity(
    config: dict[str, Any],
    *,
    geometry_sha: str | None,
    slicer_version: str | None,
    verification_version: str,
) -> str:
    nozzle = config.get("nozzle") if isinstance(config.get("nozzle"), dict) else {}
    return fingerprint({
        "kind": "slice",
        "geometry": geometry_sha,
        "effective": effective_settings(config),
        "support_policy": config.get("support_policy"),
        "build_plate": config.get("build_plate"),
        "material": config.get("material"),
        "filament_variant": config.get("filament_variant"),
        "calibration": config.get("calibration_fingerprint"),
        "nozzle_mm": config.get("nozzle_mm"),
        "nozzle_type": nozzle.get("type") or nozzle.get("flow_variant"),
        "printer_profile": config.get("printer_profile"),
        "slicer_version": slicer_version,
        "verification_version": verification_version,
        "rotation_deg": config.get("rotation_deg"),
        "layout_mode": config.get("layout_mode"),
    })


def policy_identity(
    slice_key: str,
    *,
    objective: str,
    effort: str,
    constraints: dict[str, Any],
    algorithm: str,
) -> str:
    return fingerprint({
        "kind": "policy",
        "slice": slice_key,
        "objective": objective,
        "effort": effort,
        "constraints": constraints,
        "algorithm": algorithm,
    })
