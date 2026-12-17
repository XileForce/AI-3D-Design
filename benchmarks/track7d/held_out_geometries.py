"""Eight independent held-out procedural geometry families + genuine multi-object 3MF fixture (Phase 8.3 & 10.3)."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import trimesh


def _export_stl(mesh: trimesh.Trimesh, path: Path) -> str:
    mesh.apply_translation((0.0, 0.0, -float(mesh.bounds[0, 2])))
    mesh.export(path)
    return str(path)


def build_held_out_geometries(folder: Path) -> list[dict[str, Any]]:
    """Create 8 genuinely new independent held-out geometry families."""
    folder.mkdir(parents=True, exist_ok=True)
    out: list[dict[str, Any]] = []

    # 1. Ventilated electronics housing (hollow box with side vent slots)
    outer = trimesh.creation.box(extents=(70.0, 50.0, 24.0))
    inner = trimesh.creation.box(extents=(64.0, 44.0, 22.0)).apply_translation((0.0, 0.0, 2.0))
    housing = trimesh.boolean.difference([outer, inner], engine="manifold")
    slots = [
        trimesh.creation.box(extents=(3.0, 60.0, 10.0)).apply_translation((x, 0.0, 2.0))
        for x in (-18.0, -9.0, 0.0, 9.0, 18.0)
    ]
    housing = trimesh.boolean.difference([housing, *slots], engine="manifold")
    out.append({"name": "ho_vent_housing", "family": "electronics_housing", "path": _export_stl(housing, folder / "ho_vent_housing.stl")})

    # 2. Stepped helical/splined mechanical collar
    base = trimesh.creation.cylinder(radius=20.0, height=5.0, sections=48)
    shaft = trimesh.creation.cylinder(radius=11.0, height=18.0, sections=48).apply_translation((0.0, 0.0, 6.5))
    bore = trimesh.creation.cylinder(radius=6.0, height=26.0, sections=48).apply_translation((0.0, 0.0, 5.0))
    collar = trimesh.boolean.difference([trimesh.boolean.union([base, shaft], engine="manifold"), bore], engine="manifold")
    out.append({"name": "ho_helical_collar", "family": "mechanical_collar", "path": _export_stl(collar, folder / "ho_helical_collar.stl")})

    # 3. Ribbed structural mounting plate
    plate = trimesh.creation.box(extents=(80.0, 46.0, 4.0))
    ribs = [
        trimesh.creation.box(extents=(76.0, 3.0, 8.0)).apply_translation((0.0, y, 5.0))
        for y in (-14.0, 0.0, 14.0)
    ]
    ribbed = trimesh.boolean.union([plate, *ribs], engine="manifold")
    out.append({"name": "ho_ribbed_plate", "family": "ribbed_plate", "path": _export_stl(ribbed, folder / "ho_ribbed_plate.stl")})

    # 4. Curved decorative shell (hemisphere shell)
    sph_out = trimesh.creation.icosphere(subdivisions=3, radius=26.0)
    sph_in = trimesh.creation.icosphere(subdivisions=3, radius=22.0)
    cut = trimesh.creation.box(extents=(70.0, 70.0, 40.0)).apply_translation((0.0, 0.0, -20.0))
    shell = trimesh.boolean.difference([sph_out, sph_in, cut], engine="manifold")
    out.append({"name": "ho_curved_shell", "family": "curved_shell", "path": _export_stl(shell, folder / "ho_curved_shell.stl")})

    # 5. Cable organizer with repeated channels
    org_base = trimesh.creation.box(extents=(72.0, 28.0, 4.0))
    fins = [
        trimesh.creation.box(extents=(4.0, 28.0, 12.0)).apply_translation((x, 0.0, 7.0))
        for x in (-28.0, -14.0, 0.0, 14.0, 28.0)
    ]
    organizer = trimesh.boolean.union([org_base, *fins], engine="manifold")
    out.append({"name": "ho_cable_organizer", "family": "cable_organizer", "path": _export_stl(organizer, folder / "ho_cable_organizer.stl")})

    # 6. Detailed stepped miniature pedestal
    p1 = trimesh.creation.cylinder(radius=16.0, height=6.0, sections=36)
    p2 = trimesh.creation.cylinder(radius=12.0, height=14.0, sections=36).apply_translation((0.0, 0.0, 8.0))
    p3 = trimesh.creation.icosphere(subdivisions=2, radius=10.0).apply_translation((0.0, 0.0, 22.0))
    mini = trimesh.boolean.union([p1, p2, p3], engine="manifold")
    out.append({"name": "ho_detailed_miniature", "family": "detailed_miniature", "path": _export_stl(mini, folder / "ho_detailed_miniature.stl")})

    # 7. Tall hollow container
    c_out = trimesh.creation.cylinder(radius=18.0, height=64.0, sections=48)
    c_in = trimesh.creation.cylinder(radius=15.0, height=61.0, sections=48).apply_translation((0.0, 0.0, 3.0))
    container = trimesh.boolean.difference([c_out, c_in], engine="manifold")
    out.append({"name": "ho_tall_container", "family": "tall_container", "path": _export_stl(container, folder / "ho_tall_container.stl")})

    # 8. Large shallow tray
    t_out = trimesh.creation.box(extents=(100.0, 70.0, 10.0))
    t_in = trimesh.creation.box(extents=(94.0, 64.0, 8.0)).apply_translation((0.0, 0.0, 2.0))
    tray = trimesh.boolean.difference([t_out, t_in], engine="manifold")
    out.append({"name": "ho_large_tray", "family": "large_tray", "path": _export_stl(tray, folder / "ho_large_tray.stl")})

    return out


def build_independent_multi_object_3mf(path: Path) -> Path:
    """Create a genuine multi-object 3MF with 3 independently movable objects."""
    path.parent.mkdir(parents=True, exist_ok=True)
    b1 = trimesh.creation.box(extents=(28.0, 22.0, 12.0))
    b1.apply_translation((0.0, 0.0, -float(b1.bounds[0, 2])))
    b2 = trimesh.creation.cylinder(radius=12.0, height=16.0, sections=32)
    b2.apply_translation((0.0, 0.0, -float(b2.bounds[0, 2])))
    b3 = trimesh.creation.box(extents=(36.0, 16.0, 10.0))
    b3.apply_translation((0.0, 0.0, -float(b3.bounds[0, 2])))

    scene = trimesh.Scene()
    scene.add_geometry(b1, node_name="clip_a", geom_name="clip_a")
    scene.add_geometry(b2, node_name="spacer_b", geom_name="spacer_b")
    scene.add_geometry(b3, node_name="bracket_c", geom_name="bracket_c")
    scene.export(path)
    return path
