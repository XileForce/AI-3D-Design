"""Geometry-bound evidence shared by planning, staged candidates and final slicing."""
import hashlib
import json
import os
import time
import uuid
from pathlib import Path

import trimesh

from studio.layout import plan_build_plate_layout, check_h2d_nozzle_reach
from studio.orient import compare_orientations, _pose
from studio.printability import analyze_printability, resolve_overhang_threshold_deg

VERSION = "7d3.1"
RISKS = {"horizontal_lip", "shallow_overhang", "floating_region", "bed_contact_stability",
         "enclosed_cavity"}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def obvious_floating(mesh) -> bool:
    """Detect a component sitting above another with a vertical gap.

    This does not use the ray index, so it still runs when that index cannot
    load. It does not replace the full printability screen.
    """
    try:
        from trimesh.graph import connected_components

        groups = connected_components(mesh.face_adjacency)
    except Exception:
        return False
    if len(groups) < 2:
        return False
    spans = []
    for group in groups:
        index = mesh.faces[list(group)].reshape(-1)
        z = mesh.vertices[index, 2]
        spans.append((float(z.min()), float(z.max())))
    spans.sort()
    return any(upper[0] > lower[1] + 0.4 for lower, upper in zip(spans, spans[1:]))


def blockers(report):
    issues = []
    for finding in report["findings"]:
        category = finding["category"]
        # A tall part with a real footprint is an adhesion caution. It does not
        # require support and must not block strict support-free slicing.
        if category == "bed_contact_stability" and finding.get("severity") != "error":
            continue
        if category in RISKS or finding.get("severity") == "error":
            issues.append(category)
    if any(f.get("extrusion_feasibility") == "variable_width_only" for f in report["findings"]):
        issues.append("variable_width_wall_requires_review")
    if report.get("minimum_sampled_wall_mm") is None:
        issues.append("wall_probing_unavailable")
    if _uncovered_unsupported(report.get("findings") or []):
        issues.append("unsupported_horizontal")
    return issues


def _bounds(finding):
    region = finding.get("region") or {}
    box = region.get("bounds_mm")
    if not box or len(box) != 2:
        return None
    return box


def _overlaps(left, right) -> bool:
    if left is None or right is None:
        return False
    for axis in range(3):
        if left[1][axis] < right[0][axis] or right[1][axis] < left[0][axis]:
            return False
    return True


def _uncovered_unsupported(findings) -> bool:
    """A bridge covers only an overlapping region. It does not clear a different overhang."""
    bridges = [_bounds(row) for row in findings if row.get("category") == "printable_bridge"]
    unsupported = [row for row in findings if row.get("category") == "unsupported_horizontal"]
    if not unsupported:
        return False
    for row in unsupported:
        box = _bounds(row)
        if box is None or not any(_overlaps(box, bridge) for bridge in bridges):
            return True
    return False


