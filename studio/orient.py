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


def _pose_matrix(mesh: trimesh.Trimesh, matrix: np.ndarray) -> trimesh.Trimesh:
    posed = mesh.copy()
    posed.apply_transform(matrix)
    posed.apply_translation([0.0, 0.0, -float(posed.bounds[0, 2])])
    return posed


def _planar_face_poses(mesh: trimesh.Trimesh, existing_rotations: list[np.ndarray]) -> list[tuple[str, np.ndarray, list[float]]]:
    """Discover significant planar face normals and build poses seating them onto Z=0."""
    total_area = max(float(mesh.area), 1e-6)
    min_area = max(50.0, total_area * 0.05)
    normals = np.asarray(mesh.face_normals, dtype=float)
    areas = np.asarray(mesh.area_faces, dtype=float)
    buckets: dict[tuple[int, int, int], list[Any]] = {}
    for n, a in zip(normals, areas):
        key = (int(round(n[0] * 10)), int(round(n[1] * 10)), int(round(n[2] * 10)))
        if key not in buckets:
            buckets[key] = [n * a, float(a)]
        else:
            buckets[key][0] = buckets[key][0] + n * a
            buckets[key][1] += float(a)

    significant = sorted((item for item in buckets.values() if item[1] >= min_area), key=lambda x: x[1], reverse=True)
    poses: list[tuple[str, np.ndarray, list[float]]] = []
    down = np.array([0.0, 0.0, -1.0], dtype=float)
    idx = 0
    for vec_sum, _area in significant[:6]:
        norm = np.linalg.norm(vec_sum)
        if norm < 1e-6:
            continue
        unit_n = vec_sum / norm
        if np.dot(unit_n, down) > 0.995:
            continue
        mat = trimesh.geometry.align_vectors(unit_n, down)
        # Skip duplicates close to existing rotation matrices
        rot3 = mat[:3, :3]
        if any(np.linalg.norm(rot3 - er) < 0.15 for er in existing_rotations):
            continue
        existing_rotations.append(rot3)
        euler_deg = [round(float(np.degrees(v)), 1) for v in trimesh.transformations.euler_from_matrix(mat, axes="sxyz")]
        poses.append((f"planar_face_{idx}", mat, euler_deg))
        idx += 1
    return poses


def _score_pose(
    *,
    overhang: float,
    worst_deg: float,
    height: float,
    bed_contact: float,
    extents: list[float],
    objective: str,
    support_policy: str,
) -> float:
    """Compute a deterministic lower-is-better manufacturing score for an orientation."""
    support_weight = 1.0
    if support_policy == "strict_support_free":
        support_weight = 10.0
    elif support_policy == "prefer_support_free":
        support_weight = 3.0
    elif support_policy == "dedicated_support_material":
        support_weight = 0.6

    xy_footprint = max(extents[0] * extents[1], 1.0)
    score = overhang * support_weight + height * 0.8 - min(bed_contact, 2000.0) * 0.25
    if objective == "strength":
        score += height * 1.5 - (xy_footprint * 0.02)
    elif objective == "visual_quality":
        score += overhang * 0.5 + (worst_deg * 0.2)
    elif objective == "fastest":
        score += height * 2.5
    elif objective == "precision":
        score += overhang * 1.2 - min(bed_contact, 2500.0) * 0.35
    return round(float(score), 2)


def compare_orientations(
    mesh: trimesh.Trimesh,
    *,
    warn_degrees: float = 40.0,
    objective: str = "balanced",
    support_policy: str = "automatic",
    include_planar_faces: bool = False,
) -> list[dict]:
    rows = []
    seen_rot3: list[np.ndarray] = []
    for name, rotation in CANDIDATES.items():
        rx, ry, rz = rotation
        mat = trimesh.transformations.euler_matrix(np.radians(rx), np.radians(ry), np.radians(rz), axes="sxyz")
        seen_rot3.append(mat[:3, :3])
        posed = _pose_matrix(mesh, mat)
        overhang, worst = _overhang_area(posed, warn_degrees)
        bed_contact = _bed_contact_area(posed)
        extents = [round(float(value), 2) for value in posed.extents]
        rows.append(
            {
                "name": name,
                "rotation_deg": list(rotation),
                "overhang_area_mm2": round(overhang, 1),
                "worst_overhang_deg": round(worst, 1),
                "height_mm": extents[2],
                "bed_contact_mm2": round(bed_contact, 1),
                "extents_mm": extents,
                "objective": objective,
                "support_policy": support_policy,
                "score": _score_pose(
                    overhang=overhang,
                    worst_deg=worst,
                    height=extents[2],
                    bed_contact=bed_contact,
                    extents=extents,
                    objective=objective,
                    support_policy=support_policy,
                ),
                "recommended": False,
                "kind": "estimated",
            }
        )

    if include_planar_faces and len(mesh.faces) > 0:
        for name, mat, euler_deg in _planar_face_poses(mesh, seen_rot3):
            posed = _pose_matrix(mesh, mat)
            overhang, worst = _overhang_area(posed, warn_degrees)
            bed_contact = _bed_contact_area(posed)
            extents = [round(float(value), 2) for value in posed.extents]
            rows.append(
                {
                    "name": name,
                    "rotation_deg": euler_deg,
                    "overhang_area_mm2": round(overhang, 1),
                    "worst_overhang_deg": round(worst, 1),
                    "height_mm": extents[2],
                    "bed_contact_mm2": round(bed_contact, 1),
                    "extents_mm": extents,
                    "objective": objective,
                    "support_policy": support_policy,
                    "score": _score_pose(
                        overhang=overhang,
                        worst_deg=worst,
                        height=extents[2],
                        bed_contact=bed_contact,
                        extents=extents,
                        objective=objective,
                        support_policy=support_policy,
                    ),
                    "recommended": False,
                    "kind": "estimated",
                }
            )

    if rows:
        best_idx = min(range(len(rows)), key=lambda i: rows[i]["score"])
        rows[best_idx]["recommended"] = True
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
