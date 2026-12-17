"""Geometry features used to decide which manufacturing parameters are worth searching.

Declared semantic fields stay separate from measurements inferred from a mesh.
A missing visible front, load direction or fit surface stays unknown.
"""

from __future__ import annotations

import math
import time
from typing import Any

import numpy as np


def _inclination_from_horizontal(normals: np.ndarray) -> np.ndarray:
    """0 degrees is a horizontal face. 90 degrees is a vertical face."""
    nz = np.clip(np.abs(normals[:, 2]), 0.0, 1.0)
    return np.degrees(np.arccos(nz))


def stair_step_proxy(mesh: Any, layer_height_mm: float) -> dict[str, Any]:
    """Area-weighted cusp proxy. This is not a measured surface roughness.

    For a sloped face, cusp height is layer_height * cos(inclination), where
    inclination is measured from horizontal. Faces within 5 degrees of
    horizontal or vertical are left out of the average because a flat top or
    a vertical wall is not a staircase. The formula is a geometric proxy.
    """
    if mesh is None or len(getattr(mesh, "faces", [])) == 0 or layer_height_mm <= 0:
        return {"value_mm": None, "evidence_class": "unknown", "label": "geometric_proxy", "faces_used": 0}
    normals = np.asarray(mesh.face_normals, dtype=float)
    areas = np.asarray(mesh.area_faces, dtype=float)
    alpha = _inclination_from_horizontal(normals)
    mask = (alpha >= 5.0) & (alpha <= 85.0) & (areas > 0)
    if not np.any(mask):
        return {"value_mm": 0.0, "evidence_class": "geometry_derived", "label": "geometric_proxy", "faces_used": 0,
                "note": "No sloped faces were in the 5 to 85 degree band."}
    cusp = float(layer_height_mm) * np.cos(np.radians(alpha[mask]))
    weight = areas[mask]
    value = float(np.sum(cusp * weight) / np.sum(weight))
    return {
        "value_mm": value,
        "evidence_class": "geometry_derived",
        "label": "geometric_proxy",
        "faces_used": int(np.count_nonzero(mask)),
        "note": "Area-weighted layer_height * cos(inclination from horizontal) on sloped faces. Not a roughness measurement.",
    }


def load_alignment_indicator(load_direction: str | None) -> dict[str, Any]:
    """A qualitative layer-orientation note. Not a tensile-strength prediction."""
    text = str(load_direction or "").strip().lower()
    if not text:
        return {"status": "unknown", "aligned": None, "evidence_class": "unknown",
                "note": "No load direction was declared, so orientation is not scored as stronger."}
    horizontal = any(token in text for token in ("xy", "horizontal", "sideways", "in-plane", "in plane"))
    vertical = any(token in text for token in ("z", "vertical", "down", "upright", "gravity"))
    if horizontal and not vertical:
        return {"status": "declared", "aligned": True, "evidence_class": "research_informed_heuristic",
                "note": "The declared load is in the XY plane. Horizontal layers are the usual preference. This is not a strength prediction."}
    if vertical and not horizontal:
        return {"status": "declared", "aligned": False, "evidence_class": "research_informed_heuristic",
                "note": "The declared load follows Z, so the layer bonds are the tensile path if the part stays in this pose. This is not a strength prediction."}
    return {"status": "ambiguous", "aligned": None, "evidence_class": "unknown",
            "note": "The declared load direction could not be classified as XY or Z."}


