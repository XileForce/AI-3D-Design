"""Compare a few print orientations. There is no single universal best pose."""

from __future__ import annotations

import numpy as np
import trimesh

from studio.validate import _overhang_area

CANDIDATES = {
    "as_modeled": (0.0, 0.0, 0.0),
    "roll_90": (90.0, 0.0, 0.0),
    "roll_minus_90": (-90.0, 0.0, 0.0),
    "pitch_90": (0.0, 90.0, 0.0),
    "pitch_minus_90": (0.0, -90.0, 0.0),
    "upside_down": (180.0, 0.0, 0.0),
}


def _pose(mesh: trimesh.Trimesh, rotation: tuple[float, float, float]) -> trimesh.Trimesh:
    rx, ry, rz = rotation
    transform = trimesh.transformations.euler_matrix(np.radians(rx), np.radians(ry), np.radians(rz), axes="sxyz")
    posed = mesh.copy()
    posed.apply_transform(transform)
    posed.apply_translation([0.0, 0.0, -float(posed.bounds[0, 2])])
    return posed


def _bed_contact_area(mesh: trimesh.Trimesh) -> float:
    bed = float(mesh.bounds[0, 2])
    centers = mesh.triangles_center
    normals = mesh.face_normals
    on_bed = (centers[:, 2] <= bed + 0.4) & (normals[:, 2] < -0.7)
    if not np.any(on_bed):
        return 0.0
    return float(mesh.area_faces[on_bed].sum())


def compare_orientations(mesh: trimesh.Trimesh, *, warn_degrees: float = 40.0) -> list[dict]:
    rows = []
    for name, rotation in CANDIDATES.items():
        posed = _pose(mesh, rotation)
        overhang, worst = _overhang_area(posed, warn_degrees)
        extents = [round(float(value), 2) for value in posed.extents]
        rows.append(
            {
                "name": name,
                "rotation_deg": list(rotation),
                "overhang_area_mm2": round(overhang, 1),
                "worst_overhang_deg": round(worst, 1),
                "height_mm": extents[2],
                "bed_contact_mm2": round(_bed_contact_area(posed), 1),
                "extents_mm": extents,
                "kind": "estimated",
            }
        )
    return rows


def explain(rows: list[dict]) -> str:
    least_support = min(rows, key=lambda row: (row["overhang_area_mm2"], row["height_mm"]))
    shortest = min(rows, key=lambda row: row["height_mm"])
    most_contact = max(rows, key=lambda row: row["bed_contact_mm2"])
    return (
        f"Least estimated overhang: {least_support['name']} "
        f"({least_support['overhang_area_mm2']} mm^2, height {least_support['height_mm']} mm). "
        f"Shortest: {shortest['name']} at {shortest['height_mm']} mm. "
        f"Most bed contact: {most_contact['name']} at {most_contact['bed_contact_mm2']} mm^2. "
        "These are heuristics. Pick the pose that protects the face you want to look good."
    )
