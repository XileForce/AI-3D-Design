"""Six previously unused release geometries for Track 7D.3.

Frozen before the release comparison. These are not the Track 7D.2 held-out set.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import numpy as np
import trimesh


def _seat(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    mesh.merge_vertices()
    bounds = mesh.bounds
    shift = np.array([
        -(bounds[0][0] + bounds[1][0]) / 2.0,
        -(bounds[0][1] + bounds[1][1]) / 2.0,
        -bounds[0][2],
    ])
    mesh.apply_translation(shift)
    return mesh


def mounting_flange() -> trimesh.Trimesh:
    plate = trimesh.creation.cylinder(radius=28.0, height=6.0, sections=48)
    plate.apply_translation((0.0, 0.0, 3.0))
    hub = trimesh.creation.cylinder(radius=12.0, height=14.0, sections=32)
    hub.apply_translation((0.0, 0.0, 7.0))
    return _seat(trimesh.util.concatenate([plate, hub]))


def rounded_electronics_cover() -> trimesh.Trimesh:
    body = trimesh.creation.box(extents=(70.0, 46.0, 16.0))
    body.apply_translation((0.0, 0.0, 8.0))
    return _seat(body)


def ventilated_cable_guide() -> trimesh.Trimesh:
    base = trimesh.creation.box(extents=(80.0, 18.0, 8.0))
    base.apply_translation((0.0, 0.0, 4.0))
    rib = trimesh.creation.box(extents=(80.0, 4.0, 14.0))
    rib.apply_translation((0.0, 0.0, 7.0))
    return _seat(trimesh.util.concatenate([base, rib]))


def contoured_handle() -> trimesh.Trimesh:
    grip = trimesh.creation.cylinder(radius=8.0, height=90.0, sections=24)
    grip.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2.0, [0, 1, 0]))
    grip.apply_translation((0.0, 0.0, 8.0))
    foot = trimesh.creation.box(extents=(90.0, 16.0, 4.0))
    foot.apply_translation((0.0, 0.0, 2.0))
    return _seat(trimesh.util.concatenate([grip, foot]))


def interlocking_storage_bin() -> trimesh.Trimesh:
    floor = trimesh.creation.box(extents=(40.0, 40.0, 3.0))
    floor.apply_translation((0.0, 0.0, 1.5))
    walls = []
    for dx, dy, sx, sy in (
        (0, -18.5, 40, 3),
        (0, 18.5, 40, 3),
        (-18.5, 0, 3, 34),
        (18.5, 0, 3, 34),
    ):
        wall = trimesh.creation.box(extents=(sx, sy, 18.0))
        wall.apply_translation((dx, dy, 9.0))
        walls.append(wall)
    return _seat(trimesh.util.concatenate([floor, *walls]))


def stepped_decorative_base() -> trimesh.Trimesh:
    plinth = trimesh.creation.box(extents=(64.0, 64.0, 4.0))
    plinth.apply_translation((0.0, 0.0, 2.0))
    step = trimesh.creation.box(extents=(40.0, 40.0, 8.0))
    step.apply_translation((0.0, 0.0, 4.0))
    cap = trimesh.creation.box(extents=(24.0, 24.0, 12.0))
    cap.apply_translation((0.0, 0.0, 6.0))
    return _seat(trimesh.util.concatenate([plinth, step, cap]))


RELEASE_SPECS: list[dict[str, Any]] = [
    {"id": "rel_mounting_flange", "builder": mounting_flange, "description": "mounting flange with a raised hub"},
    {"id": "rel_rounded_electronics_cover", "builder": rounded_electronics_cover, "description": "rounded electronics cover"},
    {"id": "rel_ventilated_cable_guide", "builder": ventilated_cable_guide, "description": "ventilated cable guide"},
    {"id": "rel_contoured_handle", "builder": contoured_handle, "description": "contoured handle on a flat foot"},
    {"id": "rel_interlocking_storage_bin", "builder": interlocking_storage_bin, "description": "small interlocking storage bin"},
    {"id": "rel_stepped_decorative_base", "builder": stepped_decorative_base, "description": "stepped decorative base"},
]


def export_release_manifest(out_dir: Path) -> list[dict[str, Any]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = []
    for spec in RELEASE_SPECS:
        mesh = spec["builder"]()
        path = out_dir / f"{spec['id']}.stl"
        mesh.export(path)
        manifest.append({
            "id": spec["id"],
            "stl_path": str(path),
            "geometry_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "triangle_count": int(len(mesh.faces)),
            "extents_mm": [round(float(v), 2) for v in mesh.extents],
            "watertight": bool(mesh.is_watertight),
            "description": spec["description"],
            "objective": "balanced",
            "support_policy": "automatic",
            "materials": ["pla", "petg"],
        })
    return manifest
