"""Staged mesh repair. Stop at the least destructive stage that is watertight.

Outcomes map onto the manufacturing readiness states. A watertight result that
lost a large share of the surface or failed fidelity checks is not published as a clean pass.
"""

from __future__ import annotations

import numpy as np
import trimesh
from scipy import ndimage
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components

OUTCOMES = {
    "REPAIR_NOT_REQUIRED": "GEOMETRY_VALIDATED",
    "CONSERVATIVE_REPAIR_SUCCESS": "GEOMETRY_VALIDATED",
    "TOPOLOGICAL_REPAIR_SUCCESS": "GEOMETRY_VALIDATED",
    "RECONSTRUCTION_SUCCESS": "VALIDATED_WITH_WARNINGS",
    "REPAIR_SUCCESS_WITH_DETAIL_LOSS": "VALIDATED_WITH_WARNINGS",
    "REPAIR_FAILED": "VALIDATION_FAILED",
}

FIDELITY_STATES = {
    "NO_MEANINGFUL_DAMAGE",
    "MINOR_ACCEPTABLE_CHANGES",
    "REVIEW_REQUIRED",
    "UNACCEPTABLE_RECONSTRUCTION",
    "FIDELITY_NOT_ASSESSED",
}


def _finite(mesh: trimesh.Trimesh) -> bool:
    return (
        len(mesh.vertices) > 0
        and len(mesh.faces) > 0
        and bool(np.isfinite(mesh.vertices).all())
        and bool(np.isfinite(mesh.faces).all())
    )


def _edge_counts(mesh: trimesh.Trimesh) -> np.ndarray:
    inverse = getattr(mesh, "edges_unique_inverse", None)
    if inverse is None or len(inverse) == 0:
        return np.array([], dtype=int)
    return np.bincount(inverse)


def _open_perimeter(mesh: trimesh.Trimesh) -> tuple[int, float]:
    counts = _edge_counts(mesh)
    if len(counts) == 0:
        return 0, 0.0
    boundary = counts == 1
    if not np.any(boundary):
        return 0, 0.0
    return int(np.sum(boundary)), float(mesh.edges_unique_length[boundary].sum())


def analyze_boundary_loops(mesh: trimesh.Trimesh) -> list[dict]:
    """Extract individual open boundary loops with edge count, perimeter, and diameter."""
    counts = _edge_counts(mesh)
    if len(counts) == 0:
        return []
    boundary_mask = counts == 1
    if not np.any(boundary_mask):
        return []
    b_edges = mesh.edges_unique[boundary_mask]
    b_lengths = mesh.edges_unique_length[boundary_mask]
    n_verts = len(mesh.vertices)
    graph = csr_matrix(
        (np.ones(len(b_edges), dtype=np.int8), (b_edges[:, 0], b_edges[:, 1])),
        shape=(n_verts, n_verts),
    )
    _, labels = connected_components(graph, directed=False)
    edge_comp = labels[b_edges[:, 0]]
    unique_comps = np.unique(edge_comp)
    loops: list[dict] = []
    for cid in unique_comps:
        mask = edge_comp == cid
        e_indices = b_edges[mask]
        v_indices = np.unique(e_indices.ravel())
        pts = mesh.vertices[v_indices]
        diameter = float(np.linalg.norm(pts.max(axis=0) - pts.min(axis=0))) if len(pts) else 0.0
        loops.append(
            {
                "edges": int(np.sum(mask)),
                "perimeter": round(float(b_lengths[mask].sum()), 4),
                "diameter": round(diameter, 4),
            }
        )
    loops.sort(key=lambda item: item["perimeter"], reverse=True)
    return loops


def _components(mesh: trimesh.Trimesh) -> int:
    from studio.meshops import topology_components

    face_comp, _ = topology_components(mesh)
    return face_comp


def _brief(mesh: trimesh.Trimesh) -> dict:
    counts = _edge_counts(mesh)
    open_e = int(np.sum(counts == 1)) if len(counts) else 0
    nonman_e = int(np.sum(counts > 2)) if len(counts) else 0
    return {
        "triangles": int(len(mesh.faces)),
        "vertices": int(len(mesh.vertices)),
        "watertight": bool(mesh.is_watertight),
        "winding_consistent": bool(mesh.is_winding_consistent),
        "nonmanifold_edges": nonman_e,
        "area": round(float(mesh.area), 3),
        "volume": round(float(mesh.volume), 3) if mesh.is_watertight else None,
        "extents_mm": [round(float(value), 3) for value in mesh.extents],
        "components": _components(mesh),
        "open_edges": open_e,
    }


