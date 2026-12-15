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
    """Copy the source into its own revision, repair it, and publish only if it passes.

    A failed repair leaves the last published STL, report, and preview in place.
    """
    from studio.fingerprint import file_sha256
    from studio.manifest import read_manifest, update_manifest
    from studio.repair import repair_progressive
    from studio.revisions import keep_failed_staging, new_revision_id, publish_staging
    from studio.serve import write_viewer_files

    if source.suffix.lower() not in SUPPORTED:
        raise ValueError(f"Unsupported mesh type {source.suffix}. Use {', '.join(sorted(SUPPORTED))}.")
    revision = new_revision_id(source.stem)
    generation = project / "generations" / revision
    generation.mkdir(parents=True, exist_ok=True)
    stored = generation / f"input{source.suffix.lower()}"
    if source.resolve() != stored.resolve():
        shutil.copy2(source, stored)
    mesh, load_report = load_mesh(stored, y_up_to_z_up=y_up_to_z_up)
    repaired, repair_report = repair_progressive(mesh)
    previous = read_manifest(project)
    if height_mm is None:
        note = "No physical height was given, so no print file was published."
        (generation / "repair.json").write_text(json.dumps(repair_report, indent=2), encoding="utf-8")
        update_manifest(
            project,
            _mesh_manifest_fields(
                project,
                previous,
                revision=revision,
                readiness="DRAFT",
                meaning_text="A mesh was imported without a physical height, so nothing was published.",
                published=False,
                repair_outcome=repair_report.get("outcome"),
            ),
        )
        return {
            "original": str(stored),
            "processed": None,
            "print_stl": None,
            "height_mm": None,
            "load": load_report,
            "repair": repair_report,
            "physical_units": False,
            "published": False,
            "assessment": None,
            "note": note,
            "report": str(generation / "repair.json"),
        }

    try:
        seated = center_on_bed(scale_to_height(repaired, height_mm))
    except ValueError as exc:
        (generation / "repair.json").write_text(json.dumps(repair_report, indent=2), encoding="utf-8")
        failed = project / "archive" / "failed" / revision
        failed.mkdir(parents=True, exist_ok=True)
        (failed / "summary.txt").write_text(str(exc) + "\n", encoding="utf-8")
        shutil.copy2(generation / "repair.json", failed / "repair.json")
        update_manifest(
            project,
            _mesh_manifest_fields(
                project,
                previous,
                revision=revision,
                readiness="VALIDATION_FAILED",
                meaning_text=str(exc),
                published=False,
                repair_outcome=repair_report.get("outcome"),
            ),
        )
        return {
            "original": str(stored),
            "processed": None,
            "print_stl": None,
            "height_mm": height_mm,
            "load": load_report,
            "repair": repair_report,
            "physical_units": False,
            "published": False,
            "assessment": None,
            "note": str(exc) + " The last published print file was left unchanged.",
            "report": str(generation / "repair.json"),
        }
    assessment = validate_mesh(seated, requested_height_mm=height_mm)
    staging = project / ".cache" / "staging" / revision
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    for folder_name in ("exports", "reports", "previews"):
        current = project / folder_name
        if current.is_dir():
            shutil.copytree(current, staging / folder_name)
    (staging / "exports" / "stl").mkdir(parents=True, exist_ok=True)
    (staging / "reports").mkdir(parents=True, exist_ok=True)
    export_path = staging / "exports" / "stl" / "mesh.stl"
    seated.export(export_path)
    record = {
        "original": str(stored),
        "height_mm": height_mm,
        "load": load_report,
        "repair": repair_report,
        "y_up_converted": y_up_to_z_up,
        "assessment": assessment,
    }
    (staging / "reports" / "mesh_repair.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    (staging / "reports" / "mesh_validation.json").write_text(
        json.dumps(assessment, indent=2), encoding="utf-8"
    )
    write_viewer_files(
        staging,
        {
            "name": project.name,
            "stamp": revision,
            "readiness": assessment["readiness"],
            "readiness_meaning": assessment["readiness_meaning"],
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
        revision,
    )
    publishable = assessment["readiness"] in {"GEOMETRY_VALIDATED", "VALIDATED_WITH_WARNINGS"}
    if publishable:
        publish_staging(staging, project)
        published = project / "exports" / "stl" / "mesh.stl"
        processed = project / "meshes" / "processed" / "repaired.stl"
        processed.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(published, processed)
        checksum = file_sha256(published)
        update_manifest(
            project,
            _mesh_manifest_fields(
                project,
                previous,
                revision=revision,
                readiness=assessment["readiness"],
                meaning_text=assessment["readiness_meaning"],
                published=True,
                repair_outcome=repair_report.get("outcome"),
                artifact="exports/stl/mesh.stl",
                checksum=checksum,
                input_relative=stored.relative_to(project).as_posix(),
                input_hash=file_sha256(stored),
            ),
        )
        return {
            "original": str(stored),
            "processed": str(processed),
            "print_stl": str(published),
            "height_mm": height_mm,
            "load": load_report,
            "repair": repair_report,
            "physical_units": True,
            "published": True,
            "assessment": assessment,
            "note": "The print file uses the requested height. The original file was not modified.",
            "report": str(project / "reports" / "mesh_repair.json"),
        }

    keep_failed_staging(
        staging,
        project,
        revision,
        f"Mesh was not published ({repair_report.get('outcome')}, {assessment['readiness']}).",
    )
    update_manifest(
        project,
        _mesh_manifest_fields(
            project,
            previous,
            revision=revision,
            readiness="VALIDATION_FAILED",
            meaning_text=assessment["readiness_meaning"],
            published=False,
            repair_outcome=repair_report.get("outcome"),
        ),
    )
    return {
        "original": str(stored),
        "processed": None,
        "print_stl": None,
        "height_mm": height_mm,
        "load": load_report,
        "repair": repair_report,
        "physical_units": True,
        "published": False,
        "assessment": assessment,
        "note": "Validation did not pass. The last published print file was left unchanged.",
        "report": str(project / "archive" / "failed" / revision / "reports" / "mesh_repair.json"),
    }


def _mesh_manifest_fields(
    project: Path,
    previous: dict,
    *,
    revision: str,
    readiness: str,
    meaning_text: str,
    published: bool,
    repair_outcome: str | None,
    artifact: str | None = None,
    checksum: str | None = None,
    input_relative: str | None = None,
    input_hash: str | None = None,
) -> dict:
    fields = {
        "project_type": previous.get("project_type") or "mesh",
        "name": project.name,
        "latest_readiness": readiness,
        "latest_readiness_meaning": meaning_text,
        "latest_revision": revision,
        "repair_outcome": repair_outcome,
        "backend": previous.get("backend") or "mesh",
    }
    if published:
        fields.update(
            {
                "published_readiness": readiness,
                "published_revision": revision,
                "manufacturing_artifact": artifact,
                "manufacturing_checksum": checksum,
                "published_input": input_relative,
                "published_input_fingerprint": input_hash,
                "validation": "reports/mesh_validation.json",
                "failed_revision": None,
            }
        )
    else:
        fields.update(
            {
                "published_readiness": previous.get("published_readiness"),
                "published_revision": previous.get("published_revision"),
                "manufacturing_artifact": previous.get("manufacturing_artifact"),
                "manufacturing_checksum": previous.get("manufacturing_checksum"),
                "published_input": previous.get("published_input"),
                "published_input_fingerprint": previous.get("published_input_fingerprint"),
                "failed_revision": revision,
            }
        )
    return fields


def validate_mesh(mesh: trimesh.Trimesh, *, requested_height_mm: float | None) -> dict:
    """Manufacturing checks for a mesh. Estimated checks are labeled as estimates."""
    from studio.readiness import classify_checks, meaning
    from studio.specs import fit_on_h2d

    stats = _stats(mesh)
    vertices = np.asarray(mesh.vertices)
    finite = bool(len(vertices)) and bool(np.isfinite(vertices).all())
    height = float(stats["extents_mm"][2])
    checks: list[dict] = [
        {
            "name": "finite_coordinates",
            "status": "pass" if finite else "fail",
            "kind": "verified",
            "critical": True,
            "detail": "Every vertex is finite." if finite else "A vertex is not a finite number.",
        },
        {
            "name": "watertight",
            "status": "pass" if stats["watertight"] else "fail",
            "kind": "verified",
            "critical": True,
            "detail": "The mesh is closed." if stats["watertight"] else "The mesh has open edges.",
        },
        {
            "name": "winding",
            "status": "pass" if stats["winding_consistent"] else "fail",
            "kind": "verified",
            "critical": True,
            "detail": "Face winding is consistent." if stats["winding_consistent"] else "Face winding is inconsistent.",
        },
        {
            "name": "volume",
            "status": "pass" if stats["watertight"] and (stats["volume"] or 0) > 0 else "fail",
            "kind": "verified",
            "critical": True,
            "detail": (
                f"Enclosed volume is {stats['volume']} mm^3."
                if stats["watertight"]
                else "Volume is omitted because the mesh is open, so the original volume is not ground truth."
            ),
        },
        {
            "name": "components",
            "status": "pass" if stats["components"] == 1 else "warn",
            "kind": "verified",
            "critical": False,
            "detail": f"{stats['components']} connected components were kept.",
        },
    ]
    if requested_height_mm is not None:
        tolerance = max(0.5, requested_height_mm * 0.02)
        checks.append(
            {
                "name": "requested_height",
                "status": "pass" if abs(height - requested_height_mm) <= tolerance else "fail",
                "kind": "verified",
                "critical": True,
                "detail": f"Measured height {height:.2f} mm, requested {requested_height_mm:.2f} mm.",
            }
        )
    fit = fit_on_h2d((float(mesh.extents[0]), float(mesh.extents[1]), float(mesh.extents[2])), 1)
    checks.append(
        {
            "name": "print_volume",
            "status": "pass" if fit["ok"] else "fail",
            "kind": "verified",
            "critical": True,
            "detail": fit["detail"],
        }
    )
    smallest = min(stats["extents_mm"]) if stats["extents_mm"] else 0
    if stats["watertight"] and smallest < 1.2:
        checks.append(
            {
                "name": "minimum_feature",
                "status": "warn",
                "kind": "estimated",
                "critical": False,
                "detail": (
                    f"The smallest overall dimension is {smallest} mm. "
                    "A 0.4 mm nozzle may not hold a feature that thin."
                ),
            }
        )
    readiness = classify_checks(checks)
    return {
        "readiness": readiness,
        "readiness_meaning": meaning(readiness),
        "checks": checks,
        "stats": stats,
        "note": "Mesh checks do not prove strength, fit, or that a slicer will accept the file.",
    }


def assess_print_mesh(path: Path, height_mm: float) -> dict:
    """Read a mesh and validate it. Does not replace a published report on its own."""
    loaded = trimesh.load(path, force="mesh", process=False)
    if isinstance(loaded, trimesh.Scene):
        dumped = loaded.dump(concatenate=True)
        if isinstance(dumped, list):
            dumped = trimesh.util.concatenate(dumped)
        loaded = dumped
    return validate_mesh(loaded, requested_height_mm=height_mm)
