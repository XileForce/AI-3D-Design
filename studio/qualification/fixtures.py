"""Procedural qualification meshes. These are generated, not stored as binaries."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import trimesh


def _ground(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    mesh = mesh.copy()
    min_z = float(mesh.bounds[0][2])
    mesh.apply_translation((0.0, 0.0, -min_z))
    return mesh


def _union(parts: list[trimesh.Trimesh]) -> trimesh.Trimesh:
    return trimesh.boolean.union(parts, engine="manifold")


def _diff(base: trimesh.Trimesh, cutters: list[trimesh.Trimesh]) -> trimesh.Trimesh:
    return trimesh.boolean.difference([base, *cutters], engine="manifold")


def _flat_plaque() -> trimesh.Trimesh:
    outer = _ground(trimesh.creation.box(extents=(80.0, 50.0, 4.0)))
    pocket = trimesh.creation.box(extents=(68.0, 38.0, 1.2)).apply_translation((0.0, 0.0, 3.6))
    return _ground(_diff(outer, [pocket]))


def _triangular_prism(x0: float, x1: float, z0: float, z1: float, width_y: float) -> trimesh.Trimesh:
    hy = width_y / 2.0
    verts = np.array([
        [x0, -hy, z0],
        [x1, -hy, z0],
        [x0, -hy, z1],
        [x0, hy, z0],
        [x1, hy, z0],
        [x0, hy, z1],
    ])
    faces = np.array([
        [0, 1, 2],
        [3, 5, 4],
        [0, 4, 1], [0, 3, 4],
        [1, 5, 2], [1, 4, 5],
        [2, 3, 0], [2, 5, 3],
    ])
    prism = trimesh.Trimesh(vertices=verts, faces=faces, process=True)
    prism.fix_normals()
    return prism


def _functional_bracket() -> trimesh.Trimesh:
    # L-bracket (60 x 24 x 40 mm) with gusset rib and 3 mounting holes.
    base = trimesh.creation.box(extents=(60.0, 24.0, 6.0)).apply_translation((0.0, 0.0, 3.0))
    wall = trimesh.creation.box(extents=(6.0, 24.0, 40.0)).apply_translation((-27.0, 0.0, 20.0))
    rib = _triangular_prism(-25.0, -4.0, 5.0, 26.0, 5.0)
    body = _union([base, wall, rib])
    hole_base_1 = trimesh.creation.cylinder(radius=2.6, height=12.0, sections=24).apply_translation((16.0, -6.0, 3.0))
    hole_base_2 = trimesh.creation.cylinder(radius=2.6, height=12.0, sections=24).apply_translation((16.0, 6.0, 3.0))
    hole_wall = trimesh.creation.cylinder(radius=2.6, height=12.0, sections=24)
    hole_wall.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2.0, [0.0, 1.0, 0.0]))
    hole_wall.apply_translation((-27.0, 0.0, 28.0))
    return _ground(_diff(body, [hole_base_1, hole_base_2, hole_wall]))


def _thin_wall_enclosure() -> trimesh.Trimesh:
    # Hollow open-top box: 50 x 40 x 30 mm with 1.8 mm walls and 2.4 mm floor.
    wall_t = 1.8
    floor_t = 2.4
    outer = trimesh.creation.box(extents=(50.0, 40.0, 30.0)).apply_translation((0.0, 0.0, 15.0))
    cavity = trimesh.creation.box(
        extents=(50.0 - 2.0 * wall_t, 40.0 - 2.0 * wall_t, 30.0)
    ).apply_translation((0.0, 0.0, 15.0 + floor_t))
    return _ground(_diff(outer, [cavity]))


def _curved_cosmetic() -> trimesh.Trimesh:
    sphere = trimesh.creation.icosphere(subdivisions=3, radius=20.0)
    # Slice bottom flat at z = -12 so it rests stably on the plate with a curved dome above.
    cutter = trimesh.creation.box(extents=(60.0, 60.0, 30.0)).apply_translation((0.0, 0.0, -27.0))
    return _ground(_diff(sphere, [cutter]))


def _tall_narrow() -> trimesh.Trimesh:
    column = trimesh.creation.box(extents=(12.0, 12.0, 74.0)).apply_translation((0.0, 0.0, 37.0))
    cap = trimesh.creation.box(extents=(16.0, 16.0, 6.0)).apply_translation((0.0, 0.0, 77.0))
    return _ground(_union([column, cap]))


def _bridge() -> trimesh.Trimesh:
    # Two 10x12x22 pillars separated by a 26 mm clear air span, topped by a 46x12x4 deck.
    left = trimesh.creation.box(extents=(10.0, 12.0, 22.0)).apply_translation((-18.0, 0.0, 11.0))
    right = trimesh.creation.box(extents=(10.0, 12.0, 22.0)).apply_translation((18.0, 0.0, 11.0))
    deck = trimesh.creation.box(extents=(46.0, 12.0, 4.0)).apply_translation((0.0, 0.0, 24.0))
    return _ground(_union([left, right, deck]))


def _island() -> trimesh.Trimesh:
    base = trimesh.creation.box(extents=(24.0, 24.0, 4.0)).apply_translation((0.0, 0.0, 2.0))
    floating = trimesh.creation.box(extents=(8.0, 8.0, 6.0)).apply_translation((0.0, 0.0, 17.0))
    return _ground(trimesh.util.concatenate([base, floating]))


def _overhang() -> trimesh.Trimesh:
    # Inverted frustum atop a base stem: genuine 55-deg downward-facing overhang around 360 deg.
    stem = trimesh.creation.cylinder(radius=6.0, height=8.0, sections=32).apply_translation((0.0, 0.0, 4.0))
    verts_top_r = 22.0
    verts_bot_r = 6.0
    flare = trimesh.creation.cone(radius=verts_top_r, height=14.0, sections=32)
    # Flip cone upside down so the wide face is at the top and sloped wall faces downward.
    flare.apply_transform(trimesh.transformations.rotation_matrix(np.pi, [1.0, 0.0, 0.0]))
    flare.apply_translation((0.0, 0.0, 18.0))
    # Trim tip below z=8 so it sits cleanly on the stem
    trim = trimesh.creation.box(extents=(60.0, 60.0, 20.0)).apply_translation((0.0, 0.0, -2.0))
    flared = _diff(flare, [trim])
    return _ground(_union([stem, flared]))


def _support_required() -> trimesh.Trimesh:
    # Vertical column with an unsupported horizontal cantilever arm at z=16..22 mm.
    column = trimesh.creation.box(extents=(12.0, 14.0, 24.0)).apply_translation((-12.0, 0.0, 12.0))
    arm = trimesh.creation.box(extents=(24.0, 14.0, 6.0)).apply_translation((6.0, 0.0, 19.0))
    return _ground(_union([column, arm]))


def _support_free_corrected() -> trimesh.Trimesh:
    # Vertical column with a 51-deg chamfered support rib fully supporting the arm underside.
    column = trimesh.creation.box(extents=(12.0, 14.0, 28.0)).apply_translation((-12.0, 0.0, 14.0))
    arm = trimesh.creation.box(extents=(18.0, 14.0, 6.0)).apply_translation((3.0, 0.0, 25.0))
    # Right-triangle gusset with vertical leg along x=-6.5 (z=0..22.5) and top leg supporting arm up to x=12, z=22.5
    hy = 7.0
    verts = np.array([
        [-6.5, -hy, 0.0],
        [-6.5, -hy, 22.5],
        [12.0, -hy, 22.5],
        [-6.5, hy, 0.0],
        [-6.5, hy, 22.5],
        [12.0, hy, 22.5],
    ])
    faces = np.array([
        [0, 1, 2],
        [3, 5, 4],
        [0, 4, 1], [0, 3, 4],
        [1, 5, 2], [1, 4, 5],
        [2, 3, 0], [2, 5, 3],
    ])
    rib = trimesh.Trimesh(vertices=verts, faces=faces, process=True)
    rib.fix_normals()
    return _ground(_union([column, arm, rib]))


def _multi_part_assembly() -> tuple[trimesh.Trimesh, trimesh.Trimesh]:
    # Part A: Base tray with locating pocket; Part B: Matching cap with locating boss (0.25 mm clearance).
    outer_a = trimesh.creation.box(extents=(36.0, 28.0, 8.0)).apply_translation((0.0, 0.0, 4.0))
    pocket_a = trimesh.creation.box(extents=(24.5, 16.5, 4.0)).apply_translation((0.0, 0.0, 7.0))
    part_a = _ground(_diff(outer_a, [pocket_a]))

    cap_top = trimesh.creation.box(extents=(36.0, 28.0, 4.0)).apply_translation((0.0, 0.0, 2.0))
    boss_b = trimesh.creation.box(extents=(24.0, 16.0, 3.0)).apply_translation((0.0, 0.0, 5.5))
    part_b = _ground(_union([cap_top, boss_b]))
    return part_a, part_b


def build_fixtures(folder: Path) -> list[dict[str, Any]]:
    folder.mkdir(parents=True, exist_ok=True)
    specs = {
        "flat_plaque": _flat_plaque(),
        "functional_bracket": _functional_bracket(),
        "thin_wall_enclosure": _thin_wall_enclosure(),
        "curved_cosmetic": _curved_cosmetic(),
        "tall_narrow": _tall_narrow(),
        "bridge": _bridge(),
        "unsupported_island": _island(),
        "overhang": _overhang(),
        "support_required": _support_required(),
        "support_free_corrected": _support_free_corrected(),
    }
    rows: list[dict[str, Any]] = []
    for name, mesh in specs.items():
        path = folder / f"{name}.stl"
        mesh.export(path)
        rows.append({
            "name": name,
            "path": str(path),
            "triangles": int(len(mesh.faces)),
            "extents_mm": [round(float(v), 2) for v in mesh.extents],
            "volume_mm3": round(float(abs(mesh.volume)), 2),
            "watertight": bool(mesh.is_watertight),
            "portable": True,
        })

    part_a, part_b = _multi_part_assembly()
    part_a_path = folder / "multi_part_assembly_base.stl"
    part_b_path = folder / "multi_part_assembly_cap.stl"
    part_a.export(part_a_path)
    part_b.export(part_b_path)
    combined_assembly = trimesh.util.concatenate([
        part_a.copy().apply_translation((-24.0, 0.0, 0.0)),
        part_b.copy().apply_translation((24.0, 0.0, 0.0)),
    ])
    assembly_path = folder / "multi_part_assembly.stl"
    combined_assembly.export(assembly_path)
    rows.append({
        "name": "multi_part_assembly",
        "path": str(assembly_path),
        "parts": [str(part_a_path), str(part_b_path)],
        "triangles": int(len(combined_assembly.faces)),
        "extents_mm": [round(float(v), 2) for v in combined_assembly.extents],
        "watertight": bool(part_a.is_watertight and part_b.is_watertight),
        "portable": True,
    })

    mixed_plate = trimesh.util.concatenate([
        specs["functional_bracket"].copy().apply_translation((-55.0, 0.0, 0.0)),
        specs["thin_wall_enclosure"].copy().apply_translation((15.0, 0.0, 0.0)),
        specs["flat_plaque"].copy().apply_translation((0.0, 60.0, 0.0)),
    ])
    mixed_path = folder / "mixed_plate.stl"
    mixed_plate.export(mixed_path)
    rows.append({
        "name": "mixed_plate",
        "path": str(mixed_path),
        "parts": [str(folder / "functional_bracket.stl"), str(folder / "thin_wall_enclosure.stl"), str(folder / "flat_plaque.stl")],
        "triangles": int(len(mixed_plate.faces)),
        "extents_mm": [round(float(v), 2) for v in mixed_plate.extents],
        "portable": True,
    })
    return rows


def optional_local_projects() -> list[dict[str, Any]]:
    root = Path(__file__).resolve().parents[2]
    candidates = [
        ("saturn_v_rocket_body", root / "projects" / "saturn_v_180_petg" / "exports" / "stl" / "rocket_body.stl", "petg", "automatic"),
        (
            "original_f1_engine_cluster",
            root / "projects" / "saturn_v_180_petg" / "archive" / "failed" / "20261216T060140-421dafec-c680a553" / "exports" / "stl" / "f1_engine_cluster.stl",
            "petg",
            "strict_support_free",
        ),
        ("corrected_f1_engine_cluster", root / "projects" / "saturn_v_180_petg" / "exports" / "stl" / "f1_engine_cluster_print.stl", "petg", "strict_support_free"),
    ]
    dragon_path = None
    for ddir in (
        root / "projects" / "track6c-dragon" / "exports" / "stl",
        root / "projects" / "demos" / "dragon_display_base" / "exports" / "stl",
        root / "projects" / "medieval-dragon" / "exports" / "stl",
    ):
        if ddir.is_dir():
            stls = sorted(ddir.glob("*.stl"))
            if stls:
                dragon_path = stls[0]
                break
    candidates.append(("dragon", dragon_path or (root / "projects" / "track6c-dragon" / "exports" / "stl" / "mesh.stl"), "pla", "automatic"))

    rows: list[dict[str, Any]] = []
    for name, path, mat, policy in candidates:
        present = bool(path and path.is_file())
        rows.append(
            {
                "name": name,
                "path": str(path) if present else None,
                "present": present,
                "material": mat,
                "support_policy": policy,
                "status": "AVAILABLE" if present else "FIXTURE_UNAVAILABLE",
            }
        )
    for dname in ("projects/saturn_v_180_petg", "projects/demos/dragon_display_base"):
        dpath = root / dname
        rows.append({"name": dname, "present": dpath.is_dir(), "status": "AVAILABLE" if dpath.is_dir() else "FIXTURE_UNAVAILABLE"})
    return rows