def _cleanup(mesh: trimesh.Trimesh, *, physical_mm: bool = True) -> tuple[trimesh.Trimesh, list[str]]:
    from studio.meshops import _scale_digits

    verts = np.asarray(mesh.vertices, dtype=np.float64)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    actions: list[str] = []

    if not np.isfinite(verts).all():
        finite_v = np.isfinite(verts).all(axis=1)
        remap = np.full(len(verts), -1, dtype=np.int64)
        remap[finite_v] = np.arange(int(np.sum(finite_v)), dtype=np.int64)
        valid_f = (faces >= 0).all(axis=1) & (faces < len(verts)).all(axis=1)
        faces = faces[valid_f]
        mapped = remap[faces]
        faces = mapped[(mapped >= 0).all(axis=1)]
        verts = verts[finite_v]
        actions.append("Removed non-finite vertices and invalid faces.")

    # Strip visual attributes for pure geometric welding.
    working = trimesh.Trimesh(vertices=verts.copy(), faces=faces.copy(), process=False)
    digits = _scale_digits(working, 1e-4 if physical_mm else 1e-5)
    v_before = len(working.vertices)
    working.merge_vertices(digits_vertex=digits, merge_tex=True, merge_norm=True)
    if len(working.vertices) != v_before:
        actions.append(f"Welded {v_before - len(working.vertices)} coincident vertices (digits={digits}).")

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

    counts = _edge_counts(working)
    nonman = int(np.sum(counts > 2)) if len(counts) else 0
    if nonman > 0:
        parts = working.split(only_watertight=False)
        if len(parts) > 1:
            total_area = sum(float(p.area) for p in parts)
            area_floor = max(1.0, total_area * 1e-4)
            kept = [
                p
                for p in parts
                if float(p.area) >= area_floor and (not p.is_watertight or abs(float(p.volume)) > 1e-3)
            ]
            dropped_area = total_area - sum(float(p.area) for p in kept)
            if kept and len(kept) < len(parts) and dropped_area < total_area * 0.005:
                cand = trimesh.util.concatenate(kept)
                cand.merge_vertices(digits_vertex=digits, merge_tex=True, merge_norm=True)
                nonman_after = int(np.sum(_edge_counts(cand) > 2)) if len(cand.faces) else 0
                if nonman_after < nonman:
                    dropped_n = len(parts) - len(kept)
                    working = cand
                    nonman = nonman_after
                    actions.append(
                        f"Removed {dropped_n} micro-fragment(s) ({dropped_area:.3f} mm^2) causing non-manifold pinch edges."
                    )

    if nonman == 0:
        try:
            working.fix_normals()
            if working.is_watertight and float(working.volume) < 0:
                working.invert()
            actions.append("Recomputed winding and normals.")
        except Exception as exc:
            actions.append(f"Normal repair did not run ({exc.__class__.__name__}).")
    else:
        actions.append(f"Skipped graph-based normal repair due to {nonman} non-manifold edges.")

    return working, actions


def _fill_if_justified(mesh: trimesh.Trimesh) -> tuple[trimesh.Trimesh, str]:
    """Fill openings only when every boundary loop is small relative to the object."""
    loops = analyze_boundary_loops(mesh)
    if not loops:
        return mesh, "No open boundary."
    edges = sum(item["edges"] for item in loops)
    perimeter = sum(item["perimeter"] for item in loops)
    max_loop_diam = max(item["diameter"] for item in loops)
    diagonal = float(np.linalg.norm(mesh.extents)) or 1.0
    justified = (max_loop_diam <= max(diagonal * 0.15, 3.0) and perimeter <= max(diagonal * 0.6, 8.0)) or edges <= 120
    if not justified:
        return mesh, (
            f"Left {len(loops)} boundary loop(s) ({edges} open edges, perimeter {perimeter:.1f} mm, "
            f"max diameter {max_loop_diam:.1f} mm). Too large to treat as a crack."
        )
    before = bool(mesh.is_watertight)
    candidate = mesh.copy()
    try:
        trimesh.repair.fill_holes(candidate)
    except Exception as exc:
        return mesh, f"Hole filling did not run ({exc.__class__.__name__})."
    counts_after = _edge_counts(candidate)
    nonman_after = int(np.sum(counts_after > 2)) if len(counts_after) else 0
    if candidate.is_watertight and not before and nonman_after == 0:
        return candidate, (
            f"Filled {len(loops)} boundary loop(s) ({edges} open edges, perimeter {perimeter:.1f} mm). "
            "The mesh is watertight afterward."
        )
    return mesh, (
        f"Hole filling ran on {edges} open edges across {len(loops)} loop(s) and did not yield a clean manifold solid."
    )


