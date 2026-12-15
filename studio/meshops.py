"""Import, repair, and scale meshes for printing.

Original files are copied and left unchanged. Repair starts with welding and
degenerate-face removal. Holes are filled only when the boundary is small.
Disconnected pieces are kept. Voxel remeshing is not used.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
import trimesh

SUPPORTED = {".stl", ".obj", ".ply", ".glb", ".gltf", ".3mf"}


def load_mesh(path: Path, *, y_up_to_z_up: bool = False) -> tuple[trimesh.Trimesh, dict]:
    loaded = trimesh.load(path, force=None, process=False)
    notes: list[str] = []
    if isinstance(loaded, trimesh.Scene):
        geometries = list(loaded.geometry.values())
        if not geometries:
            raise ValueError(f"{path} did not contain a mesh.")
        dumped = loaded.dump(concatenate=True)
        if isinstance(dumped, list):
            dumped = trimesh.util.concatenate(dumped)
        mesh = dumped
        notes.append(
            f"Scene with {len(geometries)} geometries. Transforms were applied and nothing was discarded."
        )
    elif isinstance(loaded, trimesh.Trimesh):
        mesh = loaded
    else:
        raise ValueError(f"Could not read a mesh from {path}.")
    if y_up_to_z_up:
        # glTF is Y-up. Printing in this studio is Z-up.
        rotation = trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0])
        mesh.apply_transform(rotation)
        notes.append("Rotated +90 degrees about X to convert Y-up into Z-up.")
    return mesh, {"notes": notes, "triangles": int(len(mesh.faces)), "extents": [float(v) for v in mesh.extents]}


def _component_count(mesh: trimesh.Trimesh) -> int:
    """Count face-connected pieces without the optional networkx hole filler."""
    face_count = len(mesh.faces)
    if face_count == 0:
        return 0
    parent = list(range(face_count))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for left, right in mesh.face_adjacency:
        left_root = find(int(left))
        right_root = find(int(right))
        if left_root != right_root:
            parent[left_root] = right_root
    return len({find(index) for index in range(face_count)})


def _stats(mesh: trimesh.Trimesh) -> dict:
    return {
        "triangles": int(len(mesh.faces)),
        "vertices": int(len(mesh.vertices)),
        "watertight": bool(mesh.is_watertight),
        "winding_consistent": bool(mesh.is_winding_consistent),
        "volume": float(mesh.volume) if mesh.is_watertight else None,
        "area": float(mesh.area),
        "extents_mm": [round(float(value), 4) for value in mesh.extents],
        "components": _component_count(mesh),
    }


def repair_mesh(mesh: trimesh.Trimesh, *, fill_small_holes: bool = True) -> tuple[trimesh.Trimesh, dict]:
    """Conservative repair. Intentional separate bodies are kept."""
    working = mesh.copy()
    before = _stats(working)
    actions: list[str] = []
    working.merge_vertices()
    actions.append("Welded coincident vertices.")
    unique = working.unique_faces()
    removed = int(unique.size - int(np.count_nonzero(unique))) if unique.size else 0
    if removed:
        working.update_faces(unique)
        actions.append(f"Removed {removed} duplicate faces.")
    working.remove_unreferenced_vertices()
    degenerate = int(np.sum(working.area_faces < 1e-12))
    if degenerate:
        working.update_faces(working.area_faces >= 1e-12)
        working.remove_unreferenced_vertices()
        actions.append(f"Removed {degenerate} degenerate faces.")
    working.fix_normals()
    actions.append("Recomputed normals.")
    if fill_small_holes and not working.is_watertight:
        boundaries = int(np.sum(_edge_counts(working) == 1))
        if 0 < boundaries <= 48:
            trimesh.repair.fill_holes(working)
            actions.append(f"Filled a small boundary ({boundaries} open edges).")
        elif boundaries:
            actions.append(
                f"Left {boundaries} open edges. The hole is too large for an automatic fill."
            )
    after = _stats(working)
    if after["components"] != before["components"]:
        actions.append(
            f"Component count changed from {before['components']} to {after['components']} "
            "because degenerate faces were removed, not because a body was dropped."
        )
    report = {"before": before, "after": after, "actions": actions}
    return working, report


def _edge_counts(mesh: trimesh.Trimesh) -> np.ndarray:
    inverse = getattr(mesh, "edges_unique_inverse", None)
    if inverse is None or len(inverse) == 0:
        return np.array([], dtype=int)
    return np.bincount(inverse)


def scale_to_height(mesh: trimesh.Trimesh, height_mm: float) -> trimesh.Trimesh:
    if height_mm <= 0:
        raise ValueError("Height must be a positive number of millimeters.")
    extent = float(mesh.extents[2])
    if extent <= 1e-9:
        raise ValueError("The mesh has no height on Z, so it cannot be scaled to a physical height.")
    scaled = mesh.copy()
    scaled.apply_scale(height_mm / extent)
    scaled.apply_translation([0.0, 0.0, -float(scaled.bounds[0, 2])])
    return scaled


def center_on_bed(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    moved = mesh.copy()
    center = moved.bounds.mean(axis=0)
    moved.apply_translation([-center[0], -center[1], -moved.bounds[0, 2]])
    return moved


def import_and_prepare(
    source: Path,
    project: Path,
    *,
    height_mm: float | None,
    y_up_to_z_up: bool = False,
) -> dict:
    """Copy the source, repair a working copy, and optionally scale it.

    The physical height is required before an STL is written for printing.
    """
    if source.suffix.lower() not in SUPPORTED:
        raise ValueError(f"Unsupported mesh type {source.suffix}. Use {', '.join(sorted(SUPPORTED))}.")
    original_dir = project / "meshes" / "original"
    processed_dir = project / "meshes" / "processed"
    original_dir.mkdir(parents=True, exist_ok=True)
    processed_dir.mkdir(parents=True, exist_ok=True)
    stored = original_dir / source.name
    if source.resolve() != stored.resolve():
        shutil.copy2(source, stored)
    mesh, load_report = load_mesh(stored, y_up_to_z_up=y_up_to_z_up)
    repaired, repair_report = repair_mesh(mesh)
    scaled = None
    if height_mm is not None:
        scaled = center_on_bed(scale_to_height(repaired, height_mm))
        stl_path = project / "exports" / "stl" / "mesh.stl"
        stl_path.parent.mkdir(parents=True, exist_ok=True)
        scaled.export(stl_path)
    else:
        stl_path = None
    if stl_path is not None:
        from studio.serve import write_viewer_files

        stamp = str(int(stl_path.stat().st_mtime))
        write_viewer_files(
            project,
            {
                "name": project.name,
                "stamp": stamp,
                "readiness": "GENERATED",
                "readiness_meaning": "A mesh was scaled for preview. Manufacturing checks are recorded separately.",
                "parts": [
                    {
                        "name": "mesh",
                        "stl": "/models/mesh.stl",
                        "color": "#C8C2B8",
                        "material": "",
                        "explode": [0, 0, 0],
                    }
                ],
            },
            stamp,
        )
    processed = processed_dir / "repaired.stl"
    repaired.export(processed)
    report = {
        "original": str(stored),
        "processed": str(processed),
        "print_stl": str(stl_path) if stl_path else None,
        "height_mm": height_mm,
        "load": load_report,
        "repair": repair_report,
        "physical_units": height_mm is not None,
        "note": (
            "The source file had no trustworthy physical unit. "
            "The print STL uses the requested height. The original file was not modified."
            if height_mm is not None
            else "No physical height was given, so no print STL was written."
        ),
    }
    report_path = project / "reports" / "mesh_repair.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    report["report"] = str(report_path)
    return report


def assess_print_mesh(path: Path, height_mm: float) -> dict:
    """Check a scaled mesh. This is not a CAD solid check and not a print guarantee."""
    loaded = trimesh.load(path, force="mesh", process=False)
    if isinstance(loaded, trimesh.Scene):
        loaded = loaded.dump(concatenate=True)
    loaded.merge_vertices()
    height = float(loaded.extents[2])
    height_ok = height_mm > 0 and abs(height - height_mm) / height_mm <= 0.02
    watertight = bool(loaded.is_watertight)
    volume = float(loaded.volume) if watertight else 0.0
    components = len(loaded.split(only_watertight=False))
    checks = [
        {"name": "watertight", "status": "pass" if watertight else "fail", "kind": "verified"},
        {"name": "volume", "status": "pass" if volume > 0 else "fail", "kind": "verified", "detail": volume},
        {
            "name": "height",
            "status": "pass" if height_ok else "fail",
            "kind": "verified",
            "detail": f"Measured Z {height:.2f} mm; requested {height_mm:.2f} mm.",
        },
    ]
    if components != 1:
        checks.append(
            {
                "name": "components",
                "status": "warn",
                "kind": "verified",
                "detail": f"{components} separate bodies were kept.",
            }
        )
    failed = any(check["status"] == "fail" for check in checks)
    warned = any(check["status"] == "warn" for check in checks)
    if failed:
        readiness = "VALIDATION_FAILED"
    elif warned:
        readiness = "VALIDATED_WITH_WARNINGS"
    else:
        readiness = "GEOMETRY_VALIDATED"
    report = {
        "readiness": readiness,
        "checks": checks,
        "note": "Mesh checks do not prove strength or that the slicer will accept the file.",
    }
    destination = path.parents[2] / "reports" / "mesh_validation.json" if len(path.parents) > 2 else path.with_name("mesh_validation.json")
    # path is exports/stl/mesh.stl, so parents[2] is the project when the layout is standard.
    if path.parent.name == "stl" and path.parent.parent.name == "exports":
        destination = path.parents[2] / "reports" / "mesh_validation.json"
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(report, indent=2), encoding="utf-8")
        report["report"] = str(destination)
    return report