def analyze_mesh(mesh: Any, *, semantic: dict[str, Any] | None = None, printability: dict[str, Any] | None = None) -> dict[str, Any]:
    started = time.perf_counter()
    semantic = dict(semantic or {})
    if mesh is None or len(getattr(mesh, "faces", [])) == 0:
        return {"status": "unknown", "semantic": semantic, "inferred": {}, "analysis_seconds": 0.0}
    bounds = np.asarray(mesh.bounds, dtype=float)
    extents = bounds[1] - bounds[0]
    areas = np.asarray(mesh.area_faces, dtype=float)
    total_area = max(float(np.sum(areas)), 1e-6)
    normals = np.asarray(mesh.face_normals, dtype=float)
    alpha = _inclination_from_horizontal(normals)
    vertices = np.asarray(mesh.vertices, dtype=float)
    zmin = float(bounds[0, 2])
    on_bed = vertices[:, 2] <= zmin + 0.2
    downward = normals[:, 2] < -0.2
    top = (normals[:, 2] > 0.7) & (alpha < 20.0)
    contact = float(np.sum(areas[downward & (alpha < 15.0)])) if np.any(downward) else 0.0
    try:
        centers = mesh.triangles_center
        bed_faces = (centers[:, 2] <= zmin + 0.3) & (normals[:, 2] < -0.5)
        contact = float(np.sum(areas[bed_faces]))
        overhang = downward & (alpha < 40.0) & (centers[:, 2] > zmin + 0.3)
    except Exception:
        bed_faces = np.zeros(len(areas), dtype=bool)
        overhang = downward & (alpha < 40.0)
    volume = float(getattr(mesh, "volume", 0.0) or 0.0)
    watertight = bool(getattr(mesh, "is_watertight", False))
    com = None
    if watertight and abs(volume) > 0:
        try:
            com = [float(v) for v in mesh.center_mass]
        except Exception:
            com = None
    footprint = float(extents[0] * extents[1])
    thin_stack = float(extents[2]) <= 1.2
    min_base = max(float(min(extents[0], extents[1])), 1e-6)

    # Inclination distribution (0=flat, 90=vertical)
    horiz_up_area = float(np.sum(areas[top])) if np.any(top) else 0.0
    shallow_slope_mask = (alpha >= 5.0) & (alpha < 45.0) & (~downward)
    steep_slope_mask = (alpha >= 45.0) & (alpha <= 85.0) & (~downward)
    vert_mask = alpha > 85.0
    over_area = float(np.sum(areas[overhang])) if np.any(overhang) else 0.0
    curved_area = float(np.sum(areas[(alpha >= 5.0) & (alpha <= 85.0)]))

    # Largest contiguous horizontal top patch (for geometry-aware ironing)
    largest_top_patch = horiz_up_area
    if np.any(top) and hasattr(mesh, "face_adjacency") and len(mesh.faces) <= 50000:
        try:
            top_indices = set(np.flatnonzero(top).tolist())
            adj_map: dict[int, list[int]] = {}
            for a, b in np.asarray(mesh.face_adjacency):
                ia, ib = int(a), int(b)
                if ia in top_indices and ib in top_indices:
                    adj_map.setdefault(ia, []).append(ib)
                    adj_map.setdefault(ib, []).append(ia)
            seen: set[int] = set()
            largest_top_patch = 0.0
            for start in top_indices:
                if start in seen:
                    continue
                stack = [start]
                seen.add(start)
                patch_area = 0.0
                while stack:
                    cur = stack.pop()
                    patch_area += float(areas[cur])
                    for nxt in adj_map.get(cur, ()):
                        if nxt not in seen:
                            seen.add(nxt)
                            stack.append(nxt)
                if patch_area > largest_top_patch:
                    largest_top_patch = patch_area
        except Exception:
            largest_top_patch = horiz_up_area

    pa_findings = (printability or {}).get("findings") or []
    thin_risk = any(f.get("category") in {"thin_features", "nozzle_challenge"} for f in pa_findings)
    bridges = sum(1 for f in pa_findings if f.get("category") == "printable_bridge")
    cavities = sum(1 for f in pa_findings if f.get("category") == "enclosed_cavity")

    inferred = {
        "triangle_count": int(len(mesh.faces)),
        "extents_mm": [float(v) for v in extents],
        "build_height_mm": float(extents[2]),
        "estimated_layer_count": int(math.ceil(float(extents[2]) / 0.20)) if extents[2] > 0 else 0,
        "aspect_ratio": float(max(extents) / max(float(min(extents)), 1e-6)),
        "height_to_base_ratio": float(extents[2]) / min_base,
        "volume_mm3": volume if watertight else None,
        "surface_area_mm2": total_area,
        "surface_to_volume_ratio": (total_area / abs(volume)) if (watertight and abs(volume) > 1e-6) else None,
        "watertight": watertight,
        "center_of_mass_mm": com,
        "center_of_mass_meaningful": com is not None,
        "bed_contact_area_mm2": contact,
        "footprint_mm2": footprint,
        "contact_ratio": (contact / footprint) if footprint > 0 else None,
        "top_horizontal_area_mm2": horiz_up_area,
        "exposed_top_area_mm2": horiz_up_area,
        "largest_contiguous_top_area_mm2": round(largest_top_patch, 2),
        "overhang_area_mm2": over_area,
        "overhang_severity_ratio": round(over_area / total_area, 4),
        "curved_area_mm2": round(curved_area, 2),
        "curved_surface_pct": round((curved_area / total_area) * 100.0, 2),
        "inclination_distribution": {
            "horizontal_up_pct": round((horiz_up_area / total_area) * 100.0, 2),
            "shallow_sloped_pct": round((float(np.sum(areas[shallow_slope_mask])) / total_area) * 100.0, 2),
            "steep_sloped_pct": round((float(np.sum(areas[steep_slope_mask])) / total_area) * 100.0, 2),
            "vertical_pct": round((float(np.sum(areas[vert_mask])) / total_area) * 100.0, 2),
            "overhang_pct": round((over_area / total_area) * 100.0, 2),
        },
        "thin_in_z": thin_stack,
        "thin_wall_risk": thin_risk,
        "vertices_near_bed": int(np.count_nonzero(on_bed)),
        "bridge_spans": bridges if pa_findings else None,
        "internal_cavities": cavities if pa_findings else None,
        "component_count": int(semantic.get("component_count") or 1),
    }
    declared = {
        "visible_front": semantic.get("visible_front"),
        "load_direction": semantic.get("load_direction") or None,
        "fit_critical_surfaces": semantic.get("fit_critical_surfaces") or None,
        "functional_requirements": list(semantic.get("functional_requirements") or []),
        "assembly_orientation_locked": bool(semantic.get("assembly_orientation_locked")),
    }
    elapsed = round(time.perf_counter() - started, 5)
    out = {
        "status": "inferred",
        "analysis_seconds": elapsed,
        "semantic": declared,
        "inferred": inferred,
        "unknown": [
            name for name, present in (
                ("visible_front", declared["visible_front"]),
                ("load_direction", declared["load_direction"]),
                ("fit_critical_surfaces", declared["fit_critical_surfaces"]),
                ("bridge_spans", inferred["bridge_spans"]),
                ("internal_cavities", inferred["internal_cavities"]),
            ) if not present
        ],
    }
    return out