def _from_manifold(mesh: trimesh.Trimesh) -> trimesh.Trimesh | None:
    import manifold3d as manifold

    counts = _edge_counts(mesh)
    if len(counts) and int(np.sum(counts > 2)) > 0:
        return None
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
    rebuilt.merge_vertices(merge_tex=True, merge_norm=True)
    if not rebuilt.is_watertight or abs(float(rebuilt.volume)) <= 0:
        return None
    return rebuilt


def _voxel_reconstruct(mesh: trimesh.Trimesh, *, nozzle_mm: float = 0.4) -> tuple[trimesh.Trimesh | None, dict]:
    """Volumetric voxel closing + PyVista marching cubes reconstruction fallback."""
    import pyvista as pv

    extents = np.asarray(mesh.extents, dtype=float)
    max_ext = float(extents.max()) if len(extents) else 0.0
    if max_ext <= 1e-6:
        return None, {"error": "Mesh has zero extent."}

    # Select pitch from nozzle diameter and object size; cap grid at ~220^3 voxels (~10.6M cells).
    target_pitch = max(nozzle_mm * 0.45, max_ext / 200.0)
    pad = 4
    dims = np.ceil(extents / target_pitch).astype(int) + 2 * pad
    total_voxels = int(np.prod(dims))
    if total_voxels > 14_000_000:
        scale = (14_000_000 / total_voxels) ** (1.0 / 3.0)
        target_pitch = target_pitch / scale
        dims = np.ceil(extents / target_pitch).astype(int) + 2 * pad

    origin = mesh.bounds[0] - pad * target_pitch
    grid = np.zeros(tuple(dims), dtype=bool)

    # Sample surface densely enough to cover every voxel hit by a triangle.
    sample_count = min(max(len(mesh.faces) * 2, 120_000), 600_000)
    rng = np.random.default_rng(42)
    pts, _ = trimesh.sample.sample_surface(mesh, sample_count, seed=rng)
    all_pts = np.vstack([mesh.vertices, pts])
    ijk = np.floor((all_pts - origin) / target_pitch).astype(int)
    valid = (ijk >= 0).all(axis=1) & (ijk < dims).all(axis=1)
    ijk = ijk[valid]
    grid[ijk[:, 0], ijk[:, 1], ijk[:, 2]] = True

    # Close small cracks/gaps and fill interior solid.
    struct = ndimage.generate_binary_structure(3, 1)
    closed = ndimage.binary_closing(grid, structure=struct, iterations=1)
    filled = ndimage.binary_fill_holes(closed)
    smooth = ndimage.gaussian_filter(filled.astype(np.float32), sigma=0.65)

    img = pv.ImageData(
        dimensions=tuple(dims),
        spacing=(target_pitch, target_pitch, target_pitch),
        origin=tuple(origin),
    )
    img.point_data["sdf"] = smooth.ravel(order="F")
    surf = img.contour([0.5], scalars="sdf")
    if surf.n_points == 0 or surf.n_cells == 0:
        return None, {"pitch_mm": round(target_pitch, 4), "dims": dims.tolist(), "error": "Empty isosurface."}

    tri_surf = surf.triangulate()
    faces_arr = tri_surf.faces.reshape(-1, 4)[:, 1:4]
    rebuilt = trimesh.Trimesh(
        vertices=np.asarray(tri_surf.points, dtype=np.float64),
        faces=np.asarray(faces_arr, dtype=np.int64),
        process=False,
    )
    rebuilt.merge_vertices(digits_vertex=5, merge_tex=True, merge_norm=True)
    rebuilt.remove_unreferenced_vertices()
    if rebuilt.is_watertight and float(rebuilt.volume) < 0:
        rebuilt.invert()
    info = {
        "pitch_mm": round(target_pitch, 4),
        "dims": dims.tolist(),
        "total_voxels": total_voxels,
    }
    if not rebuilt.is_watertight or float(rebuilt.volume) <= 0:
        return None, {**info, "error": "Isosurface was not watertight."}
    return rebuilt, info


