"""H2D build plate layout, nozzle-reach verification, sequential-print safety, and native 3MF inspection."""

from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

# H2D printable envelope and Bambu Studio 02.09.02.65 verified clearance constants
H2D_BED_X_MM = 350.0
H2D_BED_Y_MM = 320.0
H2D_BED_Z_MM = 325.0

NOZZLE_REACH_X: dict[str, tuple[float, float]] = {
    "single_left": (0.0, 325.0),
    "single_right": (25.0, 350.0),
    "dual_shared": (25.0, 325.0),
}

# Verified from Metadata/project_settings.config: wrapping_exclude_area ['145x310', '256x310', '256x326', '145x326']
WRAPPING_EXCLUDE_AREA = (145.0, 310.0, 256.0, 326.0)
EXTRUDER_CLEARANCE_RADIUS_MM = 96.0
EXTRUDER_CLEARANCE_HEIGHT_TO_ROD_MM = 47.4
EXTRUDER_CLEARANCE_DIST_TO_ROD_MM = 50.0


def _rects_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    return not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3])


def check_h2d_nozzle_reach(
    bbox_xy_mm: tuple[float, float, float, float],
    *,
    nozzle_mode: str = "single_left",
    clumping_detection: bool = True,
) -> dict[str, Any]:
    """Validate an XY placement (x_min, y_min, x_max, y_max) against H2D nozzle reach and clumping exclusion."""
    x0, y0, x1, y1 = [float(v) for v in bbox_xy_mm]
    mode = nozzle_mode if nozzle_mode in NOZZLE_REACH_X else "single_left"
    rx0, rx1 = NOZZLE_REACH_X[mode]
    issues: list[str] = []
    if x0 < rx0 - 1e-3 or x1 > rx1 + 1e-3:
        issues.append(f"X span [{x0:.1f}, {x1:.1f}] exceeds H2D {mode} printable X reach [{rx0:.1f}, {rx1:.1f}].")
    if y0 < -1e-3 or y1 > H2D_BED_Y_MM + 1e-3:
        issues.append(f"Y span [{y0:.1f}, {y1:.1f}] exceeds H2D bed Y range [0.0, {H2D_BED_Y_MM:.1f}].")
    if clumping_detection and _rects_overlap((x0, y0, x1, y1), WRAPPING_EXCLUDE_AREA):
        issues.append("Placement overlaps H2D clumping-detection probing exclude area (X 145..256, Y 310..326).")
    return {
        "fits": len(issues) == 0,
        "nozzle_mode": mode,
        "x_reach_mm": [rx0, rx1],
        "y_reach_mm": [0.0, H2D_BED_Y_MM],
        "clumping_exclude_checked": bool(clumping_detection),
        "issues": issues,
    }


def evaluate_sequential_printing(objects: list[dict[str, Any]]) -> dict[str, Any]:
    """Check whether print-by-object satisfies H2D extruder/gantry clearance without relaxing margins."""
    if len(objects) <= 1:
        return {
            "compatible": False,
            "recommended_sequence": "by layer",
            "reason": "Single object uses standard layer-by-layer printing.",
        }

    tall = [o for o in objects if float(o.get("height_mm", 0.0)) > EXTRUDER_CLEARANCE_HEIGHT_TO_ROD_MM]
    if tall:
        return {
            "compatible": False,
            "recommended_sequence": "by layer",
            "reason": (
                f"Object height ({max(float(o.get('height_mm', 0.0)) for o in tall):.1f} mm) exceeds "
                f"H2D gantry rod clearance ({EXTRUDER_CLEARANCE_HEIGHT_TO_ROD_MM:.1f} mm)."
            ),
        }

    for i in range(len(objects)):
        for j in range(i + 1, len(objects)):
            a, b = objects[i], objects[j]
            dx = float(a.get("center_x_mm", 0.0)) - float(b.get("center_x_mm", 0.0))
            dy = float(a.get("center_y_mm", 0.0)) - float(b.get("center_y_mm", 0.0))
            dist = math.hypot(dx, dy)
            req = EXTRUDER_CLEARANCE_RADIUS_MM + 0.5 * (
                max(float(a.get("width_mm", 0.0)), float(a.get("depth_mm", 0.0)))
                + max(float(b.get("width_mm", 0.0)), float(b.get("depth_mm", 0.0)))
            ) * 0.5
            if dist < EXTRUDER_CLEARANCE_RADIUS_MM:
                return {
                    "compatible": False,
                    "recommended_sequence": "by layer",
                    "min_required_center_distance_mm": EXTRUDER_CLEARANCE_RADIUS_MM,
                    "measured_center_distance_mm": round(dist, 2),
                    "reason": (
                        f"Pairwise spacing ({dist:.1f} mm) is below mandatory H2D extruder clearance "
                        f"radius ({EXTRUDER_CLEARANCE_RADIUS_MM:.1f} mm); keeping 'by layer'."
                    ),
                }

    return {
        "compatible": True,
        "recommended_sequence": "by object",
        "clearance_radius_mm": EXTRUDER_CLEARANCE_RADIUS_MM,
        "height_limit_mm": EXTRUDER_CLEARANCE_HEIGHT_TO_ROD_MM,
        "reason": "All objects clear H2D extruder radius and gantry rod height.",
    }


