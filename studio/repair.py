"""Staged mesh repair. Stop at the least destructive stage that is watertight.

Outcomes map onto the manufacturing readiness states. A watertight result that
lost a large share of the surface is not published as a clean pass.
"""

from __future__ import annotations

import numpy as np
import trimesh

OUTCOMES = {
    "REPAIR_NOT_REQUIRED": "GEOMETRY_VALIDATED",
    "CONSERVATIVE_REPAIR_SUCCESS": "GEOMETRY_VALIDATED",
    "TOPOLOGICAL_REPAIR_SUCCESS": "GEOMETRY_VALIDATED",
    "RECONSTRUCTION_SUCCESS": "VALIDATED_WITH_WARNINGS",
    "REPAIR_SUCCESS_WITH_DETAIL_LOSS": "VALIDATED_WITH_WARNINGS",
    "REPAIR_FAILED": "VALIDATION_FAILED",
}


def _finite(mesh: trimesh.Trimesh) -> bool:
    return bool(np.isfinite(mesh.vertices).all()) and bool(np.isfinite(mesh.faces).all())


def _cleanup(mesh: trimesh.Trimesh) -> tuple[trimesh.Trimesh, list[str]]:
    working = mesh.copy()
    actions: list[str] = []
    if not _finite(working):
        mask = np.isfinite(working.vertices).all(axis=1)
        working.update_vertices(mask)
        actions.append("Removed vertices with non-finite coordinates.")
    working.merge_vertices(digits_vertex=5)
    actions.append("Welded vertices that occupy the same point at 0.00001 mm.")
    unique = working.unique_faces()
    removed = int(unique.size - int(np.count_nonzero(unique))) if unique.size else 0
    if removed:
        working.update_faces(unique)
        actions.append(f"Removed {removed} duplicate faces.")
    working.remove_unreferenced_vertices()
    if len(working.faces):
        degenerate = working.area_faces < 1e-12
        count = int(np.sum(degenerate))
        if count:
            working.update_faces(~degenerate)
            working.remove_unreferenced_vertices()
            actions.append(f"Removed {count} degenerate faces.")
    try:
        working.fix_normals()
        actions.append("Recomputed winding and normals.")
    except Exception as exc:
        actions.append(f"Normal repair did not run ({exc.__class__.__name__}).")
    return working, actions


def _open_perimeter(mesh: trimesh.Trimesh) -> tuple[int, float]:
    inverse = getattr(mesh, "edges_unique_inverse", None)
    if inverse is None or len(inverse) == 0 or len(mesh.edges_unique) == 0:
        return 0, 0.0
    counts = np.bincount(inverse)
    boundary = counts == 1
    if not np.any(boundary):
        return 0, 0.0
    return int(np.sum(boundary)), float(mesh.edges_unique_length[boundary].sum())


def _fill_if_justified(mesh: trimesh.Trimesh) -> tuple[trimesh.Trimesh, str]:
    """Fill openings that are small relative to the object. Check the result."""
    edges, perimeter = _open_perimeter(mesh)
    if edges == 0:
        return mesh, "No open boundary."
    diagonal = float(np.linalg.norm(mesh.extents)) or 1.0
    justified = perimeter <= max(diagonal * 0.5, 2.0) or edges <= 300
    if not justified:
        return mesh, (
            f"Left {edges} open edges, perimeter {perimeter:.1f} mm. "
            "That is too large to treat as a crack."
        )
    before = bool(mesh.is_watertight)
    candidate = mesh.copy()
    try:
        trimesh.repair.fill_holes(candidate)
    except Exception as exc:
        return mesh, f"Hole filling did not run ({exc.__class__.__name__})."
    if candidate.is_watertight and not before:
        return candidate, (
            f"Filled {edges} open edges, perimeter {perimeter:.1f} mm. "
            "The mesh is watertight afterward."
        )
    return mesh, (
        f"Hole filling ran on {edges} open edges and the mesh is still open. "
        "The attempt was not counted as a repair."
    )


def _from_manifold(mesh: trimesh.Trimesh) -> trimesh.Trimesh | None:
    import manifold3d as manifold

    vertices = np.asarray(mesh.vertices, dtype=np.float32)
    faces = np.asarray(mesh.faces, dtype=np.uint32)
    if len(faces) == 0:
        return None
    try:
        solid = manifold.Manifold(manifold.Mesh(vert_properties=vertices, tri_verts=faces))
    except Exception:
        return None
    if solid.is_empty() or solid.volume() <= 0:
        return None
    exported = solid.to_mesh()
    rebuilt = trimesh.Trimesh(
        vertices=np.asarray(exported.vert_properties)[:, :3],
        faces=np.asarray(exported.tri_verts),
        process=False,
    )
    rebuilt.merge_vertices()
    if not rebuilt.is_watertight or abs(float(rebuilt.volume)) <= 0:
        return None
    return rebuilt