def _rasterize_triangle_mask(pts: np.ndarray, faces: np.ndarray, lo: np.ndarray, span: np.ndarray, ax0: int, ax1: int, res: int = 128) -> np.ndarray:
    """Rasterize 2D projected triangles onto a shared res x res silhouette mask using PIL."""
    from PIL import Image, ImageDraw

    img = Image.new("L", (res, res), 0)
    if len(pts) == 0 or len(faces) == 0:
        return np.zeros((res, res), dtype=bool)
    uv = np.clip(((pts[:, [ax0, ax1]] - lo[[ax0, ax1]]) / span[[ax0, ax1]] * (res - 1)), 0.0, float(res - 1))
    draw = ImageDraw.Draw(img)
    tri = uv[faces]
    for t in tri:
        draw.polygon([(float(t[0, 0]), float(t[0, 1])), (float(t[1, 0]), float(t[1, 1])), (float(t[2, 0]), float(t[2, 1]))], fill=255)
    return np.asarray(img) > 0


def _silhouette_iou(a: trimesh.Trimesh, b: trimesh.Trimesh, samples: int = 4000) -> dict:
    """Compute 128x128 shared-framing orthogonal silhouette IoU across XY, XZ, and YZ."""
    lo = np.minimum(a.bounds[0], b.bounds[0])
    hi = np.maximum(a.bounds[1], b.bounds[1])
    span = np.maximum(hi - lo, 1e-6)
    res = 128
    # Supplement triangle rasterization with dense surface samples for coarse-triangle meshes.
    rng = np.random.default_rng(42)
    pts_a_surf, _ = trimesh.sample.sample_surface(a, samples, seed=rng)
    pts_b_surf, _ = trimesh.sample.sample_surface(b, samples, seed=rng)
    per_view: dict[str, float] = {}
    for label, (ax0, ax1) in (("xy", (0, 1)), ("xz", (0, 2)), ("yz", (1, 2))):
        ga = _rasterize_triangle_mask(np.asarray(a.vertices), np.asarray(a.faces), lo, span, ax0, ax1, res)
        gb = _rasterize_triangle_mask(np.asarray(b.vertices), np.asarray(b.faces), lo, span, ax0, ax1, res)
        ia = np.clip(np.round((pts_a_surf[:, [ax0, ax1]] - lo[[ax0, ax1]]) / span[[ax0, ax1]] * (res - 1)).astype(int), 0, res - 1)
        ib = np.clip(np.round((pts_b_surf[:, [ax0, ax1]] - lo[[ax0, ax1]]) / span[[ax0, ax1]] * (res - 1)).astype(int), 0, res - 1)
        ga[ia[:, 0], ia[:, 1]] = True
        gb[ib[:, 0], ib[:, 1]] = True
        inter = int(np.sum(ga & gb))
        union = int(np.sum(ga | gb))
        per_view[label] = round(inter / union if union else 1.0, 4)
    return {
        "mean": round(float(np.mean(list(per_view.values()))), 4),
        "min": round(float(np.min(list(per_view.values()))), 4),
        "views": per_view,
        "resolution": res,
    }


def _feature_sensitive_sample(mesh: trimesh.Trimesh, total_samples: int, rng: np.random.Generator) -> np.ndarray:
    """Mix uniform area sampling with small-triangle (fine detail) sampling."""
    n_uniform = int(total_samples * 0.7)
    n_detail = total_samples - n_uniform
    pts_u, _ = trimesh.sample.sample_surface(mesh, n_uniform, seed=rng)
    if n_detail <= 0 or len(mesh.faces) == 0:
        return pts_u
    areas = np.asarray(mesh.area_faces, dtype=float)
    # Weight slightly toward smaller-than-median triangles (horns, fingers, creases) while capping extreme slivers.
    med = float(np.median(areas)) or 1e-6
    weights = np.clip(med / np.maximum(areas, med * 0.05), 0.2, 5.0)
    weights /= weights.sum()
    face_ids = rng.choice(len(mesh.faces), size=n_detail, replace=True, p=weights)
    tris = mesh.vertices[mesh.faces[face_ids]]
    r1 = np.sqrt(rng.random((n_detail, 1)))
    r2 = rng.random((n_detail, 1))
    pts_d = (1 - r1) * tris[:, 0] + r1 * (1 - r2) * tris[:, 1] + r1 * r2 * tris[:, 2]
    return np.vstack([pts_u, pts_d])