def inspect_native_3mf_layout(threemf_path: Path) -> dict[str, Any]:
    """Parse Metadata/model_settings.config, plate JSONs, and project_settings.config from a sliced 3MF."""
    if not threemf_path.is_file():
        return {"available": False, "error": f"3MF not found: {threemf_path}"}

    objects: list[dict[str, Any]] = []
    plates: list[dict[str, Any]] = []
    settings: dict[str, Any] = {}
    with zipfile.ZipFile(threemf_path) as zf:
        names = set(zf.namelist())
        if "Metadata/model_settings.config" in names:
            try:
                root = ET.fromstring(zf.read("Metadata/model_settings.config").decode("utf-8", errors="replace"))
                for obj in root.findall("object"):
                    oid = obj.attrib.get("id", "")
                    meta = {m.attrib.get("key", ""): m.attrib.get("value", "") for m in obj.findall("metadata")}
                    objects.append({"id": oid, "name": meta.get("name") or f"object_{oid}", "metadata": meta})
                for plate in root.findall("plate"):
                    pmeta = {m.attrib.get("key", ""): m.attrib.get("value", "") for m in plate.findall("metadata")}
                    instances = []
                    for inst in plate.findall("model_instance"):
                        im = {m.attrib.get("key", ""): m.attrib.get("value", "") for m in inst.findall("metadata")}
                        instances.append(im)
                    plates.append({"metadata": pmeta, "instances": instances})
            except Exception:
                pass
        if "Metadata/project_settings.config" in names:
            try:
                settings = json.loads(zf.read("Metadata/project_settings.config").decode("utf-8", errors="replace"))
            except Exception:
                settings = {}

    return {
        "available": True,
        "source_3mf": str(threemf_path),
        "plate_count": max(len(plates), 1 if objects else 0),
        "objects": objects,
        "plates": plates,
        "effective_print_sequence": settings.get("print_sequence", "by layer"),
        "effective_clumping_detection": settings.get("enable_wrapping_detection"),
        "effective_ironing_type": settings.get("ironing_type"),
        "effective_wall_generator": settings.get("wall_generator"),
    }