def classify_manufacturing_behavior(features: dict[str, Any], brief: Any = None) -> dict[str, Any]:
    """Overlapping geometry + purpose classification without inferring physical load ratings."""
    inferred = features.get("inferred") or {}
    semantic = features.get("semantic") or {}
    extents = inferred.get("extents_mm") or [0.0, 0.0, 0.0]
    height = float(extents[2] or 0.0)
    tris = int(inferred.get("triangle_count") or 0)
    top_area = float(inferred.get("largest_contiguous_top_area_mm2") or inferred.get("top_horizontal_area_mm2") or 0.0)
    over_ratio = float(inferred.get("overhang_severity_ratio") or 0.0)
    curved_pct = float(inferred.get("curved_surface_pct") or 0.0)
    hb_ratio = float(inferred.get("height_to_base_ratio") or 0.0)
    contact_ratio = inferred.get("contact_ratio")
    text = f"{getattr(brief, 'description', '')} {getattr(brief, 'intended_use', '')}".lower() if brief else ""
    purpose = str(getattr(brief, "purpose_kind", "auto") or "auto").lower()

    labels: list[str] = []
    if height <= 15.0 and top_area >= 300.0 and over_ratio < 0.05:
        labels.append("flat_decorative_object")
    if top_area >= 250.0:
        labels.append("large_horizontal_finish_surface")
    if purpose in {"functional", "precision"} or getattr(brief, "expected_loads", "") or any(w in text for w in ("bracket", "mount", "clamp", "holder", "stand")):
        labels.append("functional_mechanical_component")
    if any(w in text for w in ("bracket", "gusset", "load")):
        labels.append("structural_bracket")
    if inferred.get("thin_wall_risk") or any(w in text for w in ("enclosure", "case", "tray", "box", "housing")):
        labels.append("thin_wall_enclosure")
    if hb_ratio >= 3.0 or (contact_ratio is not None and float(contact_ratio) < 0.25 and height >= 40.0):
        labels.append("tall_narrow_object")
    if curved_pct >= 35.0 and tris >= 5000:
        labels.append("curved_organic_sculpture")
    if tris >= 50000 and height <= 60.0:
        labels.append("highly_detailed_miniature")
    if (inferred.get("bridge_spans") or 0) > 0:
        labels.append("bridge_dominated_geometry")
    if over_ratio >= 0.08 or any("overhang" in str(b) or "horizontal_lip" in str(b) for b in (features.get("blockers") or [])):
        labels.append("support_intensive_geometry")
    if int(inferred.get("component_count") or 1) > 1:
        labels.append("multipart_assembly")
    if getattr(brief, "fit_critical_measurements", None) or semantic.get("fit_critical_surfaces"):
        labels.append("dimensionally_sensitive_interface")
    if not labels:
        labels.append("general_printable_object")
    return {
        "classifications": labels,
        "note": "Overlapping behavioral labels from geometry and declared brief; never a physical load rating.",
    }