def _deviation(original: trimesh.Trimesh, repaired: trimesh.Trimesh, samples: int = 400) -> dict:
    count = min(samples, max(len(original.faces), 1) * 2)
    points, _ = trimesh.sample.sample_surface(original, count)
    _closest, distance, _index = trimesh.proximity.closest_point(repaired, points)
    distance = np.asarray(distance, dtype=float)
    return {
        "samples": int(len(distance)),
        "median_mm": float(np.median(distance)) if len(distance) else None,
        "p95_mm": float(np.percentile(distance, 95)) if len(distance) else None,
        "kind": "estimated",
        "note": "Distance from samples on the original surface to the repaired surface. The hidden side is not observed.",
    }


def _acceptable(original: trimesh.Trimesh, repaired: trimesh.Trimesh) -> tuple[bool, str]:
    if not repaired.is_watertight or abs(float(repaired.volume)) <= 0:
        return False, "Result is not a solid."
    original_area = float(original.area) or 1.0
    ratio = float(repaired.area) / original_area
    if ratio < 0.35:
        return False, f"Surface area fell to {ratio:.0%} of the original."
    return True, f"Surface area is {ratio:.0%} of the original."


def repair_progressive(mesh: trimesh.Trimesh) -> tuple[trimesh.Trimesh, dict]:
    """Return the repaired mesh and a report. The input mesh is not modified."""
    original_stats = _brief(mesh)
    if mesh.is_watertight and abs(float(mesh.volume)) > 0 and _finite(mesh):
        return mesh.copy(), {
            "outcome": "REPAIR_NOT_REQUIRED",
            "readiness": OUTCOMES["REPAIR_NOT_REQUIRED"],
            "actions": ["The mesh was already a solid. It was not changed."],
            "before": original_stats,
            "after": _brief(mesh),
            "deviation": None,
        }

    working, actions = _cleanup(mesh)
    if working.is_watertight and abs(float(working.volume)) > 0:
        return _finish(mesh, working, "CONSERVATIVE_REPAIR_SUCCESS", actions)

    filled, note = _fill_if_justified(working)
    actions.append(note)
    if filled.is_watertight and abs(float(filled.volume)) > 0:
        ok, why = _acceptable(mesh, filled)
        actions.append(why)
        if ok:
            return _finish(mesh, filled, "TOPOLOGICAL_REPAIR_SUCCESS", actions)

    rebuilt = _from_manifold(filled if filled is not working else working)
    if rebuilt is None:
        actions.append("The manifold kernel did not return a watertight solid.")
    if rebuilt is not None:
        ok, why = _acceptable(mesh, rebuilt)
        actions.append("Rebuilt a solid with the manifold kernel. " + why)
        if ok:
            outcome = "RECONSTRUCTION_SUCCESS"
            ratio = float(rebuilt.area) / (float(mesh.area) or 1.0)
            if ratio < 0.75:
                outcome = "REPAIR_SUCCESS_WITH_DETAIL_LOSS"
            return _finish(mesh, rebuilt, outcome, actions)
        actions.append("The manifold solid was rejected. " + why)

    actions.append("No stage produced a solid that kept enough of the surface.")
    return working, {
        "outcome": "REPAIR_FAILED",
        "readiness": OUTCOMES["REPAIR_FAILED"],
        "actions": actions,
        "before": original_stats,
        "after": _brief(working),
        "deviation": None,
    }


def _finish(original: trimesh.Trimesh, repaired: trimesh.Trimesh, outcome: str, actions: list[str]):
    return repaired, {
        "outcome": outcome,
        "readiness": OUTCOMES[outcome],
        "actions": actions,
        "before": _brief(original),
        "after": _brief(repaired),
        "deviation": _deviation(original, repaired),
    }


def _brief(mesh: trimesh.Trimesh) -> dict:
    return {
        "triangles": int(len(mesh.faces)),
        "watertight": bool(mesh.is_watertight),
        "area": round(float(mesh.area), 3),
        "volume": round(float(mesh.volume), 3) if mesh.is_watertight else None,
        "extents_mm": [round(float(value), 3) for value in mesh.extents],
        "components": _components(mesh),
        "open_edges": _open_perimeter(mesh)[0],
    }


def _components(mesh: trimesh.Trimesh) -> int:
    count = len(mesh.faces)
    if count == 0:
        return 0
    parent = list(range(count))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for left, right in mesh.face_adjacency:
        left_root, right_root = find(int(left)), find(int(right))
        if left_root != right_root:
            parent[left_root] = right_root
    return len({find(index) for index in range(count)})
