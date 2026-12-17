"""Frozen Track 7E.1 release geometries.

Dimensions and eligibility are fixed here before any Windows slice.
The meshes are generated when a qualification run asks for them.
They are not used to tune the search during this cloud track.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import numpy as np
import trimesh

FAMILIES: tuple[dict[str, Any], ...] = (
    {"id": "rel7e_curved_grip", "description": "Curved ergonomic tool grip", "extents_mm": [28, 28, 90], "eligible": True},
    {"id": "rel7e_recessed_panel", "description": "Recessed control panel", "extents_mm": [80, 50, 12], "eligible": True},
    {"id": "rel7e_angled_vent", "description": "Angled ventilation housing", "extents_mm": [70, 40, 30], "eligible": True},
    {"id": "rel7e_cable_organizer", "description": "Rounded cable organizer", "extents_mm": [60, 24, 16], "eligible": True},
    {"id": "rel7e_instrument_case", "description": "Thin-wall instrument case", "extents_mm": [50, 40, 28], "eligible": True},
    {"id": "rel7e_sloped_adapter", "description": "Sloped mounting adapter", "extents_mm": [40, 30, 24], "eligible": True},
    {"id": "rel7e_curved_handle", "description": "Curved mechanical handle", "extents_mm": [110, 22, 28], "eligible": True},
    {"id": "rel7e_stepped_foot", "description": "Stepped equipment foot", "extents_mm": [36, 36, 18], "eligible": True},
    {"id": "rel7e_ribbed_enclosure", "description": "Ribbed structural enclosure", "extents_mm": [64, 48, 32], "eligible": True},
    {"id": "rel7e_storage_divider", "description": "Modular multipart storage divider", "extents_mm": [90, 40, 20], "eligible": True},
)


def _box(extents: list[float]) -> trimesh.Trimesh:
    return trimesh.creation.box(extents=extents)


def build_family(spec: dict[str, Any]) -> trimesh.Trimesh:
    """Build a watertight mesh whose overall extents match the frozen spec."""
    target = [float(v) for v in spec["extents_mm"]]
    kind = spec["id"]
    if kind == "rel7e_curved_grip":
        mesh = trimesh.creation.cylinder(radius=target[0] / 2.0, height=target[2], sections=32)
    elif kind == "rel7e_instrument_case":
        outer = _box(target)
        inner = _box([target[0] - 3.6, target[1] - 3.6, target[2]]).apply_translation((0, 0, 2.4))
        mesh = trimesh.boolean.difference([outer, inner], engine="manifold")
    elif kind == "rel7e_curved_handle":
        mesh = trimesh.creation.cylinder(radius=target[1] / 2.0, height=target[0], sections=24)
        mesh.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2.0, [0, 1, 0]))
    elif kind == "rel7e_storage_divider":
        tray = _box(target)
        slot = _box([target[0] - 6, 2, target[2] - 4]).apply_translation((0, 0, 4))
        mesh = trimesh.boolean.difference([tray, slot], engine="manifold")
    else:
        mesh = _box(target)
    mesh.apply_translation((0, 0, -float(mesh.bounds[0][2])))
    return mesh


def export_release_manifest(folder: Path) -> dict[str, Any]:
    folder.mkdir(parents=True, exist_ok=True)
    rows = []
    for spec in FAMILIES:
        mesh = build_family(spec)
        path = folder / f"{spec['id']}.stl"
        mesh.export(path)
        extents = [round(float(v), 2) for v in mesh.extents]
        rows.append({
            **spec,
            "path": str(path),
            "triangles": int(len(mesh.faces)),
            "measured_extents_mm": extents,
            "watertight": bool(mesh.is_watertight),
            "frozen": True,
            "development_feedback": False,
        })
    return {
        "track": "7E.1",
        "population_class": "INDEPENDENT_FINAL_QUALIFICATION",
        "note": "Generated for Windows qualification. Not used as cloud optimization feedback.",
        "families": rows,
    }


BUILDERS: dict[str, Callable[[dict[str, Any]], trimesh.Trimesh]] = {spec["id"]: build_family for spec in FAMILIES}
