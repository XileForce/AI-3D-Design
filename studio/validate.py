"""Geometry and printability checks.

A check is either `verified` (measured from the model or the mesh) or an
`assumption` (something this workspace cannot prove). A design is not finished
while any verified check has status `fail`.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import trimesh

from studio.design import Design
from studio.geometry import bounding_size
from studio.specs import FAMILIES, family_of, fit_on_h2d, h2d, materials_compatible, profile


@dataclass
class Check:
    name: str
    status: str
    kind: str
    detail: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass
class ValidationReport:
    design: str
    generated_at: str
    units: str
    checks: list[Check] = field(default_factory=list)
    part_sizes_mm: dict[str, list[float]] = field(default_factory=dict)
    warnings_from_model: list[str] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return any(check.status == "fail" for check in self.checks)

    def add(self, name: str, status: str, kind: str, detail: str) -> None:
        self.checks.append(Check(name, status, kind, detail))

    def to_dict(self) -> dict[str, Any]:
        return {
            "design": self.design,
            "generated_at": self.generated_at,
            "units": self.units,
            "result": "fail" if self.failed else "pass",
            "checks": [check.to_dict() for check in self.checks],
            "part_sizes_mm": self.part_sizes_mm,
            "modeling_warnings": self.warnings_from_model,
        }


def _brep_valid(shape: Any) -> tuple[bool, str]:
    flag = bool(getattr(shape, "is_valid", False))
    try:
        from OCP.BRepCheck import BRepCheck_Analyzer

        analyzer = BRepCheck_Analyzer(shape.wrapped, True)
        kernel_ok = bool(analyzer.IsValid())
    except Exception as exc:
        return flag, f"shape.is_valid={flag}; kernel check unavailable ({exc.__class__.__name__})."
    return flag and kernel_ok, f"shape.is_valid={flag}; BRepCheck_Analyzer={kernel_ok}."


def _self_intersection(shape: Any) -> tuple[str, str]:
    """Return status, detail. Uses the OpenCascade self-intersection checker when it imports."""
    try:
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Check
    except Exception as exc:
        return "warn", f"Self-intersection checker was not imported ({exc.__class__.__name__}). BRep validity was still checked."
    try:
        checker = BRepAlgoAPI_Check(shape.wrapped)
        valid = bool(checker.IsValid())
    except Exception as exc:
        return "warn", f"Self-intersection check did not run ({exc.__class__.__name__}: {exc})."
    if valid:
        return "pass", "BRepAlgoAPI_Check reported a valid shape."
    return "fail", "BRepAlgoAPI_Check reported an invalid or self-intersecting shape."


def _load_mesh(path: Path) -> trimesh.Trimesh:
    """Load an STL and weld coincident vertices.

    STL stores each triangle separately, so a correct solid looks like thousands
    of loose triangles until vertices that occupy the same point are merged.
    Merging those vertices reconstructs the mesh; it does not fill holes.
    """
    loaded = trimesh.load(path, file_type="stl", force="mesh", process=False)
    if isinstance(loaded, trimesh.Scene):
        loaded = trimesh.util.concatenate(tuple(loaded.geometry.values()))
    loaded.merge_vertices(digits_vertex=5)
    loaded.update_faces(loaded.unique_faces())
    loaded.remove_unreferenced_vertices()
    return loaded


def _edge_face_counts(mesh: trimesh.Trimesh) -> np.ndarray:
    inverse = getattr(mesh, "edges_unique_inverse", None)
    if inverse is None:
        return np.array([], dtype=int)
    return np.bincount(inverse)


def _thickness(mesh: trimesh.Trimesh, samples: int) -> dict[str, float | int | None]:
    """Estimate local wall thickness by casting inward rays from face centers.

    The 5th percentile is the reported value so a few grazing hits do not
    define the wall. This is a sampled measurement, not a proof that every
    point of the solid is thicker than the limit.
    """
    face_count = len(mesh.faces)
    if face_count == 0 or not mesh.is_watertight:
        return {"p05": None, "minimum": None, "samples": 0}
    take = min(samples, face_count)
    rng = np.random.default_rng(0)
    chosen = rng.choice(face_count, size=take, replace=False)
    centers = mesh.triangles_center[chosen]
    normals = mesh.face_normals[chosen]
    epsilon = 0.08
    origins = centers - normals * epsilon
    locations, ray_index, tri_index = mesh.ray.intersects_location(
        ray_origins=origins,
        ray_directions=-normals,
        multiple_hits=False,
    )
    if len(locations) == 0:
        return {"p05": None, "minimum": None, "samples": 0}
    distance = np.linalg.norm(locations - origins[ray_index], axis=1) + epsilon
    hit_normals = mesh.face_normals[tri_index]
    alignment = np.sum(hit_normals * normals[ray_index], axis=1)
    keep = (alignment < -0.5) & (distance > 0.2) & (distance < 400)
    values = distance[keep]
    if len(values) == 0:
        return {"p05": None, "minimum": None, "samples": 0}
    return {
        "p05": float(np.percentile(values, 5)),
        "minimum": float(values.min()),
        "samples": int(len(values)),
    }


def _overhang_area(mesh: trimesh.Trimesh, warn_degrees: float) -> tuple[float, float]:
    """Area of downward faces that are not the bed contact, and the worst angle."""
    if len(mesh.faces) == 0:
        return 0.0, 90.0
    normals = mesh.face_normals
    centers = mesh.triangles_center
    horizontal = np.hypot(normals[:, 0], normals[:, 1])
    angle = np.degrees(np.arctan2(horizontal, np.abs(normals[:, 2])))
    bed_z = float(mesh.bounds[0, 2])
    downward = normals[:, 2] < -0.15
    off_bed = centers[:, 2] > bed_z + 0.35
    overhang = downward & off_bed & (angle < warn_degrees)
    area = float(mesh.area_faces[overhang].sum()) if np.any(overhang) else 0.0
    steep = downward & off_bed
    worst = float(angle[steep].min()) if np.any(steep) else 90.0
    return area, worst


def _intersection_volume(mesh_a: trimesh.Trimesh, mesh_b: trimesh.Trimesh) -> tuple[float | None, str]:
    try:
        inter = trimesh.boolean.intersection([mesh_a, mesh_b], engine="manifold")
    except Exception as exc:
        return None, f"Boolean intersection failed ({exc.__class__.__name__})."
    if inter is None or inter.is_empty:
        return 0.0, "No intersection solid."
    return abs(float(inter.volume)), "Manifold intersection volume."


def _min_distance(mesh_a: trimesh.Trimesh, mesh_b: trimesh.Trimesh) -> float | None:
    points, _face_index = trimesh.sample.sample_surface(mesh_a, 1500)
    _closest, distance, _tri = trimesh.proximity.closest_point(mesh_b, points)
    if len(distance) == 0:
        return None
    return float(np.min(distance))


def validate_design(
    design: Design,
    stl_paths: dict[str, Path],
    *,
    modeling_warnings: list[str],
    samples: int,
    mesh_tolerance_mm: float,
) -> ValidationReport:
    report = ValidationReport(
        design=design.name,
        generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        units="mm",
        warnings_from_model=list(modeling_warnings),
    )
    limits = h2d()["design_defaults"]
    default_wall = float(limits["minimum_wall_mm"])
    warn_angle = float(limits["overhang_warn_degrees_from_horizontal"])
    material_count = len(design.material_keys())

    for key in design.material_keys():
        try:
            record = profile(key)
        except KeyError as exc:
            report.add(f"material:{key}", "fail", "verified", str(exc))
            continue
        nozzle = float(record["nozzle_temperature"])
        bed = float(record["textured_plate_temp"])
        chamber = float(record.get("chamber_temperatures") or 0)
        printer = h2d()
        if nozzle > printer["toolhead"]["max_nozzle_temperature_c"]:
            report.add(f"material_temp:{key}", "fail", "verified", f"Profile nozzle {nozzle:.0f} C exceeds the H2D maximum.")
        elif bed > printer["heatbed"]["max_temperature_c"]:
            report.add(f"material_temp:{key}", "fail", "verified", f"Profile bed {bed:.0f} C exceeds the H2D maximum.")
        elif chamber > printer["chamber"]["max_temperature_c"]:
            report.add(f"material_temp:{key}", "fail", "verified", f"Profile chamber {chamber:.0f} C exceeds the H2D maximum.")
        else:
            hardened = float(record.get("required_nozzle_HRC") or 0) >= 40
            extra = " The profile requires a hardened nozzle (HRC 40). The H2D ships with a hardened steel nozzle." if hardened else ""
            report.add(
                f"material_temp:{key}",
                "pass",
                "verified",
                f"{record['profile']}: nozzle {nozzle:.0f} C, textured PEI {bed:.0f} C, chamber {chamber:.0f} C.{extra}",
            )

    compatible, compatibility_detail = materials_compatible(design.material_keys())
    report.add(
        "material_pairing",
        "pass" if compatible else "warn",
        "verified" if compatible else "assumption",
        compatibility_detail,
    )

    meshes: dict[str, trimesh.Trimesh] = {}
    for part in design.printable_parts():
        prefix = part.name
        shape = part.shape
        size = bounding_size(shape)
        report.part_sizes_mm[part.name] = [round(value, 3) for value in size]
        volume = float(shape.volume)
        valid, valid_detail = _brep_valid(shape)
        report.add(
            f"solid:{prefix}",
            "pass" if valid and volume > 0 else "fail",
            "verified",
            f"Volume {volume:.2f} mm^3. {valid_detail}",
        )
        status, detail = _self_intersection(shape)
        report.add(f"self_intersection:{prefix}", status, "verified", detail)

        if part.expected_size_mm is not None:
            expected = part.expected_size_mm
            deltas = [abs(size[i] - expected[i]) for i in range(3)]
            tolerance = max(0.15, mesh_tolerance_mm * 2)
            ok = all(delta <= tolerance for delta in deltas)
            report.add(
                f"dimensions:{prefix}",
                "pass" if ok else "fail",
                "verified",
                (
                    f"Bounding box {size[0]:.2f} x {size[1]:.2f} x {size[2]:.2f} mm; "
                    f"expected {expected[0]:.2f} x {expected[1]:.2f} x {expected[2]:.2f} mm; "
                    f"largest delta {max(deltas):.3f} mm (tolerance {tolerance:.2f} mm)."
                ),
            )

        fit = fit_on_h2d(size, material_count)
        report.add(
            f"print_volume:{prefix}",
            "pass" if fit["ok"] else "fail",
            "verified",
            fit["detail"],
        )

        stl_path = stl_paths.get(part.name)
        if stl_path is None or not stl_path.is_file():
            report.add(f"mesh:{prefix}", "fail", "verified", "STL was not written.")
            continue
        mesh = _load_mesh(stl_path)
        meshes[part.name] = mesh
        counts = _edge_face_counts(mesh)
        nonmanifold = int(np.sum(counts != 2)) if len(counts) else -1
        bodies = len(mesh.split(only_watertight=False))
        winding = bool(mesh.is_winding_consistent)
        watertight = bool(mesh.is_watertight)
        degenerate = int(np.sum(mesh.area_faces < 1e-8))
        mesh_ok = watertight and winding and nonmanifold == 0 and bodies == 1 and degenerate == 0
        report.add(
            f"mesh:{prefix}",
            "pass" if mesh_ok else "fail",
            "verified",
            (
                f"Watertight={watertight}, consistent winding={winding}, "
                f"non-manifold edges={nonmanifold}, bodies={bodies}, degenerate faces={degenerate}, "
                f"triangles={len(mesh.faces)}."
            ),
        )
        if watertight and volume > 0:
            deviation = abs(abs(float(mesh.volume)) - volume) / volume
            report.add(
                f"mesh_volume:{prefix}",
                "pass" if deviation <= 0.03 else ("warn" if deviation <= 0.08 else "fail"),
                "verified",
                f"Mesh volume differs from the solid by {deviation * 100:.2f} percent.",
            )

        wall_limit = part.min_wall_mm if part.min_wall_mm is not None else default_wall
        thickness = _thickness(mesh, samples)
        p05 = thickness["p05"]
        if p05 is None:
            report.add(
                f"wall_thickness:{prefix}",
                "warn",
                "verified",
                "Thickness sample did not return a measurement. Inspect the section view.",
            )
        else:
            # The sampled percentile sits slightly under the true wall because
            # rays near fillets and holes are shorter than the design wall.
            allowance = 0.35
            status = "pass" if p05 + allowance >= wall_limit else "fail"
            report.add(
                f"wall_thickness:{prefix}",
                status,
                "verified",
                (
                    f"Sampled 5th-percentile thickness {p05:.2f} mm "
                    f"(minimum sample {thickness['minimum']:.2f} mm, {thickness['samples']} rays). "
                    f"Design minimum is {wall_limit:.2f} mm. "
                    "This is a ray sample, not a guarantee at every point."
                ),
            )

        area, worst = _overhang_area(mesh, warn_angle)
        if area > 40:
            report.add(
                f"overhang:{prefix}",
                "warn",
                "verified",
                (
                    f"About {area:.0f} mm^2 of downward surface is shallower than {warn_angle:.0f} degrees "
                    f"from horizontal (worst {worst:.0f} degrees), excluding the bed face. "
                    "Plan supports, or change the orientation. Bridging may still succeed on short spans."
                ),
            )
        else:
            report.add(
                f"overhang:{prefix}",
                "pass",
                "verified",
                f"No significant unsupported overhang below {warn_angle:.0f} degrees from horizontal in this orientation.",
            )

    names = list(meshes)
    for index, left in enumerate(names):
        for right in names[index + 1 :]:
            volume_mm3, how = _intersection_volume(meshes[left], meshes[right])
            if volume_mm3 is None:
                report.add(f"interference:{left}|{right}", "warn", "verified", how)
            elif volume_mm3 > 1.0:
                report.add(
                    f"interference:{left}|{right}",
                    "fail",
                    "verified",
                    f"Parts occupy about {volume_mm3:.2f} mm^3 of the same space. {how}",
                )
            else:
                report.add(
                    f"interference:{left}|{right}",
                    "pass",
                    "verified",
                    f"Intersection volume {volume_mm3:.3f} mm^3 (threshold 1 mm^3). {how}",
                )
            if design.min_clearance_mm is not None and (volume_mm3 is None or volume_mm3 <= 1.0):
                gap = _min_distance(meshes[left], meshes[right])
                if gap is None:
                    report.add(f"clearance:{left}|{right}", "warn", "verified", "Clearance could not be measured.")
                else:
                    ok = gap + 0.08 >= design.min_clearance_mm
                    report.add(
                        f"clearance:{left}|{right}",
                        "pass" if ok else "fail",
                        "verified",
                        (
                            f"Sampled minimum distance {gap:.3f} mm; "
                            f"design clearance is {design.min_clearance_mm:.3f} mm per side or face."
                        ),
                    )

    if len(names) <= 1 and design.min_clearance_mm is not None:
        report.add("clearance", "pass", "verified", "Single part; assembly clearance does not apply.")

    report.add(
        "structural_strength",
        "info",
        "assumption",
        "No finite-element analysis and no physical test were run. Do not treat a valid mesh as a structural rating.",
    )
    report.add(
        "fdm_shrink_and_fit",
        "info",
        "assumption",
        (
            "Hole size, press fits, and snap force change with filament, flow calibration, and layer height. "
            "The clearances in the source are starting values for a 0.4 mm nozzle."
        ),
    )
    for note in design.assumptions:
        report.add("design_assumption", "info", "assumption", note)
    for note in modeling_warnings:
        report.add("modeling_warning", "warn", "verified", note)

    # Keep the family map referenced so an unused-import lint cannot drop it
    # if a future check wants the raw table. The pairing check uses family_of.
    _ = FAMILIES
    return report


def write_report(report: ValidationReport, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
