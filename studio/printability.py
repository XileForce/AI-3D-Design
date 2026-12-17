"""Spatially targeted printability analysis without a live slicer.

Every finding separates ``measured_geometry`` from ``inferred_risk``.
Nothing here is a verified toolpath, and nothing removes intricate details.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import trimesh

# Angle measured from horizontal: 0 deg = flat horizontal underside, 90 deg = vertical wall.
MATERIAL_OVERHANG_LIMITS_DEG: dict[str, float] = {
    "PLA": 38.0,
    "PETG": 43.0,
    "ABS": 45.0,
    "ASA": 45.0,
    "TPU": 48.0,
    "PA": 42.0,
    "PA-CF": 42.0,
    "DEFAULT": 40.0,
}

MATERIAL_MAX_BRIDGE_MM: dict[str, float] = {
    "PLA": 25.0,
    "PETG": 18.0,
    "ABS": 15.0,
    "ASA": 15.0,
    "TPU": 10.0,
    "PA": 15.0,
    "PA-CF": 16.0,
    "DEFAULT": 18.0,
}


def _normalize_material_key(material: str | None) -> str:
    raw = str(material or "").strip().upper()
    if not raw:
        return "DEFAULT"
    for key in ("PA-CF", "PETG", "PLA", "ABS", "ASA", "TPU", "PA"):
        if key in raw:
            return key
    return "DEFAULT"


def resolve_overhang_threshold_deg(
    material: str | None = None,
    layer_height_mm: float = 0.2,
    nozzle_mm: float = 0.4,
) -> tuple[float, str]:
    """Return (threshold_deg_from_horizontal, confidence) adjusted for material & layer height."""
    key = _normalize_material_key(material)
    base = MATERIAL_OVERHANG_LIMITS_DEG.get(key, MATERIAL_OVERHANG_LIMITS_DEG["DEFAULT"])
    confidence = "documented_conservative_estimate" if key != "DEFAULT" else "generic_conservative_estimate"
    nozzle = max(float(nozzle_mm), 0.1)
    ratio = float(layer_height_mm) / nozzle
    if ratio > 0.55:
        base += 3.0
    elif ratio <= 0.35:
        base -= 3.0
    return round(min(max(base, 25.0), 55.0), 1), confidence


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
    material: str = "PLA",
    layer_height_mm: float = 0.2,
    geometry_revision: str | None = None,
    component_id: str | None = None,
) -> dict[str, Any]:
    """Assess localized printability risks on a watertight or surface mesh."""
    nozzle = max(float(nozzle_mm), 0.1)
    thin_limit = max(0.8, nozzle * 2.0)
    fragile_limit = max(1.2, nozzle * 3.0)
    nozzle_limit = nozzle * 1.5
    unprintable_limit = nozzle * 1.05
    gap_limit = max(0.6, nozzle * 1.8)
    mat_key = _normalize_material_key(material)
    overhang_deg, overhang_conf = resolve_overhang_threshold_deg(material, layer_height_mm=layer_height_mm, nozzle_mm=nozzle)
    bridge_max_mm = MATERIAL_MAX_BRIDGE_MM.get(mat_key, MATERIAL_MAX_BRIDGE_MM["DEFAULT"])
    comp_id = component_id or part_name
    mfg_meta = {
        "material": str(material or "PLA"),
        "material_family": mat_key,
        "nozzle_mm": nozzle,
        "layer_height_mm": round(float(layer_height_mm), 3),
    }

    def _attach_meta(item: dict[str, Any]) -> dict[str, Any]:
        item["component_id"] = comp_id
        if geometry_revision is not None:
            item["geometry_revision"] = geometry_revision
        item["manufacturing_settings"] = mfg_meta
        return item

    findings: list[dict[str, Any]] = []
    if len(mesh.faces) == 0 or len(mesh.vertices) == 0:
        return {
            "part": part_name,
            "component_id": comp_id,
            "geometry_revision": geometry_revision,
            "nozzle_mm": nozzle,
            "manufacturing_settings": mfg_meta,
            "toolpath_verified": False,
            "findings": findings,
            "minimum_sampled_wall_mm": None,
            "surface_metrics": {
                "exposed_horizontal_top_area_mm2": 0.0,
                "topmost_horizontal_area_mm2": 0.0,
                "topmost_z_mm": 0.0,
                "bed_contact_area_mm2": 0.0,
                "overhang_threshold_deg": overhang_deg,
                "overhang_confidence": overhang_conf,
                "angle_convention": "degrees_from_horizontal_0_flat_90_vertical",
            },
            "note": "Empty mesh; no printability measurements performed.",
        }

    bounds = mesh.bounds
    extents = mesh.extents
    z_min = float(bounds[0, 2])
    z_max = float(bounds[1, 2])
    height = float(extents[2])
    min_xy = max(float(min(extents[0], extents[1])), 0.1)
    vertices = np.asarray(mesh.vertices, dtype=float)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    normals = np.asarray(mesh.face_normals, dtype=float)
    centroids = np.asarray(mesh.triangles_center, dtype=float)
    tri_z_max = vertices[faces][:, :, 2].max(axis=1)

    # 1. Bed contact stability (measured footprint + center-of-mass heuristic)
    bed_mask = (tri_z_max <= z_min + 0.02) & (normals[:, 2] < -0.99)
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

    low_contact = bed_area < 16.0
    tall_contact = slenderness > 4.5
    if low_contact or tall_contact:
        # A tall part with a real footprint is an adhesion caution, not proof it
        # will fall and not a support requirement. Only a tiny footprint is an error.
        findings.append(
            {
                "id": f"{part_name}:bed_contact_stability",
                "part": part_name,
                "category": "bed_contact_stability",
                "severity": "error" if low_contact else "warn",
                "evidence_class": "inferred_risk",
                "toolpath_verified": False,
                "measured": {"bed_contact_area_mm2": round(bed_area, 2), "height_to_bed_span": round(slenderness, 2)},
                "summary": (
                    f"Bed contact {bed_area:.1f} mm^2, height-to-span {slenderness:.1f}:1. "
                    + ("The footprint is too small to treat adhesion as safe." if low_contact
                       else "Tall contact is an unverified adhesion caution, not a demonstrated failure.")
                ),
                "region": bed_region,
                "recommendation": "A brim can add adhesion. It is not support material. Physical stability still needs a print.",
            }
        )

    # 2. Unsupported horizontal / overhang / bridge regions (angle measured from horizontal: 0=flat, 90=vertical)
    down_cos_limit = math.cos(math.radians(overhang_deg))
    overhang_mask = (normals[:, 2] < -down_cos_limit) & (tri_z_max > z_min + 0.4)
    if np.any(overhang_mask):
        over_area = float(mesh.area_faces[overhang_mask].sum())
        if over_area > 12.0:
            over_pts = centroids[overhang_mask]
            worst_idx = int(np.argmin(normals[overhang_mask][:, 2]))
            cluster = _cluster_near(over_pts, over_pts[worst_idx], radius_mm=18.0)
            if over_area > 25.0:
                findings.append(
                    _attach_meta(
                        {
                            "id": f"{part_name}:unsupported_horizontal",
                            "part": part_name,
                            "category": "unsupported_horizontal",
                            "severity": "warn",
                            "evidence_class": "measured_geometry",
                            "toolpath_verified": False,
                            "measured": {
                                "overhang_area_mm2": round(over_area, 2),
                                "overhang_threshold_deg": overhang_deg,
                                "angle_convention": "degrees_from_horizontal_0_flat_90_vertical",
                            },
                            "summary": (
                                f"Measured {over_area:.1f} mm^2 of downward-facing surface shallower than "
                                f"{overhang_deg:.1f} deg from horizontal ({mat_key})."
                            ),
                            "region": _region_from_points(cluster),
                            "recommendation": "Plan supports under this region or change the print orientation.",
                        }
                    )
                )

            angles_deg = np.degrees(np.arccos(np.clip(-normals[:, 2], 0.0, 1.0)))
            horiz_mask = overhang_mask & (angles_deg <= 12.0)
            shallow_mask = overhang_mask & (angles_deg > 12.0)

            if np.any(horiz_mask) and float(mesh.area_faces[horiz_mask].sum()) > 10.0:
                horiz_pts = centroids[horiz_mask]
                horiz_area = float(mesh.area_faces[horiz_mask].sum())
                # Check if horizontal underside is anchored on two opposing sides (bridge) vs cantilevered lip
                is_bridge = False
                measured_span = None
                try:
                    # Probe below each sampled underside, so the roof itself cannot
                    # act as either anchor. A single bridge must not mask a second lip.
                    probes = horiz_pts[np.linspace(0, len(horiz_pts)-1, min(64, len(horiz_pts)), dtype=int)].copy()
                    probes[:, 2] -= max(.3, layer_height_mm)
                    spans = np.full(len(probes), np.inf)
                    for axis in (0, 1):
                        directions = np.zeros_like(probes)
                        directions[:, axis] = 1
                        distances = np.zeros(len(probes))
                        for sign in (1, -1):
                            hits, indices, _ = mesh.ray.intersects_location(probes, directions*sign, multiple_hits=False)
                            distances_side = np.full(len(probes), np.inf)
                            if len(indices):
                                distances_side[indices] = np.abs(hits[:,axis] - probes[indices,axis])
                            distances += distances_side
                        spans = np.minimum(spans, distances)
                    if np.all((spans >= nozzle) & (spans <= bridge_max_mm)):
                        is_bridge = True
                        measured_span = round(float(spans.max()), 2)
                except Exception:
                    is_bridge = False

                if is_bridge:
                    findings.append(
                        _attach_meta(
                            {
                                "id": f"{part_name}:printable_bridge",
                                "part": part_name,
                                "category": "printable_bridge",
                                "severity": "info",
                                "evidence_class": "inferred_risk",
                                "toolpath_verified": False,
                                "measured": {
                                    "bridge_area_mm2": round(horiz_area, 2),
                                    "bridge_span_mm": measured_span,
                                    "max_bridge_mm": bridge_max_mm,
                                },
                                "summary": (
                                    f"Horizontal underside (~{measured_span} mm span) is anchored on both sides "
                                    f"within {mat_key} bridging capability ({bridge_max_mm:.0f} mm)."
                                ),
                                "region": _region_from_points(horiz_pts),
                                "recommendation": "Enable bridge cooling and verify toolpaths; supports may not be needed.",
                            }
                        )
                    )
                else:
                    findings.append(
                        _attach_meta(
                            {
                                "id": f"{part_name}:horizontal_lip",
                                "part": part_name,
                                "category": "horizontal_lip",
                                "severity": "warn",
                                "evidence_class": "measured_geometry",
                                "toolpath_verified": False,
                                "measured": {"horizontal_lip_area_mm2": round(horiz_area, 2), "angle_from_horizontal_deg": round(float(angles_deg[horiz_mask].min()), 1)},
                                "summary": f"Detected {horiz_area:.1f} mm^2 horizontal downward lip (<= 12 deg from horizontal) without bridge anchoring.",
                                "region": _region_from_points(_cluster_near(horiz_pts, horiz_pts[0], radius_mm=18.0)),
                                "recommendation": "Replace horizontal lip with a >= 45 deg chamfer or add supports.",
                            }
                        )
                    )

            if np.any(shallow_mask) and float(mesh.area_faces[shallow_mask].sum()) > 15.0:
                sh_pts = centroids[shallow_mask]
                sh_area = float(mesh.area_faces[shallow_mask].sum())
                min_ang = float(angles_deg[shallow_mask].min())
                findings.append(
                    _attach_meta(
                        {
                            "id": f"{part_name}:shallow_overhang",
                            "part": part_name,
                            "category": "shallow_overhang",
                            "severity": "warn",
                            "evidence_class": "measured_geometry",
                            "toolpath_verified": False,
                            "measured": {
                                "shallow_overhang_area_mm2": round(sh_area, 2),
                                "min_angle_from_horizontal_deg": round(min_ang, 1),
                                "material_limit_deg": overhang_deg,
                            },
                            "summary": (
                                f"Measured {sh_area:.1f} mm^2 shallow overhang down to {min_ang:.1f} deg from horizontal "
                                f"(conservative {mat_key} limit {overhang_deg:.1f} deg)."
                            ),
                            "region": _region_from_points(_cluster_near(sh_pts, sh_pts[0], radius_mm=18.0)),
                            "recommendation": "Steepen overhang angle, lower layer height, or enable supports.",
                        }
                    )
                )

    # 3. Enclosed cavities & truly floating regions (disconnected shells)
    try:
        split_mesh = mesh.copy()
        split_mesh.merge_vertices()
        shells = split_mesh.split(only_watertight=False)
    except Exception:
        shells = []
    if len(shells) > 1:
        supported_ids = {idx for idx, sub in enumerate(shells) if float(sub.bounds[0, 2]) <= z_min + 0.6}
        changed = True
        while changed:
            changed = False
            for idx, sub in enumerate(shells):
                if idx in supported_ids:
                    continue
                sb = sub.bounds
                for other in list(supported_ids):
                    ob = shells[other].bounds
                    touches = all(sb[0, axis] <= ob[1, axis] + 0.4 and ob[0, axis] <= sb[1, axis] + 0.4 for axis in range(3))
                    if touches:
                        supported_ids.add(idx)
                        changed = True
                        break
        outer_idx = int(np.argmax([float(s.extents.prod()) for s in shells]))
        outer_bounds = shells[outer_idx].bounds
        for idx, sub in enumerate(shells):
            if len(sub.faces) < 4 or float(sub.area) < 4.0:
                continue
            sb = sub.bounds
            inside = bool(
                np.all(sb[0] > outer_bounds[0] + 0.1) and np.all(sb[1] < outer_bounds[1] - 0.1)
            )
            if inside and sub.volume < 0:
                findings.append(
                    _attach_meta(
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
                )
            elif idx not in supported_ids and float(sb[0, 2]) > z_min + 0.6:
                findings.append(
                    _attach_meta(
                        {
                            "id": f"{part_name}:floating_region:{idx}",
                            "part": part_name,
                            "category": "floating_region",
                            "severity": "error",
                            "evidence_class": "measured_geometry",
                            "toolpath_verified": False,
                            "measured": {
                                "floating_z_min_mm": round(float(sb[0, 2]), 2),
                                "bed_z_min_mm": round(z_min, 2),
                                "extents_mm": [round(float(v), 2) for v in sub.extents],
                            },
                            "summary": f"Disconnected floating component starts at Z={float(sb[0, 2]):.2f} mm above bed without solid support.",
                            "region": _region_from_points(np.asarray(sub.vertices)),
                            "recommendation": "Merge into main body, seat onto build plate, or enable supports.",
                        }
                    )
                )

    # 4 & 5 & 7 & 8. Spatially targeted thickness (surface + pocket/socket/internal-corner probing)
    rng = np.random.default_rng(7)
    sample_n = min(max(int(samples), 80), max(len(faces), 1))
    pts, face_idx = trimesh.sample.sample_surface(mesh, sample_n, seed=rng)
    # Targeted extra probes on interior faces (sockets, holes, cuts, vertical walls inside XY envelope)
    xy_center = (bounds[0, :2] + bounds[1, :2]) * 0.5
    xy_half = np.maximum((bounds[1, :2] - bounds[0, :2]) * 0.5, 1.0)
    rel_xy = np.abs(centroids[:, :2] - xy_center) / xy_half
    pocket_mask = (np.max(rel_xy, axis=1) < 0.72) & (np.abs(normals[:, 2]) < 0.55)
    pocket_indices = np.flatnonzero(pocket_mask)
    if len(pocket_indices):
        extra_n = min(len(pocket_indices), max(60, sample_n // 2))
        chosen = pocket_indices[rng.choice(len(pocket_indices), size=extra_n, replace=False)]
        pts = np.vstack([pts, centroids[chosen]])
        face_idx = np.concatenate([face_idx, chosen])
    inward = -normals[face_idx]
    origins_in = pts + inward * 0.02
    try:
        locs_in, ray_idx_in, hit_faces = mesh.ray.intersects_location(origins_in, inward, multiple_hits=False)
        # A ray escaping through an adjacent bevel measures distance to the edge,
        # not wall thickness. Require an opposing surface within 45 degrees.
        opposing = np.einsum("ij,ij->i", inward[ray_idx_in], normals[hit_faces]) >= math.sqrt(.5)
        locs_in, ray_idx_in = locs_in[opposing], ray_idx_in[opposing]
    except Exception:
        locs_in, ray_idx_in = np.empty((0, 3)), np.empty((0,), dtype=int)

    min_wall = None
    if len(locs_in):
        dists_in = np.linalg.norm(locs_in - origins_in[ray_idx_in], axis=1) + 0.02
        min_wall = round(float(dists_in.min()), 4)
        hit_pts = pts[ray_idx_in]

        thin_mask = dists_in < thin_limit
        if np.any(thin_mask):
            thin_pts = hit_pts[thin_mask]
            min_idx = int(np.argmin(dists_in[thin_mask]))
            min_thick = float(dists_in[thin_mask][min_idx])
            cluster = _cluster_near(thin_pts, thin_pts[min_idx], radius_mm=10.0)
            feasibility = (
                "unprintable_below_nozzle"
                if min_thick < unprintable_limit
                else ("variable_width_only" if min_thick < nozzle_limit else "single_perimeter")
            )
            findings.append(
                _attach_meta(
                    {
                        "id": f"{part_name}:thin_features",
                        "part": part_name,
                        "category": "thin_features",
                        "severity": "error" if min_thick < unprintable_limit else "warn",
                        "evidence_class": "measured_geometry",
                        "toolpath_verified": False,
                        "extrusion_feasibility": feasibility,
                        "measured": {
                            "min_thickness_mm": round(min_thick, 3),
                            "thin_samples": int(np.sum(thin_mask)),
                            "threshold_mm": round(thin_limit, 2),
                            "nozzle_min_mm": round(unprintable_limit, 3),
                        },
                        "summary": (
                            f"Localized thin region down to {min_thick:.2f} mm ({feasibility}; "
                            f"{int(np.sum(thin_mask))} of {len(dists_in)} rays below {thin_limit:.2f} mm)."
                        ),
                        "region": _region_from_points(cluster),
                        "recommendation": "Thicken the wall if structural, or verify perimeter slicing.",
                    }
                )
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

    # Exposed horizontal upward surface metrics for adaptive ironing decisions
    up_mask = (normals[:, 2] >= 0.99999) & (tri_z_max > z_min + 0.4)
    topmost_mask = up_mask & (tri_z_max >= z_max - .02)
    below = np.flatnonzero(up_mask & ~topmost_mask)
    exposed = topmost_mask.copy()
    if len(below):
        # Weight a bounded, deterministic area sample to exclude covered ledges.
        rng = np.random.default_rng(41)
        areas = mesh.area_faces[below]
        ids = below if len(below) <= 256 else rng.choice(below, size=256, p=areas/areas.sum())
        try:
            starts = centroids[ids] + np.array([0., 0., .01])
            visible = ~mesh.ray.intersects_any(starts, np.tile([0., 0., 1.], (len(ids), 1)))
            if len(below) <= 256:
                exposed[ids[visible]] = True
            extra = float(visible.mean()*areas.sum()) if len(below) > 256 else 0.
        except (ImportError, ValueError, RuntimeError):
            extra = 0.
    else:
        extra = 0.
    exposed_top_area = float(mesh.area_faces[exposed].sum()) + extra
    topmost_area = float(mesh.area_faces[topmost_mask].sum()) if np.any(topmost_mask) else 0.0

    return {
        "part": part_name,
        "component_id": comp_id,
        "geometry_revision": geometry_revision,
        "nozzle_mm": nozzle,
        "manufacturing_settings": mfg_meta,
        "toolpath_verified": False,
        "findings": findings,
        "minimum_sampled_wall_mm": min_wall,
        "surface_metrics": {
            "exposed_horizontal_top_area_mm2": round(exposed_top_area, 2),
            "topmost_horizontal_area_mm2": round(topmost_area, 2),
            "topmost_z_mm": round(z_max, 3),
            "bed_contact_area_mm2": round(bed_area, 2),
            "overhang_threshold_deg": overhang_deg,
            "overhang_confidence": overhang_conf,
            "angle_convention": "degrees_from_horizontal_0_flat_90_vertical",
        },
        "note": "Measured geometry and inferred manufacturing risks only; not a verified slicer toolpath.",
    }


def math_cos_40() -> float:
    return 0.766044443118978
