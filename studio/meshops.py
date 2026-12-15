"""Import, repair, and scale meshes for printing.

Original files are copied and left unchanged. Physical scaling and Y-up to Z-up
orientation are applied before millimeter-based repair operations.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import trimesh
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components

SUPPORTED = {".stl", ".obj", ".ply", ".glb", ".gltf", ".3mf"}
Y_UP_FORMATS = {".glb", ".gltf"}


def _scale_digits(mesh: trimesh.Trimesh, tol_mm: float = 1e-4) -> int:
    """Choose merge_vertices digits_vertex from mesh scale without collapsing features."""
    diag = float(np.linalg.norm(mesh.extents)) if len(mesh.vertices) else 1.0
    if diag <= 1e-9:
        return 5
    # Keep welding at least 1e-5 * diagonal so normalized models and mm models behave consistently.
    step = min(tol_mm, diag * 1e-5)
    digits = int(round(-np.log10(max(step, 1e-8))))
    return max(2, min(6, digits))


def load_manufacturing_mesh(
    path: Path,
    *,
    y_up_to_z_up: bool = False,
    weld_tol: float | None = None,
) -> tuple[trimesh.Trimesh, dict[str, Any]]:
    """Load a mesh for manufacturing: apply scene transforms, strip visuals, and weld geometry."""
    loaded = trimesh.load(path, force=None, process=False)
    notes: list[str] = []
    scene_geometries = 1
    if isinstance(loaded, trimesh.Scene):
        geometries = list(loaded.geometry.values())
        scene_geometries = len(geometries)
        if not geometries:
            raise ValueError(f"{path} did not contain a mesh.")
        dumped = loaded.to_geometry()
        if isinstance(dumped, list):
            dumped = trimesh.util.concatenate(dumped)
        raw_mesh = dumped
        notes.append(
            f"Scene with {scene_geometries} geometries. Transforms were applied and visuals stripped for manufacturing."
        )
    elif isinstance(loaded, trimesh.Trimesh):
        raw_mesh = loaded
    else:
        raise ValueError(f"Could not read a mesh from {path}.")

    verts = np.asarray(raw_mesh.vertices, dtype=np.float64)
    faces = np.asarray(raw_mesh.faces, dtype=np.int64)
    if len(verts) == 0 or len(faces) == 0:
        raise ValueError(f"{path} contains no triangles.")
    if not np.isfinite(verts).all():
        raise ValueError(f"{path} contains non-finite vertex coordinates.")
    if faces.min() < 0 or faces.max() >= len(verts):
        raise ValueError(f"{path} contains out-of-range face indices.")

    # Geometry-only mesh: discard UVs, vertex normals, and material boundaries so
    # manufacturing topology reflects actual geometric connectivity.
    mesh = trimesh.Trimesh(vertices=verts.copy(), faces=faces.copy(), process=False)
    digits = _scale_digits(mesh, weld_tol) if weld_tol is not None else _scale_digits(mesh)
    verts_before = int(len(mesh.vertices))
    already_manifold = False
    if mesh.is_watertight and len(mesh.faces) > 0:
        _, edge_counts = np.unique(mesh.edges_sorted, axis=0, return_counts=True)
        already_manifold = int(np.sum(edge_counts > 2)) == 0
    if already_manifold:
        verts_after = verts_before
        notes.append("Mesh is already watertight and manifold; skipped vertex welding to preserve topology.")
    else:
        mesh.merge_vertices(digits_vertex=digits, merge_tex=True, merge_norm=True)
        verts_after = int(len(mesh.vertices))
        if verts_after != verts_before:
            notes.append(f"Welded {verts_before - verts_after} coincident vertices (digits={digits}).")

    if y_up_to_z_up:
        # glTF is Y-up. Printing in this studio is Z-up.
        rotation = trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0])
        mesh.apply_transform(rotation)
        notes.append("Rotated +90 degrees about X to convert Y-up into Z-up.")

    return mesh, {
        "notes": notes,
        "scene_geometries": scene_geometries,
        "vertices_raw": verts_before,
        "vertices_welded": verts_after,
        "weld_digits": digits,
        "triangles": int(len(mesh.faces)),
        "extents": [float(v) for v in mesh.extents],
        "source_coord_system": "y_up" if path.suffix.lower() in Y_UP_FORMATS else "z_up",
        "manufacturing_coord_system": "z_up" if (y_up_to_z_up or path.suffix.lower() not in Y_UP_FORMATS) else "y_up",
    }


def load_mesh(path: Path, *, y_up_to_z_up: bool = False) -> tuple[trimesh.Trimesh, dict[str, Any]]:
    """Backward-compatible alias for load_manufacturing_mesh."""
    return load_manufacturing_mesh(path, y_up_to_z_up=y_up_to_z_up)


def topology_components(mesh: trimesh.Trimesh) -> tuple[int, int]:
    """Return (face_connected_components, vertex_connected_components) using SciPy sparse csgraph."""
    face_count = len(mesh.faces)
    vert_count = len(mesh.vertices)
    if face_count == 0 or vert_count == 0:
        return 0, 0
    adj = mesh.face_adjacency
    if len(adj):
        fg = csr_matrix((np.ones(len(adj), dtype=np.int8), (adj[:, 0], adj[:, 1])), shape=(face_count, face_count))
        face_comp, _ = connected_components(fg, directed=False)
    else:
        face_comp = face_count
    edges = mesh.edges_unique
    if len(edges):
        vg = csr_matrix((np.ones(len(edges), dtype=np.int8), (edges[:, 0], edges[:, 1])), shape=(vert_count, vert_count))
        vert_comp, _ = connected_components(vg, directed=False)
    else:
        vert_comp = vert_count
    return int(face_comp), int(vert_comp)


def _component_count(mesh: trimesh.Trimesh) -> int:
    """Count face-connected pieces using vectorized SciPy csgraph."""
    face_comp, _ = topology_components(mesh)
    return face_comp


def _edge_counts(mesh: trimesh.Trimesh) -> np.ndarray:
    inverse = getattr(mesh, "edges_unique_inverse", None)
    if inverse is None or len(inverse) == 0:
        return np.array([], dtype=int)
    return np.bincount(inverse)


def _stats(mesh: trimesh.Trimesh, *, physical_mm: bool = True) -> dict[str, Any]:
    counts = _edge_counts(mesh)
    open_edges = int(np.sum(counts == 1)) if len(counts) else 0
    nonmanifold_edges = int(np.sum(counts > 2)) if len(counts) else 0
    face_comp, vert_comp = topology_components(mesh)
    degenerate_faces = int(np.sum(mesh.area_faces < 1e-12)) if len(mesh.faces) else 0
    extents = [round(float(value), 4) for value in mesh.extents]
    stats = {
        "triangles": int(len(mesh.faces)),
        "vertices": int(len(mesh.vertices)),
        "watertight": bool(mesh.is_watertight),
        "winding_consistent": bool(mesh.is_winding_consistent),
        "volume": float(mesh.volume) if mesh.is_watertight else None,
        "area": float(mesh.area),
        "components": face_comp,
        "vertex_components": vert_comp,
        "open_edges": open_edges,
        "nonmanifold_edges": nonmanifold_edges,
        "degenerate_faces": degenerate_faces,
        "units": "mm" if physical_mm else "source_units",
    }
    if physical_mm:
        stats["extents_mm"] = extents
    else:
        stats["extents_raw"] = extents
    return stats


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


def scale_to_height(mesh: trimesh.Trimesh, height_mm: float) -> trimesh.Trimesh:
    return scale_to_dimension(mesh, height_mm, axis="height")


def scale_to_dimension(mesh: trimesh.Trimesh, size_mm: float, *, axis: str = "height") -> trimesh.Trimesh:
    """Scale mesh uniformly so either Z height or max(X, Y) horizontal length equals size_mm."""
    if size_mm <= 0:
        raise ValueError("Target dimension must be a positive number of millimeters.")
    if axis == "length":
        extent = float(max(mesh.extents[0], mesh.extents[1]))
        if extent <= 1e-9:
            raise ValueError("The mesh has no horizontal length on X/Y, so it cannot be scaled by length.")
    else:
        extent = float(mesh.extents[2])
        if extent <= 1e-9:
            raise ValueError("The mesh has no height on Z, so it cannot be scaled to a physical height.")
    scaled = mesh.copy()
    scaled.apply_scale(size_mm / extent)
    scaled.apply_translation([0.0, 0.0, -float(scaled.bounds[0, 2])])
    return scaled


def center_on_bed(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    moved = mesh.copy()
    center = moved.bounds.mean(axis=0)
    moved.apply_translation([-center[0], -center[1], -moved.bounds[0, 2]])
    return moved


def _resolve_y_up(source: Path, requested: bool | None) -> bool:
    """Resolve whether Y-up -> Z-up rotation should be applied without double-rotating."""
    meta_path = source.parent / "source_meta.json"
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if "original_coord_system" in meta:
                return meta["original_coord_system"] == "y_up"
        except (OSError, json.JSONDecodeError):
            pass
    if requested is not None:
        return bool(requested)
    return source.suffix.lower() in Y_UP_FORMATS


def import_and_prepare(
    source: Path,
    project: Path,
    *,
    height_mm: float | None,
    y_up_to_z_up: bool | None = None,
    generation_id: str | None = None,
    allow_review_publish: bool = False,
    dimension_axis: str = "height",
    cancel_event: Any = None,
    defer_publish: bool = False,
) -> dict:
    """Copy the source into its own revision, scale to mm, repair, and publish only if it passes.

    A failed or review-required repair leaves the last published STL, report, and preview in place.
    """
    from studio.fingerprint import file_sha256, manufacturing_fingerprint
    from studio.manifest import read_manifest, update_manifest
    from studio.repair import repair_progressive
    from studio.revisions import archive_published, keep_failed_staging, keep_review_staging, new_revision_id, publish_staging
    from studio.serve import write_viewer_files

    if (project / "src" / "design.py").is_file():
        raise ValueError(
            f"Project {project.name} is a parametric CAD project (src/design.py exists). "
            "Refusing to overwrite it with a generative mesh."
        )
    if source.suffix.lower() not in SUPPORTED:
        raise ValueError(f"Unsupported mesh type {source.suffix}. Use {', '.join(sorted(SUPPORTED))}.")

    apply_y_up = _resolve_y_up(source, y_up_to_z_up)
    revision = new_revision_id(source.stem)
    generation = project / "generations" / revision
    generation.mkdir(parents=True, exist_ok=True)
    stored = generation / f"input{source.suffix.lower()}"
    if source.resolve() != stored.resolve():
        shutil.copy2(source, stored)
    source_hash = file_sha256(stored)

    raw_mesh, load_report = load_manufacturing_mesh(stored, y_up_to_z_up=apply_y_up)
    raw_extents = [float(v) for v in raw_mesh.extents]
    source_meta = {
        "original_format": stored.suffix.lower(),
        "original_coord_system": "y_up" if apply_y_up else "z_up",
        "y_up_applied": apply_y_up,
        "source_extents_raw": raw_extents,
        "requested_height_mm": height_mm,
        "source_sha256": source_hash,
        "generation_id": generation_id or (source.parent.name if source.parent.parent.name == "generations" else revision),
    }
    (generation / "source_meta.json").write_text(json.dumps(source_meta, indent=2), encoding="utf-8")

    previous = read_manifest(project)
    if height_mm is None:
        repaired, repair_report = repair_progressive(raw_mesh, physical_mm=False)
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
                requested_height_mm=None,
                generation_id=source_meta["generation_id"],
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

    # Scale to physical millimeters and seat on bed BEFORE millimeter-based repair.
    try:
        scaled_input = center_on_bed(scale_to_dimension(raw_mesh, height_mm, axis=dimension_axis))
        denom = float(max(raw_extents[0], raw_extents[1])) if dimension_axis == "length" else float(raw_extents[2])
        scale_factor = float(height_mm / denom) if denom > 1e-9 else 1.0
        source_meta["scale_factor"] = scale_factor
        source_meta["dimension_axis"] = dimension_axis
        (generation / "source_meta.json").write_text(json.dumps(source_meta, indent=2), encoding="utf-8")
    except ValueError as exc:
        failed = project / "archive" / "failed" / revision
        failed.mkdir(parents=True, exist_ok=True)
        (failed / "summary.txt").write_text(str(exc) + "\n", encoding="utf-8")
        update_manifest(
            project,
            _mesh_manifest_fields(
                project,
                previous,
                revision=revision,
                readiness="VALIDATION_FAILED",
                meaning_text=str(exc),
                published=False,
                repair_outcome="REPAIR_FAILED",
                requested_height_mm=height_mm,
                generation_id=source_meta["generation_id"],
            ),
        )
        return {
            "original": str(stored),
            "processed": None,
            "print_stl": None,
            "height_mm": height_mm,
            "load": load_report,
            "repair": {"outcome": "REPAIR_FAILED", "actions": [str(exc)]},
            "physical_units": False,
            "published": False,
            "assessment": None,
            "note": str(exc) + " The last published print file was left unchanged.",
            "report": str(failed / "summary.txt"),
        }

    repaired, repair_report = repair_progressive(scaled_input, physical_mm=True)
    # Re-seat after repair in case reconstruction shifted bounds slightly.
    seated = center_on_bed(repaired)
    measured_dim = float(max(seated.extents[0], seated.extents[1])) if dimension_axis == "length" else float(seated.extents[2])
    if abs(measured_dim - height_mm) > max(0.25, height_mm * 0.005):
        seated = center_on_bed(scale_to_dimension(seated, height_mm, axis=dimension_axis))

    staging = project / ".cache" / "staging" / revision
    if staging.exists():
        shutil.rmtree(staging)
    (staging / "exports" / "stl").mkdir(parents=True, exist_ok=True)
    (staging / "reports").mkdir(parents=True, exist_ok=True)
    (staging / "previews").mkdir(parents=True, exist_ok=True)
    export_path = staging / "exports" / "stl" / "mesh.stl"
    seated, separated_groups = _separate_coincident_manifold_vertices(seated, eps_mm=0.002)
    if separated_groups:
        repair_report.setdefault("actions", []).append(
            f"Separated {separated_groups} coincident manifold vertex group(s) by 0.002 mm for STL export."
        )
    seated.export(export_path)

    # Validate the actual serialized STL artifact, not merely the in-memory mesh.
    assessment = assess_print_mesh(export_path, requested_height_mm=height_mm, dimension_axis=dimension_axis)
    assessment["revision"] = revision
    design_fidelity_status = repair_report.get("design_fidelity_status", "FIDELITY_NOT_ASSESSED")
    assessment["design_fidelity_status"] = design_fidelity_status
    candidate_dims = {
        "x": round(float(assessment["stats"]["extents_mm"][0]), 2),
        "y": round(float(assessment["stats"]["extents_mm"][1]), 2),
        "z": round(float(assessment["stats"]["extents_mm"][2]), 2),
        "actual_height_mm": round(float(assessment["stats"]["extents_mm"][2]), 2),
        "requested_size_mm": height_mm,
        "dimension_axis": dimension_axis,
        "height": round(float(assessment["stats"]["extents_mm"][2]), 2),
    }
    record = {
        "original": str(stored),
        "height_mm": height_mm,
        "source_meta": source_meta,
        "load": load_report,
        "repair": repair_report,
        "y_up_converted": apply_y_up,
        "assessment": assessment,
    }
    (staging / "reports" / "mesh_repair.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    val_report_path = staging / "reports" / "mesh_validation.json"
    val_report_path.write_text(json.dumps(assessment, indent=2), encoding="utf-8")
    val_checksum = file_sha256(val_report_path)
    from studio.preview import render_mesh_contact_sheet

    render_mesh_contact_sheet(export_path, staging / "previews", project.name)
    write_viewer_files(
        staging,
        {
            "name": project.name,
            "stamp": revision,
            "readiness": assessment["readiness"],
            "readiness_meaning": assessment["readiness_meaning"],
            "design_fidelity_status": design_fidelity_status,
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
    mfg_ok = assessment["readiness"] in {"GEOMETRY_VALIDATED", "VALIDATED_WITH_WARNINGS"}
    fidelity_ok = design_fidelity_status not in {"UNACCEPTABLE_RECONSTRUCTION", "FIDELITY_NOT_ASSESSED"}
    needs_review = design_fidelity_status == "REVIEW_REQUIRED" and not allow_review_publish
    publishable = mfg_ok and fidelity_ok and not needs_review

    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Generation cancelled before publication.")

    if publishable:
        stl_checksum = file_sha256(export_path)
        manifest_fields = _mesh_manifest_fields(
            project,
            previous,
            revision=revision,
            readiness=assessment["readiness"],
            meaning_text=assessment["readiness_meaning"],
            published=True,
            repair_outcome=repair_report.get("outcome"),
            design_fidelity_status=design_fidelity_status,
            artifact="exports/stl/mesh.stl",
            checksum=stl_checksum,
            validation_checksum=val_checksum,
            input_relative=stored.relative_to(project).as_posix(),
            input_hash=source_hash,
            requested_height_mm=height_mm,
            dimension_axis=dimension_axis,
            candidate_dims=candidate_dims,
            generation_id=source_meta["generation_id"],
            mfg_fp=manufacturing_fingerprint(),
        )
        if defer_publish:
            return {
                "original": str(stored),
                "processed": None,
                "print_stl": str(export_path),
                "height_mm": height_mm,
                "load": load_report,
                "repair": repair_report,
                "design_fidelity_status": design_fidelity_status,
                "physical_units": True,
                "published": False,
                "staged": True,
                "staging_dir": str(staging),
                "staging_revision": revision,
                "stl_sha256": stl_checksum,
                "manifest_fields": manifest_fields,
                "review_required": False,
                "assessment": assessment,
                "note": "Geometry is staged. Publication waits until visual review selects a result.",
                "report": str(staging / "reports" / "mesh_repair.json"),
            }
        publish_staging(staging, project, manifest_updates=manifest_fields, commit_gate=cancel_event)
        published = project / "exports" / "stl" / "mesh.stl"
        processed = project / "meshes" / "processed" / "repaired.stl"
        processed.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(published, processed)
        archive_published(
            project,
            revision,
            summary=f"Published generative mesh at {height_mm} mm. Readiness {assessment['readiness']} ({design_fidelity_status}).",
            manifest_snapshot=manifest_fields,
        )
        return {
            "original": str(stored),
            "processed": str(processed),
            "print_stl": str(published),
            "height_mm": height_mm,
            "load": load_report,
            "repair": repair_report,
            "design_fidelity_status": design_fidelity_status,
            "physical_units": True,
            "published": True,
            "review_required": False,
            "assessment": assessment,
            "note": "The print file uses the requested height. The original file was not modified.",
            "report": str(project / "reports" / "mesh_repair.json"),
        }

    if mfg_ok and needs_review:
        review_dir = keep_review_staging(
            staging,
            project,
            revision,
            f"Candidate requires fidelity review ({repair_report.get('outcome')}, {design_fidelity_status}).",
        )
        update_manifest(
            project,
            _mesh_manifest_fields(
                project,
                previous,
                revision=revision,
                readiness="GENERATED",
                meaning_text="Candidate is watertight but requires fidelity review before publishing.",
                published=False,
                repair_outcome=repair_report.get("outcome"),
                design_fidelity_status=design_fidelity_status,
                requested_height_mm=height_mm,
                candidate_dims=candidate_dims,
                generation_id=source_meta["generation_id"],
                review_revision=revision,
            ),
        )
        return {
            "original": str(stored),
            "processed": None,
            "print_stl": None,
            "review_stl": str(review_dir / "exports" / "stl" / "mesh.stl"),
            "review_preview": str(review_dir / "previews" / "contact_sheet.png"),
            "height_mm": height_mm,
            "load": load_report,
            "repair": repair_report,
            "design_fidelity_status": design_fidelity_status,
            "physical_units": True,
            "published": False,
            "review_required": True,
            "assessment": assessment,
            "note": "Repair caused noticeable detail loss. Preserved under archive/review for explicit review; last published file unchanged.",
            "report": str(review_dir / "reports" / "mesh_repair.json"),
        }

    keep_failed_staging(
        staging,
        project,
        revision,
        f"Mesh was not published ({repair_report.get('outcome')}, {assessment['readiness']}, {design_fidelity_status}).",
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
            design_fidelity_status=design_fidelity_status,
            requested_height_mm=height_mm,
            candidate_dims=candidate_dims,
            generation_id=source_meta["generation_id"],
        ),
    )
    return {
        "original": str(stored),
        "processed": None,
        "print_stl": None,
        "height_mm": height_mm,
        "load": load_report,
        "repair": repair_report,
        "design_fidelity_status": design_fidelity_status,
        "physical_units": True,
        "published": False,
        "review_required": False,
        "assessment": assessment,
        "note": "Validation or fidelity did not pass. The last published print file was left unchanged.",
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
    design_fidelity_status: str = "FIDELITY_NOT_ASSESSED",
    artifact: str | None = None,
    checksum: str | None = None,
    validation_checksum: str | None = None,
    input_relative: str | None = None,
    input_hash: str | None = None,
    requested_height_mm: float | None = None,
    dimension_axis: str = "height",
    candidate_dims: dict | None = None,
    generation_id: str | None = None,
    mfg_fp: str | None = None,
    review_revision: str | None = None,
) -> dict:
    fields = {
        "project_type": previous.get("project_type") or "mesh",
        "name": project.name,
        "latest_readiness": readiness,
        "latest_readiness_meaning": meaning_text,
        "latest_revision": revision,
        "latest_generation_id": generation_id or previous.get("latest_generation_id"),
        "repair_outcome": repair_outcome,
        "latest_design_fidelity_status": design_fidelity_status,
        "backend": previous.get("backend") or "mesh",
        "requested_dimensions_mm": {dimension_axis: requested_height_mm} if requested_height_mm else None,
        "dimension_axis": dimension_axis,
        "candidate_dimensions_mm": candidate_dims,
        "review_revision": review_revision,
    }
    if published:
        fields.update(
            {
                "published_readiness": readiness,
                "published_revision": revision,
                "published_generation_id": generation_id or previous.get("published_generation_id"),
                "published_dimensions_mm": candidate_dims,
                "physical_dimensions_mm": candidate_dims,
                "design_fidelity_status": design_fidelity_status,
                "manufacturing_artifact": artifact,
                "manufacturing_checksum": checksum,
                "validation_checksum": validation_checksum,
                "published_input": input_relative,
                "published_input_fingerprint": input_hash,
                "published_manufacturing_fingerprint": mfg_fp,
                "validation": "reports/mesh_validation.json",
                "failed_revision": None,
                "review_revision": None,
            }
        )
    else:
        fields.update(
            {
                "published_readiness": previous.get("published_readiness"),
                "published_revision": previous.get("published_revision"),
                "published_generation_id": previous.get("published_generation_id"),
                "published_dimensions_mm": previous.get("published_dimensions_mm"),
                "physical_dimensions_mm": previous.get("published_dimensions_mm") or previous.get("physical_dimensions_mm"),
                "design_fidelity_status": previous.get("design_fidelity_status"),
                "manufacturing_artifact": previous.get("manufacturing_artifact"),
                "manufacturing_checksum": previous.get("manufacturing_checksum"),
                "validation_checksum": previous.get("validation_checksum"),
                "published_input": previous.get("published_input"),
                "published_input_fingerprint": previous.get("published_input_fingerprint"),
                "published_manufacturing_fingerprint": previous.get("published_manufacturing_fingerprint"),
                "failed_revision": None if review_revision else revision,
            }
        )
    return fields


def validate_mesh(
    mesh: trimesh.Trimesh,
    *,
    requested_height_mm: float | None,
    nozzle_mm: float | None = None,
    dimension_axis: str = "height",
) -> dict:
    """Manufacturing checks for a mesh. Estimated checks are labeled as estimates."""
    from studio.readiness import classify_checks, meaning
    from studio.specs import fit_on_h2d, h2d

    if nozzle_mm is None:
        nozzle_mm = float(h2d()["toolhead"]["included_nozzle_diameter_mm"])

    stats = _stats(mesh, physical_mm=True)
    vertices = np.asarray(mesh.vertices)
    faces = np.asarray(mesh.faces)
    finite = bool(len(vertices)) and bool(np.isfinite(vertices).all())
    valid_indices = bool(len(faces)) and int(faces.min()) >= 0 and int(faces.max()) < len(vertices)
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
            "name": "valid_indices",
            "status": "pass" if valid_indices else "fail",
            "kind": "verified",
            "critical": True,
            "detail": "All face indices are in range." if valid_indices else "Out-of-range face index detected.",
        },
        {
            "name": "watertight",
            "status": "pass" if stats["watertight"] else "fail",
            "kind": "verified",
            "critical": True,
            "detail": "The mesh is closed." if stats["watertight"] else f"The mesh has {stats['open_edges']} open edges.",
        },
        {
            "name": "non_manifold_edges",
            "status": "pass" if stats["nonmanifold_edges"] == 0 else "fail",
            "kind": "verified",
            "critical": True,
            "detail": (
                "Zero non-manifold edges."
                if stats["nonmanifold_edges"] == 0
                else f"Detected {stats['nonmanifold_edges']} non-manifold edges."
            ),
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
                f"Enclosed volume is {stats['volume']:.2f} mm^3."
                if stats["watertight"] and stats["volume"] is not None
                else "Volume is omitted or non-positive because the mesh is open or inverted."
            ),
        },
        {
            "name": "components",
            "status": "pass" if stats["components"] == 1 else "warn",
            "kind": "verified",
            "critical": False,
            "detail": (
                f"{stats['components']} face-connected component(s), "
                f"{stats['vertex_components']} vertex-connected shell(s)."
            ),
        },
    ]
    if requested_height_mm is not None:
        tolerance = max(0.5, requested_height_mm * 0.02)
        measured = float(max(stats["extents_mm"][0], stats["extents_mm"][1])) if dimension_axis == "length" else height
        label = "length" if dimension_axis == "length" else "height"
        checks.append(
            {
                "name": "requested_height" if dimension_axis != "length" else "requested_length",
                "status": "pass" if abs(measured - requested_height_mm) <= tolerance else "fail",
                "kind": "verified",
                "critical": True,
                "detail": f"Measured {label} {measured:.2f} mm, requested {requested_height_mm:.2f} mm.",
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

    # Manufacturing estimates on watertight meshes: bed contact, overhangs, localized thin features.
    if stats["watertight"] and len(faces) > 0:
        z_min = float(mesh.bounds[0, 2])
        tri_z_max = vertices[faces][:, :, 2].max(axis=1)
        bed_area = float(mesh.area_faces[tri_z_max <= z_min + 0.4].sum())
        checks.append(
            {
                "name": "bed_contact",
                "status": "pass" if bed_area >= 4.0 else "warn",
                "kind": "estimated",
                "critical": False,
                "detail": f"Estimated build-plate contact area is {bed_area:.1f} mm^2 (within 0.4 mm of Z_min).",
            }
        )
        normals = mesh.face_normals
        # Overhang: downward-facing faces > 45 deg from horizontal (nz < -cos(45deg) ~ -0.707) excluding flat bed contact.
        overhang_mask = (normals[:, 2] < -0.7071) & (tri_z_max > z_min + 0.4)
        overhang_area = float(mesh.area_faces[overhang_mask].sum())
        total_area = float(mesh.area) or 1.0
        overhang_pct = 100.0 * overhang_area / total_area
        checks.append(
            {
                "name": "overhangs",
                "status": "pass" if overhang_pct < 15.0 else "warn",
                "kind": "estimated",
                "critical": False,
                "detail": (
                    f"Estimated overhang area (>45 deg): {overhang_area:.1f} mm^2 ({overhang_pct:.1f}% of surface). "
                    "Supports may be needed."
                ),
            }
        )
        # Localized thin-feature estimate via inward ray-casting from sampled surface points.
        min_wall_target = nozzle_mm * 2.0
        try:
            rng = np.random.default_rng(42)
            sample_n = min(300, max(len(faces), 1))
            pts, face_idx = trimesh.sample.sample_surface(mesh, sample_n, seed=rng)
            inward = -mesh.face_normals[face_idx]
            origins = pts + inward * 0.02
            locs, ray_idx, _ = mesh.ray.intersects_location(origins, inward, multiple_hits=False)
            if len(locs):
                dists = np.linalg.norm(locs - origins[ray_idx], axis=1) + 0.02
                p5_thick = float(np.percentile(dists, 5))
                med_thick = float(np.median(dists))
                thin_status = "pass" if p5_thick >= min_wall_target else "warn"
                checks.append(
                    {
                        "name": "localized_thin_features",
                        "status": thin_status,
                        "kind": "estimated",
                        "critical": False,
                        "detail": (
                            f"Sampled thickness p5={p5_thick:.2f} mm, median={med_thick:.2f} mm "
                            f"(target >= {min_wall_target:.2f} mm for {nozzle_mm:.1f} mm nozzle)."
                        ),
                    }
                )
            else:
                checks.append(
                    {
                        "name": "localized_thin_features",
                        "status": "warn",
                        "kind": "skipped",
                        "critical": False,
                        "detail": "Ray-cast thickness probe returned no opposite-wall hits.",
                    }
                )
        except Exception as exc:
            checks.append(
                {
                    "name": "localized_thin_features",
                    "status": "warn",
                    "kind": "skipped",
                    "critical": False,
                    "detail": f"Thickness probe skipped ({exc.__class__.__name__}).",
                }
            )

    readiness = classify_checks(checks)
    return {
        "readiness": readiness,
        "readiness_meaning": meaning(readiness),
        "checks": checks,
        "stats": stats,
        "assumptions": [
            "Mechanical strength and layer adhesion depend on filament, infill, and print orientation.",
            "Real printed fit depends on H2D thermal shrinkage and nozzle calibration.",
        ],
        "note": "Mesh checks do not prove strength, fit, or that a slicer will accept the file.",
    }


def _separate_coincident_manifold_vertices(
    mesh: trimesh.Trimesh,
    eps_mm: float = 0.002,
) -> tuple[trimesh.Trimesh, int]:
    """Slightly separate distinct coincident vertices on manifold meshes before STL export."""
    if not mesh.is_watertight or len(mesh.vertices) == 0 or len(mesh.faces) == 0:
        return mesh, 0
    digits = _scale_digits(mesh, 1e-4)
    quantized = np.round(mesh.vertices, digits)
    _, inv, counts = np.unique(quantized, axis=0, return_inverse=True, return_counts=True)
    dup_groups = np.where(counts > 1)[0]
    if len(dup_groups) == 0 or len(dup_groups) > 500:
        return mesh, 0
    verts = np.asarray(mesh.vertices, dtype=np.float64).copy()
    vnorm = np.asarray(mesh.vertex_normals, dtype=np.float64)
    for g in dup_groups:
        idxs = np.where(inv == g)[0]
        for k, vi in enumerate(idxs[1:], 1):
            n = vnorm[vi]
            nl = float(np.linalg.norm(n))
            direction = (-n / nl) if nl > 1e-8 else np.array([1.0, 0.0, 0.0], dtype=np.float64)
            verts[vi] = verts[vi] + direction * (eps_mm * k)
    return trimesh.Trimesh(vertices=verts, faces=mesh.faces.copy(), process=False), int(len(dup_groups))


def assess_print_mesh(
    path: Path,
    requested_height_mm: float | None = None,
    *,
    dimension_axis: str = "height",
    **kwargs,
) -> dict:
    """Read a serialized manufacturing mesh through the canonical loader and validate it."""
    if requested_height_mm is None and "height_mm" in kwargs:
        requested_height_mm = kwargs["height_mm"]
    loaded, _ = load_manufacturing_mesh(path, y_up_to_z_up=False)
    return validate_mesh(loaded, requested_height_mm=requested_height_mm, dimension_axis=dimension_axis)