def plan_build_plate_layout(
    parts: list[dict[str, Any]],
    *,
    clumping_detection: bool = True,
    allow_sequential: bool = False,
    nozzle_mode: str = "single_left",
    margin_mm: float = 10.0,
) -> dict[str, Any]:
    """Arrange single, identical-copy, or multipart objects across one or more H2D plates."""
    mode = nozzle_mode if nozzle_mode in NOZZLE_REACH_X else "single_left"
    rx0, rx1 = NOZZLE_REACH_X[mode]
    usable_x_start = rx0 + 10.0
    usable_x_end = rx1 - 10.0
    usable_y_start = 10.0
    usable_y_end = (WRAPPING_EXCLUDE_AREA[1] - 4.0) if clumping_detection else (H2D_BED_Y_MM - 10.0)

    expanded: list[dict[str, Any]] = []
    for p in parts:
        qty = max(int(p.get("quantity", 1)), 1)
        for q in range(qty):
            ext = p.get("extents_mm") or [40.0, 40.0, 20.0]
            pad = float(p.get("brim_support_margin_mm", 4.0))
            expanded.append(
                {
                    "name": f"{p.get('name', 'part')}_{q + 1}" if qty > 1 else str(p.get('name', 'part')),
                    "width_mm": float(ext[0]),
                    "depth_mm": float(ext[1]),
                    "height_mm": float(ext[2]),
                    "footprint_w": float(ext[0]) + 2.0 * pad,
                    "footprint_d": float(ext[1]) + 2.0 * pad,
                    "material": p.get("material", "PLA"),
                    "nozzle_mode": p.get("nozzle_mode", mode),
                }
            )

    expanded.sort(key=lambda item: item["footprint_w"] * item["footprint_d"], reverse=True)

    plates: list[dict[str, Any]] = []
    unplaceable: list[dict[str, Any]] = []
    cur_plate_idx = 1
    cur_x = usable_x_start
    cur_y = usable_y_start
    row_h = 0.0
    cur_items: list[dict[str, Any]] = []

    for item in expanded:
        fw, fd = item["footprint_w"], item["footprint_d"]
        if fw > (usable_x_end - usable_x_start) or fd > (usable_y_end - usable_y_start):
            unplaceable.append({"name": item["name"], "reason": "Part footprint exceeds H2D usable nozzle region."})
            continue
        if cur_x + fw > usable_x_end:
            cur_x = usable_x_start
            cur_y += row_h + margin_mm
            row_h = 0.0
        if cur_y + fd > usable_y_end:
            plates.append({"plate_index": cur_plate_idx, "objects": cur_items})
            cur_plate_idx += 1
            cur_x = usable_x_start
            cur_y = usable_y_start
            row_h = 0.0
            cur_items = []
        bbox = (cur_x, cur_y, cur_x + item["width_mm"], cur_y + item["depth_mm"])
        reach = check_h2d_nozzle_reach(bbox, nozzle_mode=item["nozzle_mode"], clumping_detection=clumping_detection)
        cur_items.append(
            {
                **item,
                "plate_index": cur_plate_idx,
                "bbox_xy_mm": [round(v, 2) for v in bbox],
                "center_x_mm": round(cur_x + item["width_mm"] * 0.5, 2),
                "center_y_mm": round(cur_y + item["depth_mm"] * 0.5, 2),
                "reach_check": reach,
            }
        )
        cur_x += fw + margin_mm
        row_h = max(row_h, fd)

    if cur_items:
        plates.append({"plate_index": cur_plate_idx, "objects": cur_items})

    seq_eval = (
        evaluate_sequential_printing(plates[0]["objects"])
        if (allow_sequential and len(plates) == 1)
        else {"compatible": False, "recommended_sequence": "by layer", "reason": "Default layer-by-layer sequence."}
    )
    bed_area = H2D_BED_X_MM * H2D_BED_Y_MM
    used_area = sum(o["width_mm"] * o["depth_mm"] for p in plates for o in p["objects"])
    return {
        "printer": "Bambu Lab H2D",
        "nozzle_mode": mode,
        "clumping_detection": clumping_detection,
        "plate_count": len(plates),
        "plates": plates,
        "unplaceable": unplaceable,
        "bed_utilization_pct": round((used_area / (bed_area * max(len(plates), 1))) * 100.0, 2),
        "sequential_printing": seq_eval,
    }


def stage_layout(source: Path, target: Path, layout: dict, quarter_turn: bool) -> None:
    """Change only build transforms in a studio CAD 3MF. Keep component resources intact."""
    import trimesh
    from lxml import etree

    items = {item["name"]:item for item in layout["plates"][0]["objects"]}
    meshes = {mesh.metadata["node"]:mesh for mesh in trimesh.load_scene(source).dump()}
    with zipfile.ZipFile(source) as src, zipfile.ZipFile(target, "w") as dst:
        for entry in src.infolist():
            data = src.read(entry)
            if entry.filename.lower() == "3d/3dmodel.model":
                root = etree.fromstring(data, parser=etree.XMLParser(resolve_entities=False, no_network=True))
                names = {obj.get("id"):obj.get("name") for obj in root.findall(".//{*}object")}
                builds = root.findall("./{*}build/{*}item")
                if len(builds) != len(items) or set(items) != set(meshes):
                    raise ValueError("Ambiguous component mapping in source 3MF.")
                for build in builds:
                    name = names.get(build.get("objectid"))
                    if name not in items or build.get("transform"):
                        raise ValueError("Layout requires named components with baked print orientations.")
                    item, mesh = items[name], meshes[name]
                    cx, cy, _ = mesh.bounds.mean(axis=0)
                    if quarter_turn:
                        cx, cy = -cy, cx
                    rot = "0 1 0 -1 0 0 0 0 1" if quarter_turn else "1 0 0 0 1 0 0 0 1"
                    x, y = item["center_x_mm"]-cx, item["center_y_mm"]-cy
                    build.set("transform", f"{rot} {x} {y} {-mesh.bounds[0,2]}")
                data = etree.tostring(root, xml_declaration=True, encoding="UTF-8")
            dst.writestr(entry, data)


def verify_selected_layout(native: dict, proposed: dict) -> None:
    import numpy as np

    actual = list(native["transformed_objects"])
    if native["plate_count"] != 1 or len(actual) != len(proposed["plates"][0]["objects"]):
        raise RuntimeError("Bambu Studio changed plate count or object count.")
    for obj in proposed["plates"][0]["objects"]:
        expected = obj["bbox_xy_mm"]
        for index, exported in enumerate(actual):
            if np.allclose(np.array(exported["bounds_mm"])[:, :2].flatten(), expected, atol=.03, rtol=0):
                actual.pop(index)
                break
        else:
            raise RuntimeError(f"Bambu Studio changed {obj['name']} placement. Rejecting alternative.")
