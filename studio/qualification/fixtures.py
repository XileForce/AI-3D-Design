"""Procedural qualification meshes. These are generated, not stored as binaries."""

from __future__ import annotations

from pathlib import Path

import trimesh


def build_fixtures(folder: Path) -> list[dict]:
    folder.mkdir(parents=True, exist_ok=True)
    specs = {
        "flat_plaque": trimesh.creation.box(extents=(80, 50, 3)),
        "functional_bracket": trimesh.creation.box(extents=(60, 20, 40)),
        "thin_wall_enclosure": trimesh.creation.box(extents=(50, 40, 30)),
        "curved_cosmetic": trimesh.creation.icosphere(subdivisions=2, radius=20),
        "tall_narrow": trimesh.creation.box(extents=(12, 12, 80)),
        "bridge": trimesh.creation.box(extents=(40, 10, 4)),
        "unsupported_island": _island(),
        "overhang": trimesh.creation.cone(radius=15, height=20, sections=16),
        "support_required": _island(),
        "support_free_corrected": trimesh.creation.box(extents=(30, 30, 20)),
    }
    rows = []
    for name, mesh in specs.items():
        path = folder / f"{name}.stl"
        mesh.export(path)
        rows.append({"name": name, "path": str(path), "triangles": int(len(mesh.faces)), "portable": True})
    rows.append({"name": "multi_part_assembly", "path": None, "portable": True, "note": "Two-box assembly is built by the harness when a slicer is present."})
    rows.append({"name": "mixed_plate", "path": None, "portable": True, "note": "Layout comparison uses the portable boxes."})
    return rows


def _island() -> trimesh.Trimesh:
    base = trimesh.creation.box(extents=(20, 20, 4))
    floating = trimesh.creation.box(extents=(6, 6, 4)).apply_translation((0, 0, 12))
    return trimesh.util.concatenate([base, floating])


def optional_local_projects() -> list[dict]:
    names = (
        "projects/saturn_v_180_petg",
        "projects/demos/dragon_display_base",
    )
    rows = []
    root = Path(__file__).resolve().parents[2]
    for name in names:
        path = root / name
        rows.append({"name": name, "present": path.is_dir(), "status": "AVAILABLE" if path.is_dir() else "FIXTURE_UNAVAILABLE"})
    rows.append({"name": "original_f1_engine_cluster", "present": False, "status": "FIXTURE_UNAVAILABLE", "note": "Local archive only."})
    rows.append({"name": "corrected_f1_engine_cluster", "present": False, "status": "FIXTURE_UNAVAILABLE", "note": "Local archive only."})
    return rows