def classify_parameter_relevance(config: dict[str, Any], brief: Any, features: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Estimate parameter exploration priority from geometry, purpose, and locks."""
    inferred = features.get("inferred") or {}
    semantic = features.get("semantic") or {}
    objective = str(config.get("objective") or "balanced")
    policy = str(config.get("support_policy") or getattr(brief, "support_policy", "automatic"))
    lock = dict(config.get("locked_structural") or {})
    curved_pct = float(inferred.get("curved_surface_pct") or 0.0)
    top_area = float(inferred.get("largest_contiguous_top_area_mm2") or inferred.get("top_horizontal_area_mm2") or 0.0)
    contact_ratio = inferred.get("contact_ratio")
    tris = int(inferred.get("triangle_count") or 0)
    thin_z = bool(inferred.get("thin_in_z"))
    durability = bool(lock) or objective == "strength" or bool(getattr(brief, "expected_loads", ""))

    rel: dict[str, dict[str, Any]] = {}
    rel["layer_height_mm"] = {
        "relevance": "HIGH_RELEVANCE" if (curved_pct >= 20.0 or objective in {"fastest", "visual_quality", "balanced"}) else "MEDIUM_RELEVANCE",
        "reason": f"Curved/sloped faces={curved_pct:.1f}% and objective={objective} affect stair-step vs print-time trade-off.",
        "priority": 0.9 if curved_pct >= 20.0 else 0.7,
    }
    rel["wall_loops"] = {
        "relevance": "LOCKED" if durability else "MEDIUM_RELEVANCE",
        "reason": "Locked at structural floor for durability/strength." if durability else "Non-structural walls can trade strength margin for time/mass.",
        "priority": 0.0 if durability else 0.55,
    }
    rel["infill_density_pct"] = {
        "relevance": "INAPPLICABLE" if thin_z else ("MEDIUM_RELEVANCE" if not durability else "LOW_RELEVANCE"),
        "reason": "Thin in Z relative to shells." if thin_z else "Adjusts internal support vs time/material.",
        "priority": 0.0 if thin_z else (0.6 if not durability else 0.25),
    }
    rel["infill_pattern"] = {
        "relevance": "LOCKED" if (durability and lock.get("infill_pattern")) or objective == "strength" else ("INAPPLICABLE" if thin_z else "MEDIUM_RELEVANCE"),
        "reason": "Locked for strength." if objective == "strength" else "Presets support gyroid/cubic/grid trade-offs.",
        "priority": 0.0 if (thin_z or objective == "strength") else 0.5,
    }
    rel["ironing_type"] = {
        "relevance": "LOCKED" if getattr(brief, "fit_critical_measurements", None) else ("HIGH_RELEVANCE" if top_area >= 250.0 else "INAPPLICABLE"),
        "reason": f"Contiguous flat top={top_area:.1f} mm^2." if top_area >= 250.0 else "No large contiguous horizontal top surface.",
        "priority": 0.8 if top_area >= 250.0 and not getattr(brief, "fit_critical_measurements", None) else 0.0,
    }
    rel["wall_generator"] = {
        "relevance": "HIGH_RELEVANCE" if (inferred.get("thin_wall_risk") or features.get("thin_features")) else ("LOW_RELEVANCE" if tris > 20000 else "MEDIUM_RELEVANCE"),
        "reason": "Thin-feature evidence favors Arachne vs Classic comparison." if inferred.get("thin_wall_risk") else "Standard wall widths.",
        "priority": 0.8 if inferred.get("thin_wall_risk") else 0.3,
    }
    rel["brim_type"] = {
        "relevance": "HIGH_RELEVANCE" if (contact_ratio is not None and float(contact_ratio) < 0.25) else "LOW_RELEVANCE",
        "reason": "Small bed contact ratio benefits from brim evaluation." if (contact_ratio is not None and float(contact_ratio) < 0.25) else "Adequate bed contact.",
        "priority": 0.7 if (contact_ratio is not None and float(contact_ratio) < 0.25) else 0.1,
    }
    rel["support_strategy"] = {
        "relevance": "REQUIRED" if policy == "strict_support_free" else "LOW_RELEVANCE",
        "reason": "Strict support-free constraint." if policy == "strict_support_free" else "Preserves baseline support strategy.",
        "priority": 1.0 if policy == "strict_support_free" else 0.1,
    }
    rel["orientation"] = {
        "relevance": "LOCKED" if (policy == "strict_support_free" or semantic.get("assembly_orientation_locked")) else ("MEDIUM_RELEVANCE" if features.get("orientation_alternatives") else "INAPPLICABLE"),
        "reason": "Pose locked or no alternative orientation provided.",
        "priority": 0.5 if (features.get("orientation_alternatives") and policy != "strict_support_free") else 0.0,
    }
    rel["layout"] = {
        "relevance": "MEDIUM_RELEVANCE" if features.get("layout_alternatives") else "INAPPLICABLE",
        "reason": "Multi-component plate alternatives." if features.get("layout_alternatives") else "Single component.",
        "priority": 0.4 if features.get("layout_alternatives") else 0.0,
    }
    for cal_key in ("nozzle_temperature", "filament_flow_ratio", "pressure_advance", "shrinkage_compensation"):
        rel[cal_key] = {"relevance": "LOCKED", "reason": "Preserved calibration value; never searched.", "priority": 0.0}
    rel["variable_layer_height"] = {"relevance": "INAPPLICABLE", "reason": "GUI-only in Bambu Studio; unsupported headlessly.", "priority": 0.0}
    return rel
