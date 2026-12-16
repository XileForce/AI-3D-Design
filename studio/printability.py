"""Spatially targeted printability analysis without a live slicer.

Every finding separates ``measured_geometry`` from ``inferred_risk``.
Nothing here is a verified toolpath, and nothing removes intricate details.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import trimesh


def _region_from_points(points: np.ndarray, *, pad: float = 0.5) -> dict[str, Any]:
    if len(points) == 0:
        return {"center_mm": [0.0, 0.0, 0.0], "bounds_mm": [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]}
    pts = np.asarray(points, dtype=float)
    lo = pts.min(axis=0) - pad
    hi = pts.max(axis=0) + pad
    center = pts.mean(axis=0)
    return {
        "center_mm": [round(float(v), 3) for v in center],
        "bounds_mm": [[round(float(v), 3) for v in lo], [round(float(v), 3) for v in hi]],
    }


def _cluster_near(points: np.ndarray, anchor: np.ndarray, radius_mm: float) -> np.ndarray:
    if len(points) == 0:
        return points
    dists = np.linalg.norm(points - anchor, axis=1)
    selected = points[dists <= radius_mm]
    return selected if len(selected) else np.asarray([anchor], dtype=float)


def analyze_printability(
    mesh: trimesh.Trimesh,
    *,
    nozzle_mm: float = 0.4,
    samples: int = 360,
    part_name: str = "part",
) -> dict[str, Any]:
    """Assess localized printability risks on a watertight or surface mesh."""
    nozzle = max(float(nozzle_mm), 0.1)
    thin_limit = max(0.8, nozzle * 2.0)
    fragile_limit = max(1.2, nozzle * 3.0)
    nozzle_limit = nozzle * 1.5
    gap_limit = max(0.6, nozzle * 1.8)

    findings: list[dict[str, Any]] = []
    if len(mesh.faces) == 0 or len(mesh.vertices) == 0:
        return {
            "part": part_name,
            "nozzle_mm": nozzle,
            "toolpath_verified": False,
            "findings": findings,
            "note": "Empty mesh; no printability measurements performed.",
        }

    bounds = mesh.bounds
    extents = mesh.extents
    z_min = float(bounds[0, 2])
    height = float(extents[2])
    min_xy = max(float(min(extents[0], extents[1])), 0.1)
    vertices = np.asarray(mesh.vertices, dtype=float)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    normals = np.asarray(mesh.face_normals, dtype=float)
    centroids = np.asarray(mesh.triangles_center, dtype=float)
    tri_z_max = vertices[faces][:, :, 2].max(axis=1)

    # 1. Bed contact stability (measured footprint + center-of-mass heuristic)
    bed_mask = tri_z_max <= z_min + 0.4
    bed_area = float(mesh.area_faces[bed_mask].sum()) if np.any(bed_mask) else 0.0
    if np.any(bed_mask):
        bed_pts = vertices[faces[bed_mask].ravel()]
        bed_region = _region_from_points(bed_pts, pad=0.2)
        bed_span = np.ptp(bed_pts[:, :2], axis=0)
        min_bed_span = max(float(min(bed_span)), 0.1)
        slenderness = height / min_bed_span
    else:
        bed_region = _region_from_points(np.asarray([[float(mesh.centroid[0]), float(mesh.centroid[1]), z_min]]), pad=1.0)
        slenderness = height / min_xy

    if bed_area < 16.0 or slenderness > 4.5:
        findings.append(
            {
                "id": f"{part_name}:bed_contact_stability",
                "part": part_name,
                "category": "bed_contact_stability",
                "severity": "warn",
                "evidence_class": "inferred_risk",
                "toolpath_verified": False,
                "measured": {"bed_contact_area_mm2": round(bed_area, 2), "height_to_bed_span": round(slenderness, 2)},
                "summary": (
                    f"Low bed contact ({bed_area:.1f} mm^2) or tall aspect ({slenderness:.1f}:1). "
                    "Part may tip during travel."
                ),
                "region": bed_region,
                "recommendation": "Add a brim or reorient a larger flat face onto Z=0.",
            }
        )

    # 2. Unsupported horizontal / overhang regions (measured downward faces)
    overhang_mask = (normals[:, 2] < -math_cos_40()) & (tri_z_max > z_min + 0.4)
    if np.any(overhang_mask):
        over_area = float(mesh.area_faces[overhang_mask].sum())
        if over_area > 25.0:
            over_pts = centroids[overhang_mask]
            # Focus on the lowest-normal (most horizontal) cluster first
            worst_idx = int(np.argmin(normals[overhang_mask][:, 2]))
            cluster = _cluster_near(over_pts, over_pts[worst_idx], radius_mm=18.0)
            findings.append(
                {
                    "id": f"{part_name}:unsupported_horizontal",
                    "part": part_name,
                    "category": "unsupported_horizontal",
                    "severity": "warn",
                    "evidence_class": "measured_geometry",
                    "toolpath_verified": False,
                    "measured": {"overhang_area_mm2": round(over_area, 2)},
                    "summary": f"Measured {over_area:.1f} mm^2 of downward-facing surface shallower than 40 degrees.",
                    "region": _region_from_points(cluster),
                    "recommendation": "Plan supports under this region or change the print orientation.",
                }
            )

    # 3. Enclosed cavities (internal shells or disconnected negative-volume pockets)
    try:
        shells = mesh.split(only_watertight=False)
    except Exception:
        shells = []
    if len(shells) > 1:
        outer_idx = int(np.argmax([abs(float(s.bounds[1].prod() - s.bounds[0].prod())) for s in shells]))
        outer_bounds = shells[outer_idx].bounds
        for idx, sub in enumerate(shells):
            if idx == outer_idx:
                continue
            sb = sub.bounds
            inside = bool(
                np.all(sb[0] > outer_bounds[0] + 0.1) and np.all(sb[1] < outer_bounds[1] - 0.1)
            )
            if inside:
                findings.append(
                    {
                        "id": f"{part_name}:enclosed_cavity:{idx}",
                        "part": part_name,
                        "category": "enclosed_cavity",
                        "severity": "warn",
                        "evidence_class": "measured_geometry",
                        "toolpath_verified": False,
                        "measured": {"cavity_extents_mm": [round(float(v), 2) for v in sub.extents]},
                        "summary": "Detected an enclosed internal shell inside the outer body.",
                        "region": _region_from_points(np.asarray(sub.vertices)),
                        "recommendation": "Confirm this cavity is intentional; enclosed internal supports cannot be removed.",
                    }
                )

    # 4 & 5 & 7 & 8. Spatially targeted thickness, fragile details, nozzle challenge, and small protrusions
    rng = np.random.default_rng(7)
    sample_n = min(max(int(samples), 80), max(len(faces), 1))
    pts, face_idx = trimesh.sample.sample_surface(mesh, sample_n, seed=rng)
    inward = -normals[face_idx]
    origins_in = pts + inward * 0.02
    try:
        locs_in, ray_idx_in, _ = mesh.ray.intersects_location(origins_in, inward, multiple_hits=False)
    except Exception:
        locs_in, ray_idx_in = np.empty((0, 3)), np.empty((0,), dtype=int)

    if len(locs_in):
        dists_in = np.linalg.norm(locs_in - origins_in[ray_idx_in], axis=1) + 0.02
        hit_pts = pts[ray_idx_in]

        thin_mask = dists_in < thin_limit
        if np.any(thin_mask):
            thin_pts = hit_pts[thin_mask]
            min_idx = int(np.argmin(dists_in[thin_mask]))
            min_thick = float(dists_in[thin_mask][min_idx])
            cluster = _cluster_near(thin_pts, thin_pts[min_idx], radius_mm=10.0)
            findings.append(
                {
                    "id": f"{part_name}:thin_features",
                    "part": part_name,
                    "category": "thin_features",
                    "severity": "warn",
                    "evidence_class": "measured_geometry",
                    "toolpath_verified": False,
                    "measured": {
                        "min_thickness_mm": round(min_thick, 3),
                        "thin_samples": int(np.sum(thin_mask)),
                        "threshold_mm": round(thin_limit, 2),
                    },
                    "summary": (
                        f"Localized thin region down to {min_thick:.2f} mm "
                        f"({int(np.sum(thin_mask))} of {len(dists_in)} rays below {thin_limit:.2f} mm)."
                    ),
                    "region": _region_from_points(cluster),
                    "recommendation": "Thicken the wall if structural, or verify perimeter slicing.",
                }
            )

        nozzle_mask = dists_in < nozzle_limit
        if np.any(nozzle_mask):
            noz_pts = hit_pts[nozzle_mask]
            min_idx = int(np.argmin(dists_in[nozzle_mask]))
            min_noz = float(dists_in[nozzle_mask][min_idx])
            cluster = _cluster_near(noz_pts, noz_pts[min_idx], radius_mm=8.0)
            findings.append(
                {
                    "id": f"{part_name}:nozzle_challenge",
                    "part": part_name,
                    "category": "nozzle_challenge",
                    "severity": "warn",
                    "evidence_class": "inferred_risk",
                    "toolpath_verified": False,
                    "measured": {"min_feature_mm": round(min_noz, 3), "nozzle_mm": nozzle},
                    "summary": (
                        f"Feature ({min_noz:.2f} mm) is narrower than 1.5x the {nozzle:.2f} mm nozzle "
                        f"({nozzle_limit:.2f} mm) and may under-extrude or drop perimeters."
                    ),
                    "region": _region_from_points(cluster),
                    "recommendation": "Switch to a smaller nozzle (e.g., 0.2 mm) or enable Arachne wall generation without stripping detail.",
                }
            )

        elevated_mask = (hit_pts[:, 2] > z_min + max(6.0, height * 0.45)) & (dists_in < fragile_limit)
        if np.any(elevated_mask):
            frag_pts = hit_pts[elevated_mask]
            top_idx = int(np.argmax(frag_pts[:, 2]))
            cluster = _cluster_near(frag_pts, frag_pts[top_idx], radius_mm=10.0)
            findings.append(
                {
                    "id": f"{part_name}:fragile_details",
                    "part": part_name,
                    "category": "fragile_details",
                    "severity": "warn",
                    "evidence_class": "inferred_risk",
                    "toolpath_verified": False,
                    "measured": {"elevated_thin_samples": int(np.sum(elevated_mask)), "threshold_mm": round(fragile_limit, 2)},
                    "summary": "Elevated thin detail may flex or snap during nozzle travel or support removal.",
                    "region": _region_from_points(cluster),
                    "recommendation": "Preserve the detail; slow outer-wall speed and avoid placing supports on this tip.",
                }
            )

    # Small protrusions: vertices near top/extremes with small local neighbor cross-section
    if height > 6.0:
        top_band = pts[pts[:, 2] >= z_min + height * 0.85]
        if len(top_band) >= 3:
            xy_span = np.ptp(top_band[:, :2], axis=0)
            if float(max(xy_span)) < max(3.5, nozzle * 6.0) and float(min(extents[0], extents[1])) > float(max(xy_span)) * 3.0:
                findings.append(
                    {
                        "id": f"{part_name}:small_protrusions",
                        "part": part_name,
                        "category": "small_protrusions",
                        "severity": "warn",
                        "evidence_class": "inferred_risk",
                        "toolpath_verified": False,
                        "measured": {"protrusion_xy_mm": [round(float(v), 2) for v in xy_span]},
                        "summary": f"Small upper protrusion ({xy_span[0]:.1f} x {xy_span[1]:.1f} mm) may overheat without minimum layer time.",
                        "region": _region_from_points(top_band),
                        "recommendation": "Ensure minimum layer time / cooling fan speed on small upper tips.",
                    }
                )

    # 6. Narrow gaps (outward ray-casts hitting opposing surface within gap_limit)
    outward = normals[face_idx]
    origins_out = pts + outward * 0.02
    try:
        locs_out, ray_idx_out, _ = mesh.ray.intersects_location(origins_out, outward, multiple_hits=False)
    except Exception:
        locs_out, ray_idx_out = np.empty((0, 3)), np.empty((0,), dtype=int)

    if len(locs_out):
        dists_out = np.linalg.norm(locs_out - origins_out[ray_idx_out], axis=1) + 0.02
        gap_mask = dists_out < gap_limit
        if np.any(gap_mask):
            gap_pts = pts[ray_idx_out][gap_mask]
            min_idx = int(np.argmin(dists_out[gap_mask]))
            min_gap = float(dists_out[gap_mask][min_idx])
            cluster = _cluster_near(gap_pts, gap_pts[min_idx], radius_mm=8.0)
            findings.append(
                {
                    "id": f"{part_name}:narrow_gaps",
                    "part": part_name,
                    "category": "narrow_gaps",
                    "severity": "warn",
                    "evidence_class": "measured_geometry",
                    "toolpath_verified": False,
                    "measured": {"min_gap_mm": round(min_gap, 3), "gap_samples": int(np.sum(gap_mask))},
                    "summary": f"Narrow gap down to {min_gap:.2f} mm may fuse during extrusion.",
                    "region": _region_from_points(cluster),
                    "recommendation": "Increase clearance or confirm gap bridging with a smaller nozzle.",
                }
            )

    return {
        "part": part_name,
        "nozzle_mm": nozzle,
        "toolpath_verified": False,
        "findings": findings,
        "note": "Measured geometry and inferred manufacturing risks only; not a verified slicer toolpath.",
    }


def math_cos_40() -> float:
    return 0.766044443118978
