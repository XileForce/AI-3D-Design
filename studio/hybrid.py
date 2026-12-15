"""Combine an exact CAD solid with a mesh without turning the mesh into a STEP solid.

The CAD source stays editable. The generative mesh stays a mesh. Booleans run
on tessellations through manifold3d. The STEP export of a hybrid design contains
only the CAD solids. The mesh result is STL.
"""

from __future__ import annotations

from pathlib import Path

import build123d as bd
import trimesh

from studio.meshops import _stats


def tessellate(shape: bd.Shape, destination: Path, *, linear: float = 0.05, angular: float = 0.2) -> trimesh.Trimesh:
    destination.parent.mkdir(parents=True, exist_ok=True)
    ok = bd.export_stl(shape, destination, tolerance=linear, angular_tolerance=angular)
    if not ok or not destination.is_file():
        raise RuntimeError(f"Could not tessellate the CAD solid to {destination}.")
    mesh = trimesh.load(destination, file_type="stl", force="mesh", process=False)
    mesh.merge_vertices(digits_vertex=5)
    mesh.update_faces(mesh.unique_faces())
    mesh.remove_unreferenced_vertices()
    return mesh


def combine(cad_mesh: trimesh.Trimesh, other: trimesh.Trimesh, operation: str) -> trimesh.Trimesh:
    if operation not in {"union", "difference", "intersection"}:
        raise ValueError("Operation must be union, difference, or intersection.")
    function = getattr(trimesh.boolean, operation)
    result = function([cad_mesh, other], engine="manifold")
    if result is None or result.is_empty:
        raise RuntimeError(f"The {operation} produced an empty mesh.")
    return result


def describe(before: trimesh.Trimesh, after: trimesh.Trimesh) -> dict:
    return {"before": _stats(before), "after": _stats(after)}