def evaluate_fidelity(
    original: trimesh.Trimesh,
    repaired: trimesh.Trimesh,
    *,
    nozzle_mm: float = 0.4,
    samples: int = 1200,
    purpose: str = "general",
) -> dict:
    """Directional, feature-sensitive multi-metric geometry preservation report."""
    rng = np.random.default_rng(42)
    pts_orig = _feature_sensitive_sample(original, samples, rng)
    pts_rep = _feature_sensitive_sample(repaired, samples, rng)

    _, d_o2r, _ = trimesh.proximity.closest_point(repaired, pts_orig)
    _, d_r2o, _ = trimesh.proximity.closest_point(original, pts_rep)
    d_o2r = np.asarray(d_o2r, dtype=float)
    d_r2o = np.asarray(d_r2o, dtype=float)
    bidir = np.concatenate([d_o2r, d_r2o])

    orig_area = float(original.area) or 1.0
    area_ratio = float(repaired.area) / orig_area
    orig_ext = np.maximum(np.asarray(original.extents, dtype=float), 1e-6)
    rep_ext = np.asarray(repaired.extents, dtype=float)
    bbox_delta_pct = float(np.max(np.abs(rep_ext - orig_ext) / orig_ext) * 100.0)
    centroid_shift = float(np.linalg.norm(repaired.centroid - original.centroid))
    diag = float(np.linalg.norm(orig_ext)) or 1.0
    sil = _silhouette_iou(original, repaired)

    comp_before = _components(original)
    comp_after = _components(repaired)
    lost_component = comp_before > 1 and comp_after < comp_before

    return {
        "samples": int(len(d_o2r)),
        "median_mm": round(float(np.median(bidir)), 4),
        "p95_mm": round(float(np.percentile(bidir, 95)), 4),
        "hausdorff_p99_mm": round(float(np.percentile(bidir, 99)), 4),
        "orig_to_rep_median_mm": round(float(np.median(d_o2r)), 4),
        "orig_to_rep_p95_mm": round(float(np.percentile(d_o2r, 95)), 4),
        "orig_to_rep_p99_mm": round(float(np.percentile(d_o2r, 99)), 4),
        "rep_to_orig_median_mm": round(float(np.median(d_r2o)), 4),
        "rep_to_orig_p95_mm": round(float(np.percentile(d_r2o, 95)), 4),
        "rep_to_orig_p99_mm": round(float(np.percentile(d_r2o, 99)), 4),
        "area_ratio": round(area_ratio, 4),
        "bbox_max_delta_pct": round(bbox_delta_pct, 2),
        "centroid_shift_mm": round(centroid_shift, 4),
        "centroid_shift_pct": round(100.0 * centroid_shift / diag, 2),
        "silhouette_iou": sil["mean"],
        "silhouette_min_view_iou": sil["min"],
        "silhouette_views": sil["views"],
        "silhouette_resolution": sil["resolution"],
        "components_before": comp_before,
        "components_after": comp_after,
        "lost_component": lost_component,
        "nozzle_mm": nozzle_mm,
        "purpose": purpose,
        "kind": "estimated",
    }