def assess(project: Path, path: Path, sha, config):
    nozzle, material, layer = config["nozzle_mm"], config["material"], config["layer_height_mm"]
    policy = config.get("support_policy", "automatic")
    objective = config.get("objective", "balanced")
    key = digest([VERSION, sha, nozzle, material, layer, policy, objective, config.get("filament_variant")])
    # The assessment is a deterministic pure function of its key inputs. When
    # STUDIO_SHARED_ASSESSMENT_CACHE is set, the content-addressed cache is
    # shared across projects so identical geometry+config inputs are analyzed
    # once instead of once per project directory.
    shared_root = os.environ.get("STUDIO_SHARED_ASSESSMENT_CACHE")
    if shared_root:
        cache = Path(shared_root) / (key + ".json")
    else:
        cache = project / ".cache" / "assessment" / (key + ".json")
    if cache.is_file():
        try:
            result = json.loads(cache.read_text(encoding="utf8"))
            if result["key"] == key:
                return result
        except (ValueError, KeyError, OSError):
            pass
    start = time.perf_counter()
    meshes = trimesh.load_scene(path).dump()
    if not len(meshes):
        raise ValueError("Manufacturing geometry contains no printable components.")
    angle, _ = resolve_overhang_threshold_deg(material, layer_height_mm=layer, nozzle_mm=nozzle)
    parts, reports, alternatives = [], [], []
    orientation_s = analysis_s = 0.
    for i, mesh in enumerate(meshes):
        name = str(mesh.metadata.get("node") or path.stem)
        if path.suffix.lower() == ".stl":
            name = path.stem
        t = time.perf_counter()
        rows = compare_orientations(mesh, warn_degrees=angle, objective=objective,
                                    support_policy=policy, include_planar_faces=True)
        other = min(rows[1:], key=lambda row: row["score"])
        orientation_s += time.perf_counter() - t
        t = time.perf_counter()
        kwargs = dict(part_name=name, component_id=f"{i}:{name}", nozzle_mm=nozzle, material=material,
                      layer_height_mm=layer, geometry_revision=sha)
        current = analyze_printability(mesh, **kwargs)
        alternative = analyze_printability(_pose(mesh, other["rotation_deg"]), **kwargs)
        analysis_s += time.perf_counter() - t
        current["blockers"] = blockers(current)
        current["bounds_mm"] = mesh.bounds.tolist()
        current["pose"] = rows[0]
        reports.append(current)
        alternatives.append(dict(pose=other, report=alternative, blockers=blockers(alternative)))
        parts.append(dict(name=name, extents_mm=rows[0]["extents_mm"], material=material,
                          brim_support_margin_mm=8.0 if current["blockers"] else 5.0))
    t = time.perf_counter()
    layouts = [plan_build_plate_layout(parts, nozzle_mode="dual_shared")]
    if len(parts) > 1:
        rotated = [dict(p, extents_mm=[p["extents_mm"][1], p["extents_mm"][0], p["extents_mm"][2]])
                   for p in parts]
        layouts.append(plan_build_plate_layout(rotated, nozzle_mode="dual_shared"))
    result = dict(key=key, sha256=sha, components=reports, orientation_alternatives=alternatives,
                  findings=[f for r in reports for f in r["findings"]],
                  blockers=[r["part"] + ": " + issue for r in reports for issue in r["blockers"]],
                  surface_metrics={k:sum(r["surface_metrics"][k] for r in reports) for k in
                                   ("exposed_horizontal_top_area_mm2", "topmost_horizontal_area_mm2", "bed_contact_area_mm2")},
                  layout_alternatives=layouts,
                  timings_s=dict(orientation=orientation_s, localized_analysis=analysis_s,
                                 layout=time.perf_counter()-t, total=time.perf_counter()-start))
    cache.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache.with_suffix("." + uuid.uuid4().hex)
    tmp.write_text(json.dumps(result), encoding="utf8")
    tmp.replace(cache)
    return result


def native_layout(path, config, inspection):
    import zipfile
    from studio.layout import inspect_native_3mf_layout

    layout = inspect_native_3mf_layout(path)
    if layout["effective_print_sequence"] == "by object":
        raise RuntimeError("Sequential clearance has not been verified.")
    nozzle = config.get("nozzle") or {}
    side = nozzle.get("side") if nozzle.get("routing_verified") else None
    mode = "single_" + side if side in ("left", "right") else "dual_shared"
    clumping = layout["effective_clumping_detection"] != "0"
    placements = []
    for mesh in trimesh.load_scene(path).dump():
        box = mesh.bounds[:, :2].flatten().tolist()
        placements.append({"component": mesh.metadata.get("node"), "bounds_mm": mesh.bounds.tolist()})
        if layout["plate_count"] == 1:
            check = check_h2d_nozzle_reach(box, nozzle_mode=mode, clumping_detection=clumping)
            if not check["fits"] or mesh.bounds[1, 2] > 325.001 or abs(mesh.bounds[0, 2]) > .01:
                raise RuntimeError(f"Invalid native placement {box}: {check['issues']} or Z out of bounds.")
    if not placements:
        raise RuntimeError("Native 3MF contains no transformed objects.")
    envelopes = {}
    with zipfile.ZipFile(path) as z:
        for gf in inspection["plates"]:
            p = gf[:-6] + ".json"
            if p not in z.namelist():
                raise RuntimeError(f"Missing plate footprint {p}")
            envelope = inspection["plates"][gf]["deposited_bounds_mm"]
            if envelope:
                reach = check_h2d_nozzle_reach(envelope, nozzle_mode=mode, clumping_detection=clumping)
                if not reach["fits"]:
                    raise RuntimeError(f"Extrusion outside verified reach: {reach['issues']}")
            data = json.loads(z.read(p))
            envelopes[p] = data["bbox_objects"]
            for obj in data["bbox_objects"]:
                if obj["name"] == "wipe_tower" and not obj["area"]:
                    continue
                check = check_h2d_nozzle_reach(obj["bbox"], nozzle_mode=mode, clumping_detection=clumping)
                if not check["fits"]:
                    raise RuntimeError(str(check["issues"]))
    return dict(selection="native", transformed_objects=placements, first_layer_envelopes=envelopes,
                plate_count=len(envelopes), travel_mm=inspection["travel_mm"],
                full_transform_reach_verified=layout["plate_count"] == 1)
