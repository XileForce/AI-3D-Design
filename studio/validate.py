"""Geometry and printability checks.

Each check is one of:

- verified: measured from the CAD solid or an exact boolean
- estimated: sampled or otherwise approximate
- skipped: the check did not run
- assumption: something this workspace cannot prove

A skipped critical check is not a pass. Geometry validation does not rate
strength and does not promise that a print will succeed.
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
from studio.readiness import classify_checks
from studio.specs import FAMILIES, family_of, fit_on_h2d, h2d, materials_compatible, profile


@dataclass
class Check:
    name: str
    status: str
    kind: str
    detail: str
    critical: bool = False

    def to_dict(self) -> dict[str, str | bool]:
        return asdict(self)


@dataclass
class ValidationReport:
    design: str
    generated_at: str
    units: str
    checks: list[Check] = field(default_factory=list)
    part_sizes_mm: dict[str, list[float]] = field(default_factory=dict)
    printable_dimensions_mm: dict[str, list[float]] = field(default_factory=dict)
    assembled_dimensions_mm: list[float] | None = None
    printability_findings: list[dict[str, Any]] = field(default_factory=list)
    warnings_from_model: list[str] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return any(check.status == "fail" for check in self.checks)

    def add(self, name: str, status: str, kind: str, detail: str, *, critical: bool = False) -> None:
        self.checks.append(Check(name, status, kind, detail, critical))

    @property
    def readiness(self) -> str:
        return classify_checks([check.to_dict() for check in self.checks])

    @property
    def publishable(self) -> bool:
        return self.readiness in {
            "VALIDATED_WITH_WARNINGS",
            "GEOMETRY_VALIDATED",
            "SLICE_VERIFIED",
            "PHYSICALLY_TESTED",
        }

    def to_dict(self) -> dict[str, Any]:
        readiness = self.readiness
        return {
            "design": self.design,
            "generated_at": self.generated_at,
            "units": self.units,
            "result": "fail" if not self.publishable else "pass",
            "readiness": readiness,
            "checks": [check.to_dict() for check in self.checks],
            "part_sizes_mm": self.part_sizes_mm,
            "printable_dimensions_mm": self.printable_dimensions_mm,
            "assembled_dimensions_mm": self.assembled_dimensions_mm,
            "printability_findings": self.printability_findings,
            "modeling_warnings": self.warnings_from_model,
            "note": (
                "A passing geometry report is not a structural rating and does not "
                "guarantee that the part will print or survive use."
            ),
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


def _load_mesh(path: Path) -> tuple[trimesh.Trimesh, int]:
    """Load an STL and weld coincident vertices.

    STL stores each triangle separately, so a correct solid looks like thousands
    of loose triangles until vertices that occupy the same point are merged.
    Merging those vertices reconstructs the mesh; it does not fill holes.
    The returned count is duplicate faces removed after welding.
    """
    loaded = trimesh.load(path, file_type="stl", force="mesh", process=False)
    if isinstance(loaded, trimesh.Scene):
        loaded = trimesh.util.concatenate(tuple(loaded.geometry.values()))
    loaded.merge_vertices(digits_vertex=5)
    unique = loaded.unique_faces()
    duplicates = int(unique.size - int(np.count_nonzero(unique))) if unique.size else 0
    loaded.update_faces(unique)
    loaded.remove_unreferenced_vertices()
    return loaded, duplicates


def _edge_face_counts(mesh: trimesh.Trimesh) -> np.ndarray:
    inverse = getattr(mesh, "edges_unique_inverse", None)
    if inverse is None:
        return np.array([], dtype=int)
    return np.bincount(inverse)


def _targeted_faces(mesh: trimesh.Trimesh, samples: int) -> np.ndarray:
    """Face indices biased toward small faces and short edges.

    A uniform sample can miss a thin rib or a hole wall. The extra indices are
    still a sample, not a measurement of every point.
    """
    face_count = len(mesh.faces)
    rng = np.random.default_rng(0)
    take = min(samples, face_count)
    chosen = set(int(index) for index in rng.choice(face_count, size=take, replace=False))
    areas = mesh.area_faces
    small_count = max(1, min(face_count, max(samples // 5, face_count // 20)))
    for index in np.argsort(areas)[:small_count]:
        chosen.add(int(index))
    try:
        if len(mesh.edges_unique) > 0:
            lengths = mesh.edges_unique_length
            short_count = max(1, len(lengths) // 20)
            short_edges = np.argsort(lengths)[:short_count]
            edge_faces = mesh.edges_face
            for edge_index in short_edges:
                for face_index in edge_faces[int(edge_index)]:
                    if face_index >= 0:
                        chosen.add(int(face_index))
    except Exception:
        # The uniform sample and the small-face sample still run.
        pass
    cap = min(face_count, max(samples * 2, take))
    ordered = np.array(sorted(chosen), dtype=int)
    if len(ordered) > cap:
        ordered = ordered[:cap]
    return ordered


def _thickness(mesh: trimesh.Trimesh, samples: int) -> dict[str, float | int | None]:
    """Estimate local wall thickness with inward rays.

    Reports the minimum, the 5th percentile, and the median of accepted hits.
    The 5th percentile is what the pass/fail comparison uses, so a few grazing
    hits do not define the wall. This remains an estimate.
    """
    empty = {"p05": None, "p50": None, "minimum": None, "samples": 0, "below_limit": 0}
    face_count = len(mesh.faces)
    if face_count == 0 or not mesh.is_watertight:
        return empty
    chosen = _targeted_faces(mesh, samples)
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
        return empty
    distance = np.linalg.norm(locations - origins[ray_index], axis=1) + epsilon
    hit_normals = mesh.face_normals[tri_index]
    alignment = np.sum(hit_normals * normals[ray_index], axis=1)
    keep = (alignment < -0.5) & (distance > 0.2) & (distance < 400)
    values = distance[keep]
    if len(values) == 0:
        return empty
    return {
        "p05": float(np.percentile(values, 5)),
        "p50": float(np.percentile(values, 50)),
        "minimum": float(values.min()),
        "samples": int(len(values)),
        "values": values,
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


def _orient_mesh(mesh: trimesh.Trimesh, rotation_deg: tuple[float, float, float]) -> trimesh.Trimesh:
    """Copy the mesh into its print pose and seat the lowest point on Z=0."""
    rx, ry, rz = (float(value) for value in rotation_deg)
    if abs(rx) < 1e-9 and abs(ry) < 1e-9 and abs(rz) < 1e-9:
        return mesh
    transform = trimesh.transformations.euler_matrix(
        np.radians(rx), np.radians(ry), np.radians(rz), axes="sxyz"
    )
    posed = mesh.copy()
    posed.apply_transform(transform)
    posed.apply_translation([0.0, 0.0, -float(posed.bounds[0, 2])])
    return posed


def _interference_limit(volume_a: float, volume_b: float) -> float:
    """Scale-aware overlap allowance for parts that were not declared to touch.

    A fixed 1 mm^3 allowance is loose on a small pin and arbitrary on a large
    enclosure. The allowance is 0.001 percent of the smaller solid, clamped
    to 0.05–2 mm^3.
    """
    smaller = min(abs(volume_a), abs(volume_b))
    return float(max(0.05, min(2.0, smaller * 1e-5)))


def _cad_intersection_volume(shape_a: Any, shape_b: Any) -> tuple[float | None, str]:
    try:
        common = shape_a.intersect(shape_b)
    except Exception as exc:
        return None, f"CAD intersection did not run ({exc.__class__.__name__})."
    if common is None:
        return 0.0, "Exact CAD intersection is empty."
    try:
        volume = abs(float(common.volume))
    except Exception as exc:
        return None, f"CAD intersection has no solid volume ({exc.__class__.__name__})."
    return volume, "Exact CAD boolean intersection."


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

        stl_path = stl_paths.get(part.name)
        if stl_path is None or not stl_path.is_file():
            report.add(f"mesh:{prefix}", "fail", "verified", "STL was not written.", critical=True)
            continue
        mesh, duplicates = _load_mesh(stl_path)
        meshes[part.name] = mesh
        print_mesh = _orient_mesh(mesh, part.print_rotation_deg)
        print_size = tuple(float(value) for value in print_mesh.extents)
        report.printable_dimensions_mm[part.name] = [round(value, 3) for value in print_size]
        fit = fit_on_h2d(print_size, material_count)
        rotation = tuple(float(value) for value in part.print_rotation_deg)
        pose = (
            "Print rotation is 0, 0, 0 degrees, so this is the assembly pose."
            if all(abs(value) < 1e-9 for value in rotation)
            else f"Checked after print rotation {rotation[0]:.1f}, {rotation[1]:.1f}, {rotation[2]:.1f} degrees, seated on Z=0."
        )
        report.add(
            f"print_volume:{prefix}",
            "pass" if fit["ok"] else "fail",
            "verified",
            f"{fit['detail']} {pose} Print size {print_size[0]:.2f} x {print_size[1]:.2f} x {print_size[2]:.2f} mm.",
        )
        counts = _edge_face_counts(mesh)
        nonmanifold = int(np.sum(counts != 2)) if len(counts) else -1
        bodies = len(mesh.split(only_watertight=False))
        winding = bool(mesh.is_winding_consistent)
        watertight = bool(mesh.is_watertight)
        degenerate = int(np.sum(mesh.area_faces < 1e-8))
        bodies_ok = bodies == 1 or part.allow_separate_bodies
        mesh_ok = watertight and winding and nonmanifold == 0 and bodies_ok and degenerate == 0
        duplicate_note = f" Duplicate faces removed after welding: {duplicates}." if duplicates else ""
        report.add(
            f"mesh:{prefix}",
            "pass" if mesh_ok else "fail",
            "verified",
            (
                f"Watertight={watertight}, consistent winding={winding}, "
                f"non-manifold edges={nonmanifold}, bodies={bodies}, degenerate faces={degenerate}, "
                f"triangles={len(mesh.faces)}.{duplicate_note}"
            ),
            critical=True,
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
                "skipped",
                "skipped",
                "Thickness sample did not return a measurement. This check was not treated as a pass.",
                critical=True,
            )
        else:
            # Rays near fillets and holes are shorter than the design wall.
            allowance = 0.35
            values = thickness.get("values")
            median = float(thickness["p50"])
            compared = float(p05)
            if values is not None and len(values) >= 20 and median > 0:
                # Drop rays that only graze a chamfer or a hole lip. Those hits
                # are reported as the minimum, and they are not the wall.
                core = values[values >= median * 0.75]
                if len(core) >= 10:
                    compared = float(np.percentile(core, 5))
            status = "pass" if compared + allowance >= wall_limit else "fail"
            extra = ""
            if status == "pass" and float(thickness["minimum"]) + allowance < wall_limit:
                status = "warn"
                extra = (
                    " The thinnest targeted rays are below the design minimum. "
                    "That can be a chamfer, a hole edge, or a real thin feature."
                )
            report.add(
                f"wall_thickness:{prefix}",
                status,
                "estimated",
                (
                    f"Sampled minimum {thickness['minimum']:.2f} mm, "
                    f"5th percentile {float(p05):.2f} mm, "
                    f"wall comparison {compared:.2f} mm, median {median:.2f} mm, "
                    f"{thickness['samples']} accepted rays. Design minimum is {wall_limit:.2f} mm. "
                    "This is a ray sample, not a measurement of every point."
                    + extra
                ),
            )

        from studio.printability import analyze_printability

        printability = analyze_printability(
            print_mesh,
            nozzle_mm=float(limits["default_nozzle_mm"]),
            samples=min(max(samples, 180), 400),
            part_name=part.name,
        )
        report.printability_findings.extend(printability.get("findings") or [])
        area, worst = _overhang_area(print_mesh, warn_angle)
        if area > 40:
            report.add(
                f"overhang:{prefix}",
                "warn",
                "estimated",
                (
                    f"About {area:.0f} mm^2 of downward surface is shallower than {warn_angle:.0f} degrees "
                    f"from horizontal (worst {worst:.0f} degrees), excluding the bed face. {pose} "
                    "This is a heuristic. Plan supports, or change the print rotation. "
                    "It does not by itself mean the slicer must enable supports."
                ),
            )
        else:
            report.add(
                f"overhang:{prefix}",
                "pass",
                "estimated",
                (
                    f"No significant unsupported overhang below {warn_angle:.0f} degrees from horizontal "
                    f"in the print pose. {pose}"
                ),
            )

    shapes = {part.name: part.shape for part in design.printable_parts()}
    if len(shapes) == 1:
        only = next(iter(shapes.values())).bounding_box()
        report.assembled_dimensions_mm = [
            round(float(only.max.X - only.min.X), 3),
            round(float(only.max.Y - only.min.Y), 3),
            round(float(only.max.Z - only.min.Z), 3),
        ]
    elif len(shapes) > 1:
        boxes = [shape.bounding_box() for shape in shapes.values()]
        span = (
            max(box.max.X for box in boxes) - min(box.min.X for box in boxes),
            max(box.max.Y for box in boxes) - min(box.min.Y for box in boxes),
            max(box.max.Z for box in boxes) - min(box.min.Z for box in boxes),
        )
        report.assembled_dimensions_mm = [round(float(v), 3) for v in span]
        assembly_fit = fit_on_h2d(span, material_count)
        parts_fit = all(
            check.status == "pass" for check in report.checks if check.name.startswith("print_volume:")
        )
        if assembly_fit["ok"]:
            report.add(
                "assembly_fit",
                "pass",
                "verified",
                "Combined assembly envelope: " + assembly_fit["detail"],
            )
        elif parts_fit:
            report.add(
                "assembly_fit",
                "pass",
                "verified",
                (
                    f"Assembled envelope ({span[0]:.1f} x {span[1]:.1f} x {span[2]:.1f} mm) exceeds a single H2D build volume, "
                    "but every component is independently printable within the H2D volume."
                ),
            )
        else:
            report.add(
                "assembly_fit",
                "fail",
                "verified",
                "Combined assembly envelope: " + assembly_fit["detail"],
            )

    declared = {tuple(sorted(pair)) for pair in design.intentional_contacts}
    names = list(meshes)
    for index, left in enumerate(names):
        for right in names[index + 1 :]:
            pair = tuple(sorted((left, right)))
            volume_mm3, how = _cad_intersection_volume(shapes[left], shapes[right])
            kind = "verified"
            if volume_mm3 is None:
                volume_mm3, how = _intersection_volume(meshes[left], meshes[right])
                kind = "estimated"
            if pair in declared:
                limit = float(design.contact_overlap_mm3)
                limit_note = f"declared contact allowance {limit:.2f} mm^3"
            else:
                limit = _interference_limit(float(shapes[left].volume), float(shapes[right].volume))
                limit_note = f"scale-aware allowance {limit:.3f} mm^3"
            if volume_mm3 is None:
                report.add(
                    f"interference:{left}|{right}",
                    "skipped",
                    "skipped",
                    how + " This check was not treated as a pass.",
                    critical=True,
                )
            elif volume_mm3 > limit:
                report.add(
                    f"interference:{left}|{right}",
                    "fail",
                    kind,
                    f"Parts occupy about {volume_mm3:.2f} mm^3 of the same space ({limit_note}). {how}",
                    critical=True,
                )
            else:
                contact = " Declared intentional contact." if pair in declared else ""
                report.add(
                    f"interference:{left}|{right}",
                    "pass",
                    kind,
                    f"Intersection volume {volume_mm3:.3f} mm^3 ({limit_note}). {how}{contact}",
                )
            clearance_limit = limit if volume_mm3 is not None else None
            if design.min_clearance_mm is not None and clearance_limit is not None and volume_mm3 <= clearance_limit:
                gap = _min_distance(meshes[left], meshes[right])
                allowance = max(0.08, mesh_tolerance_mm * 4)
                if gap is None:
                    report.add(
                        f"clearance:{left}|{right}",
                        "skipped",
                        "skipped",
                        "Clearance could not be measured. This check was not treated as a pass.",
                        critical=True,
                    )
                else:
                    ok = gap + allowance >= design.min_clearance_mm
                    report.add(
                        f"clearance:{left}|{right}",
                        "pass" if ok else "fail",
                        "estimated",
                        (
                            f"Sampled minimum distance {gap:.3f} mm; "
                            f"design clearance is {design.min_clearance_mm:.3f} mm. "
                            f"Sampling allowance {allowance:.2f} mm, from the mesh tolerance."
                        ),
                    )

    if len(names) <= 1 and design.min_clearance_mm is not None:
        report.add("clearance", "pass", "verified", "Single part; assembly clearance does not apply.")

    from studio.functional import check_functional_requirements

    check_functional_requirements(design, report)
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