def classify_fidelity(
    fidelity: dict | None,
    *,
    diag_mm: float = 100.0,
    nozzle_mm: float = 0.4,
    physical_mm: bool = True,
    outcome: str = "",
) -> tuple[str, str]:
    """Classify design fidelity using physical-size-aware and purpose-aware limits."""
    if outcome == "REPAIR_NOT_REQUIRED":
        return "NO_MEANINGFUL_DAMAGE", "Geometry was already a valid manifold solid; no repair changes were made."
    if fidelity is None:
        return "FIDELITY_NOT_ASSESSED", "Design fidelity could not be assessed."

    # Tighter surface-deviation tolerances for small miniatures (<=50mm) vs large sculptures.
    if physical_mm:
        clean_p95 = max(nozzle_mm * 1.5, min(diag_mm * 0.012, 1.5))
        review_p95 = max(nozzle_mm * 3.5, min(diag_mm * 0.028, 4.0))
    else:
        clean_p95 = diag_mm * 0.012
        review_p95 = diag_mm * 0.028

    p95 = float(fidelity["p95_mm"])
    o2r_p95 = float(fidelity.get("orig_to_rep_p95_mm", p95))
    r2o_p95 = float(fidelity.get("rep_to_orig_p95_mm", p95))
    worst_dir_p95 = max(o2r_p95, r2o_p95)
    area_ratio = float(fidelity["area_ratio"])
    bbox_delta = float(fidelity["bbox_max_delta_pct"])
    sil_iou = float(fidelity["silhouette_iou"])

    if (
        area_ratio < 0.65
        or area_ratio > 1.65
        or bbox_delta > 12.0
        or sil_iou < 0.62
        or worst_dir_p95 > review_p95
    ):
        return (
            "UNACCEPTABLE_RECONSTRUCTION",
            f"Design fidelity fell below acceptable limits (area={area_ratio:.0%}, bbox_delta={bbox_delta:.1f}%, "
            f"sil_iou={sil_iou:.2f}, dir_p95={worst_dir_p95:.2f} > {review_p95:.2f}).",
        )

    if (
        outcome == "REPAIR_SUCCESS_WITH_DETAIL_LOSS"
        or area_ratio < 0.80
        or area_ratio > 1.30
        or bbox_delta > 8.0
        or sil_iou < 0.78
        or worst_dir_p95 > clean_p95
    ):
        return (
            "REVIEW_REQUIRED",
            f"Noticeable geometry changes during repair require review (area={area_ratio:.0%}, "
            f"sil_iou={sil_iou:.2f}, dir_p95={worst_dir_p95:.2f}).",
        )

    return (
        "MINOR_ACCEPTABLE_CHANGES",
        f"Minor acceptable repair changes (area={area_ratio:.0%}, sil_iou={sil_iou:.2f}, p95={p95:.3f}).",
    )


def _acceptable(
    original: trimesh.Trimesh,
    repaired: trimesh.Trimesh,
    *,
    nozzle_mm: float = 0.4,
    physical_mm: bool = True,
) -> tuple[bool, str, dict, str]:
    if not repaired.is_watertight or float(repaired.volume) <= 0:
        return False, "Result is not a positive-volume watertight solid.", {}, "UNACCEPTABLE_RECONSTRUCTION"
    counts = _edge_counts(repaired)
    if len(counts) and int(np.sum(counts > 2)) > 0:
        return False, "Result still contains non-manifold edges.", {}, "UNACCEPTABLE_RECONSTRUCTION"
    fidelity = evaluate_fidelity(original, repaired, nozzle_mm=nozzle_mm)
    diag = float(np.linalg.norm(original.extents)) or 1.0
    fid_status, why = classify_fidelity(fidelity, diag_mm=diag, nozzle_mm=nozzle_mm, physical_mm=physical_mm)
    if fid_status == "UNACCEPTABLE_RECONSTRUCTION":
        return False, why, fidelity, fid_status
    return True, why, fidelity, fid_status


