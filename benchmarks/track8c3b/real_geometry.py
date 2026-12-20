"""Extract real geometry characteristics from repository STL assets.

Objective evaluation over these features remains synthetic and is classified
REAL_GEOMETRY_SYNTHETIC_EVALUATION.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / "reports"

REPRESENTATIVE = (
    ("bracket", "projects/samples/mounting_bracket"),
    ("clip", "projects/samples/swivel_clevis"),
    ("handle", "projects/samples/grip_pull"),
    ("enclosure", "projects/samples/lidded_enclosure"),
    ("tray", "projects/samples/rounded_tray"),
    ("stand", "projects/demos/adjustable_device_stand"),
    ("organizer", "projects/demos/modular_organizer"),
    ("clamp", "projects/demos/sliding_dovetail_clamp"),
    ("vase", "projects/demos/twisted_ribbed_vase"),
    ("controller_stand", "projects/demos/xbox_controller_stand"),
)


def _stl_paths(project: Path) -> list[Path]:
    found = list(project.glob("exports/stl/*.stl"))
    if found:
        return found
    return list(project.glob("archive/**/exports/stl/*.stl"))[:3]


def extract_features(path: Path) -> dict[str, Any]:
    mesh = trimesh.load_mesh(path, force="mesh")
    extents = [float(v) for v in mesh.extents]
    volume = float(abs(mesh.volume)) if mesh.is_volume else float(mesh.convex_hull.volume)
    area = float(mesh.area)
    triangles = int(len(mesh.faces))
    zmin = float(mesh.bounds[0][2])
    contact = 0.0
    if len(mesh.faces):
        normals = mesh.face_normals
        down = normals[:, 2] < -0.85
        contact = float(mesh.area_faces[down].sum()) if hasattr(mesh, "area_faces") else 0.0
    return {
        "path": str(path.relative_to(ROOT)).replace("\\", "/"),
        "triangle_count": triangles,
        "extents_mm": extents,
        "height_mm": extents[2],
        "footprint_mm2": extents[0] * extents[1],
        "volume_mm3": volume,
        "surface_area_mm2": area,
        "surface_area_to_volume": None if volume <= 0 else area / volume,
        "bed_contact_mm2": contact,
        "contact_ratio": None if extents[0] * extents[1] <= 0 else contact / (extents[0] * extents[1]),
        "zmin": zmin,
        "watertight": bool(mesh.is_watertight),
    }


def run() -> dict[str, Any]:
    rows = []
    missing = []
    for label, rel in REPRESENTATIVE:
        project = ROOT / rel
        paths = _stl_paths(project)
        if not paths:
            missing.append({"label": label, "project": rel, "reason": "no_stl_found"})
            continue
        for path in paths[:2]:
            try:
                features = extract_features(path)
            except Exception as exc:
                missing.append({"label": label, "path": str(path), "reason": str(exc)})
                continue
            rows.append({"label": label, "evaluation_class": "REAL_GEOMETRY_SYNTHETIC_EVALUATION", **features})
    report = {
        "evaluation_class": "REAL_GEOMETRY_SYNTHETIC_EVALUATION",
        "extracted": rows,
        "missing": missing,
        "count": len(rows),
        "note": "Geometry features are measured from repository meshes. Manufacturing outcomes remain synthetic because cloud execution cannot run Bambu Studio.",
    }
    (REPORTS / "track8c3b_real_geometry.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    report = run()
    print(json.dumps({"count": report["count"], "missing": len(report["missing"])}, indent=2))
    return 0 if report["count"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
