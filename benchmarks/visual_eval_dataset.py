"""Deterministic visual evaluation dataset for testing and benchmarking the 3D design critic (Sections 10 & 52)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import trimesh

from studio.preview import render_evaluation_views


def _make_ribbed_vase(*, horizontal_defect: bool = False) -> trimesh.Trimesh:
    base = trimesh.creation.cylinder(radius=28.0, height=110.0, sections=48)
    base.apply_translation([0.0, 0.0, 55.0])
    parts = [base]
    if horizontal_defect:
        for z in np.linspace(20.0, 95.0, 6):
            ring = trimesh.creation.torus(major_radius=29.0, minor_radius=3.5, major_sections=36, minor_sections=12)
            ring.apply_translation([0.0, 0.0, float(z)])
            parts.append(ring)
    else:
        for angle in np.linspace(0.0, 2.0 * np.pi, 10, endpoint=False):
            rib = trimesh.creation.cylinder(radius=3.0, height=102.0, sections=16)
            rib.apply_translation([float(28.5 * np.cos(angle)), float(28.5 * np.sin(angle)), 55.0])
            parts.append(rib)
    return trimesh.util.concatenate(parts)


def _make_vehicle(*, missing_wheel: bool = False, squashed: bool = False) -> trimesh.Trimesh:
    sx = 48.0 if not squashed else 22.0
    sy = 120.0
    sz = 22.0 if not squashed else 46.0
    body = trimesh.creation.box(extents=[sx, sy, sz])
    body.apply_translation([0.0, 0.0, 12.0 + sz / 2.0])
    cabin = trimesh.creation.box(extents=[sx * 0.82, sy * 0.45, sz * 0.75])
    cabin.apply_translation([0.0, -5.0, 12.0 + sz + (sz * 0.75) / 2.0 - 1.0])
    parts = [body, cabin]
    wheel_coords = [
        (-sx / 2.0 - 2.0, sy * 0.30),
        (sx / 2.0 + 2.0, sy * 0.30),
        (-sx / 2.0 - 2.0, -sy * 0.30),
        (sx / 2.0 + 2.0, -sy * 0.30),
    ]
    if missing_wheel:
        wheel_coords.pop(0)
    for wx, wy in wheel_coords:
        w = trimesh.creation.cylinder(radius=11.0, height=7.0, sections=24)
        w.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2.0, [0, 1, 0]))
        w.apply_translation([wx, wy, 11.0])
        parts.append(w)
    return trimesh.util.concatenate(parts)


def _make_winged_creature(*, missing_wing: bool = False) -> trimesh.Trimesh:
    torso = trimesh.creation.capsule(height=40.0, radius=12.0)
    torso.apply_translation([0.0, 0.0, 35.0])
    head = trimesh.creation.icosphere(radius=10.0)
    head.apply_translation([0.0, -10.0, 62.0])
    tail = trimesh.creation.cone(radius=7.0, height=35.0)
    tail.apply_transform(trimesh.transformations.rotation_matrix(-np.pi / 2.0, [1, 0, 0]))
    tail.apply_translation([0.0, 22.0, 22.0])
    parts = [torso, head, tail]
    sides = [1.0] if missing_wing else [-1.0, 1.0]
    for s in sides:
        wing = trimesh.creation.box(extents=[38.0, 4.0, 22.0])
        wing.apply_translation([s * 28.0, 4.0, 46.0])
        parts.append(wing)
    return trimesh.util.concatenate(parts)


def _make_functional_bracket(*, blocked_hole: bool = False) -> trimesh.Trimesh:
    base = trimesh.creation.box(extents=[60.0, 40.0, 6.0])
    base.apply_translation([0.0, 0.0, 3.0])
    upright = trimesh.creation.box(extents=[60.0, 6.0, 40.0])
    upright.apply_translation([0.0, 17.0, 23.0])
    parts = [base, upright]
    if blocked_hole:
        plug = trimesh.creation.box(extents=[22.0, 22.0, 22.0])
        plug.apply_translation([0.0, 0.0, 15.0])
        parts.append(plug)
    return trimesh.util.concatenate(parts)


def _export_repo_cad_design(rel_project: str, out_stl: Path) -> bool:
    """Export an actual repository CAD design (build123d) to STL for realistic benchmark evaluation."""
    from studio.exporting import export_component_stl
    from studio.paths import workspace_root
    from studio.pipeline import load_design

    proj_dir = (workspace_root() / rel_project).resolve()
    if not (proj_dir / "src" / "design.py").is_file():
        return False
    design, _ = load_design(proj_dir)
    if not design.parts:
        return False
    if len(design.parts) == 1:
        export_component_stl(design.parts[0], out_stl, linear=0.25, angular=0.5)
    else:
        meshes = []
        for idx, comp in enumerate(design.parts):
            tmp_p = out_stl.with_name(f"_part_{idx}.stl")
            export_component_stl(comp, tmp_p, linear=0.25, angular=0.5)
            meshes.append(trimesh.load(tmp_p, force="mesh", process=False))
            tmp_p.unlink(missing_ok=True)
        trimesh.util.concatenate(meshes).export(out_stl)
    return out_stl.is_file()


def _make_cad_defective_horizontal_vase(out_stl: Path) -> bool:
    """Recreate the original horizontal-ribbed vase sweep defect using build123d."""
    import build123d as bd

    with bd.BuildPart() as bp:
        bd.Cylinder(radius=34.0, height=130.0, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
        for z in (22.0, 42.0, 62.0, 82.0, 102.0):
            with bd.Locations((0, 0, z)):
                bd.Torus(major_radius=34.5, minor_radius=3.5)
    bd.export_stl(bp.part, str(out_stl))
    return out_stl.is_file()


_INTENDED_DESCRIPTIONS = {
    "valid_vertical_vase": "A decorative vase with vertical ribs",
    "defective_horizontal_vase": "A decorative vase with vertical ribs",
    "cad_twisted_ribbed_vase_valid": "A decorative vase with vertical ribs",
    "cad_defective_horizontal_vase": "A decorative vase with vertical ribs",
    "cad_xbox_controller_stand_valid": "A functional controller stand with clear supports",
    "cad_mounting_bracket_valid": "A functional mounting bracket with open mounting holes",
    "valid_vehicle": "A four-wheeled passenger vehicle",
    "defective_missing_wheel_vehicle": "A four-wheeled passenger vehicle",
    "defective_squashed_vehicle": "A four-wheeled passenger vehicle",
    "valid_creature": "A winged fantasy creature",
    "defective_missing_wing_creature": "A winged fantasy creature",
    "valid_bracket": "A functional mounting bracket with open mounting holes",
    "defective_blocked_bracket": "A functional mounting bracket with open mounting holes",
}


DATASET_CASES: list[dict[str, Any]] = [
    {"id": "valid_vertical_vase", "domain": "decorative_vessel", "has_defect": False, "expected_defect": None, "builder": lambda: _make_ribbed_vase(horizontal_defect=False)},
    {"id": "defective_horizontal_vase", "domain": "decorative_vessel", "has_defect": True, "expected_defect": "horizontal misplaced ribs", "builder": lambda: _make_ribbed_vase(horizontal_defect=True)},
    {"id": "cad_twisted_ribbed_vase_valid", "domain": "decorative_vessel", "has_defect": False, "expected_defect": None, "cad_project": "projects/demos/twisted_ribbed_vase"},
    {"id": "cad_defective_horizontal_vase", "domain": "decorative_vessel", "has_defect": True, "expected_defect": "horizontal misplaced ribs on CAD vase", "cad_fn": _make_cad_defective_horizontal_vase},
    {"id": "cad_xbox_controller_stand_valid", "domain": "functional_cad", "has_defect": False, "expected_defect": None, "cad_project": "projects/demos/xbox_controller_stand"},
    {"id": "cad_mounting_bracket_valid", "domain": "functional_cad", "has_defect": False, "expected_defect": None, "cad_project": "projects/samples/mounting_bracket"},
    {"id": "valid_vehicle", "domain": "vehicle", "has_defect": False, "expected_defect": None, "builder": lambda: _make_vehicle(missing_wheel=False, squashed=False)},
    {"id": "defective_missing_wheel_vehicle", "domain": "vehicle", "has_defect": True, "expected_defect": "missing wheel", "builder": lambda: _make_vehicle(missing_wheel=True)},
    {"id": "defective_squashed_vehicle", "domain": "vehicle", "has_defect": True, "expected_defect": "distorted proportions", "builder": lambda: _make_vehicle(squashed=True)},
    {"id": "valid_creature", "domain": "creature", "has_defect": False, "expected_defect": None, "builder": lambda: _make_winged_creature(missing_wing=False)},
    {"id": "defective_missing_wing_creature", "domain": "creature", "has_defect": True, "expected_defect": "missing wing appendage", "builder": lambda: _make_winged_creature(missing_wing=True)},
    {"id": "valid_bracket", "domain": "functional_cad", "has_defect": False, "expected_defect": None, "builder": lambda: _make_functional_bracket(blocked_hole=False)},
    {"id": "defective_blocked_bracket", "domain": "functional_cad", "has_defect": True, "expected_defect": "obstructed mounting geometry", "builder": lambda: _make_functional_bracket(blocked_hole=True)},
]


def materialize_visual_eval_dataset(output_root: Path, *, render: bool = True) -> list[dict[str, Any]]:
    """Export STL meshes and optional neutral-clay evaluation views for every benchmark case."""
    output_root.mkdir(parents=True, exist_ok=True)
    manifest: list[dict[str, Any]] = []
    for case in DATASET_CASES:
        cdir = output_root / case["id"]
        cdir.mkdir(parents=True, exist_ok=True)
        stl_path = cdir / "model.stl"
        intended = case.get("intended_description") or _INTENDED_DESCRIPTIONS.get(case["id"], case["id"])
        construction_error = None
        try:
            if "cad_project" in case:
                if not _export_repo_cad_design(case["cad_project"], stl_path):
                    raise RuntimeError(f"CAD export failed for {case['cad_project']}")
            elif "cad_fn" in case:
                if not case["cad_fn"](stl_path):
                    raise RuntimeError(f"CAD defect builder failed for {case['id']}")
            else:
                mesh = case["builder"]()
                mesh.export(stl_path)
            if not stl_path.is_file():
                raise RuntimeError(f"Dataset STL was not written for {case['id']}")
        except Exception as exc:
            construction_error = str(exc)
            manifest.append(
                {
                    "id": case["id"],
                    "domain": case["domain"],
                    "has_defect": case["has_defect"],
                    "expected_defect": case["expected_defect"],
                    "intended_description": intended,
                    "stl": str(stl_path),
                    "eval_views": None,
                    "construction_ok": False,
                    "construction_error": construction_error,
                }
            )
            continue
        prov = None
        if render:
            prov = render_evaluation_views(
                stl_path,
                cdir / "eval_views",
                revision_id=case["id"],
                image_size=(512, 512),
                detail_crops=False,
                views=("front", "side", "top", "front_three_quarter", "isometric"),
            )
        manifest.append(
            {
                "id": case["id"],
                "domain": case["domain"],
                "has_defect": case["has_defect"],
                "expected_defect": case["expected_defect"],
                "intended_description": intended,
                "stl": str(stl_path),
                "eval_views": prov,
                "construction_ok": True,
                "construction_error": None,
            }
        )
    return manifest