def repair_progressive(
    mesh: trimesh.Trimesh,
    *,
    physical_mm: bool = True,
    nozzle_mm: float = 0.4,
    allow_voxel_fallback: bool = True,
) -> tuple[trimesh.Trimesh, dict]:
    """Return the repaired mesh and a report. The input mesh is not modified."""
    original_stats = _brief(mesh)
    if (
        _finite(mesh)
        and mesh.is_watertight
        and mesh.is_winding_consistent
        and original_stats["nonmanifold_edges"] == 0
        and float(mesh.volume) > 0
    ):
        return mesh.copy(), {
            "outcome": "REPAIR_NOT_REQUIRED",
            "readiness": OUTCOMES["REPAIR_NOT_REQUIRED"],
            "design_fidelity_status": "NO_MEANINGFUL_DAMAGE",
            "fidelity_summary": "Geometry was already a valid manifold solid; no repair changes were made.",
            "actions": ["The mesh was already a valid manifold solid. It was not changed."],
            "before": original_stats,
            "after": original_stats,
            "fidelity": None,
            "deviation": None,
        }

    working, actions = _cleanup(mesh, physical_mm=physical_mm)
    w_counts = _edge_counts(working)
    w_nonman = int(np.sum(w_counts > 2)) if len(w_counts) else 0
    if working.is_watertight and w_nonman == 0 and float(working.volume) > 0:
        return _finish(mesh, working, "CONSERVATIVE_REPAIR_SUCCESS", actions, nozzle_mm=nozzle_mm, physical_mm=physical_mm)

    filled, note = _fill_if_justified(working)
    actions.append(note)
    f_counts = _edge_counts(filled)
    f_nonman = int(np.sum(f_counts > 2)) if len(f_counts) else 0
    if filled.is_watertight and f_nonman == 0 and float(filled.volume) > 0:
        ok, why, fidelity, fid_status = _acceptable(mesh, filled, nozzle_mm=nozzle_mm, physical_mm=physical_mm)
        actions.append(why)
        if ok:
            outcome = "TOPOLOGICAL_REPAIR_SUCCESS" if fid_status != "REVIEW_REQUIRED" else "REPAIR_SUCCESS_WITH_DETAIL_LOSS"
            return _finish(mesh, filled, outcome, actions, fidelity=fidelity, fid_status=fid_status, fid_summary=why)

    rebuilt = _from_manifold(filled if filled is not working else working)
    if rebuilt is None:
        actions.append("The manifold kernel did not return a watertight solid.")
    else:
        ok, why, fidelity, fid_status = _acceptable(mesh, rebuilt, nozzle_mm=nozzle_mm, physical_mm=physical_mm)
        actions.append("Rebuilt a solid with the manifold kernel. " + why)
        if ok:
            outcome = "RECONSTRUCTION_SUCCESS" if fid_status != "REVIEW_REQUIRED" else "REPAIR_SUCCESS_WITH_DETAIL_LOSS"
            return _finish(mesh, rebuilt, outcome, actions, fidelity=fidelity, fid_status=fid_status, fid_summary=why)
        actions.append("The manifold solid was rejected. " + why)

    if allow_voxel_fallback:
        voxel_mesh, voxel_info = _voxel_reconstruct(working, nozzle_mm=nozzle_mm)
        if voxel_mesh is None:
            actions.append(f"Volumetric reconstruction did not produce a solid ({voxel_info.get('error')}).")
        else:
            ok, why, fidelity, fid_status = _acceptable(mesh, voxel_mesh, nozzle_mm=nozzle_mm, physical_mm=physical_mm)
            actions.append(f"Volumetric reconstruction (pitch={voxel_info.get('pitch_mm')} mm): {why}")
            if ok:
                outcome = "RECONSTRUCTION_SUCCESS" if fid_status != "REVIEW_REQUIRED" else "REPAIR_SUCCESS_WITH_DETAIL_LOSS"
                return _finish(mesh, voxel_mesh, outcome, actions, fidelity=fidelity, fid_status=fid_status, fid_summary=why)
            actions.append("Volumetric candidate was rejected due to fidelity limits. " + why)

    actions.append("No stage produced a valid solid that preserved enough detail.")
    return working, {
        "outcome": "REPAIR_FAILED",
        "readiness": OUTCOMES["REPAIR_FAILED"],
        "design_fidelity_status": "UNACCEPTABLE_RECONSTRUCTION",
        "fidelity_summary": "No repair stage produced a valid solid within acceptable fidelity limits.",
        "actions": actions,
        "before": original_stats,
        "after": _brief(working),
        "fidelity": None,
        "deviation": None,
    }


def _finish(
    original: trimesh.Trimesh,
    repaired: trimesh.Trimesh,
    outcome: str,
    actions: list[str],
    *,
    fidelity: dict | None = None,
    fid_status: str | None = None,
    fid_summary: str | None = None,
    nozzle_mm: float = 0.4,
    physical_mm: bool = True,
):
    if fidelity is None:
        fidelity = evaluate_fidelity(original, repaired, nozzle_mm=nozzle_mm)
    if fid_status is None:
        diag = float(np.linalg.norm(original.extents)) or 1.0
        fid_status, fid_summary = classify_fidelity(
            fidelity, diag_mm=diag, nozzle_mm=nozzle_mm, physical_mm=physical_mm, outcome=outcome
        )
    return repaired, {
        "outcome": outcome,
        "readiness": OUTCOMES[outcome],
        "design_fidelity_status": fid_status,
        "fidelity_summary": fid_summary,
        "actions": actions,
        "before": _brief(original),
        "after": _brief(repaired),
        "fidelity": fidelity,
        "deviation": fidelity,
    }
