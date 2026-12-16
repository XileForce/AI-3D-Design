"""Geometry features used to decide which manufacturing parameters are worth searching.

Declared semantic fields stay separate from measurements inferred from a mesh.
A missing visible front, load direction or fit surface stays unknown.
"""

from __future__ import annotations

import math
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


def analyze_mesh(mesh: Any, *, semantic: dict[str, Any] | None = None) -> dict[str, Any]:
    semantic = dict(semantic or {})
    if mesh is None or len(getattr(mesh, "faces", [])) == 0:
        return {"status": "unknown", "semantic": semantic, "inferred": {}}
    bounds = np.asarray(mesh.bounds, dtype=float)
    extents = bounds[1] - bounds[0]
    areas = np.asarray(mesh.area_faces, dtype=float)
    normals = np.asarray(mesh.face_normals, dtype=float)
    alpha = _inclination_from_horizontal(normals)
    vertices = np.asarray(mesh.vertices, dtype=float)
    zmin = float(bounds[0, 2])
    on_bed = vertices[:, 2] <= zmin + 0.2
    # Downward faces close to horizontal are overhangs. Upward horizontal faces are tops.
    downward = normals[:, 2] < -0.2
    overhang = downward & (alpha < 40.0)
    top = (normals[:, 2] > 0.7) & (alpha < 20.0)
    contact = float(np.sum(areas[downward & (alpha < 15.0)])) if np.any(downward) else 0.0
    # Contact from faces whose centroid is near the bed is a better bed-contact estimate.
    try:
        centers = mesh.triangles_center
        bed_faces = (centers[:, 2] <= zmin + 0.3) & (normals[:, 2] < -0.5)
        contact = float(np.sum(areas[bed_faces]))
    except Exception:
        bed_faces = np.zeros(len(areas), dtype=bool)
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
    inferred = {
        "triangle_count": int(len(mesh.faces)),
        "extents_mm": [float(v) for v in extents],
        "aspect_ratio": float(max(extents) / max(float(min(extents)), 1e-6)),
        "volume_mm3": volume if watertight else None,
        "watertight": watertight,
        "center_of_mass_mm": com,
        "center_of_mass_meaningful": com is not None,
        "bed_contact_area_mm2": contact,
        "footprint_mm2": footprint,
        "contact_ratio": (contact / footprint) if footprint > 0 else None,
        "top_horizontal_area_mm2": float(np.sum(areas[top])) if np.any(top) else 0.0,
        "overhang_area_mm2": float(np.sum(areas[overhang])) if np.any(overhang) else 0.0,
        "curved_area_mm2": None,
        "thin_in_z": thin_stack,
        "vertices_near_bed": int(np.count_nonzero(on_bed)),
        "bridge_spans": None,
        "internal_cavities": None,
    }
    declared = {
        "visible_front": semantic.get("visible_front"),
        "load_direction": semantic.get("load_direction") or None,
        "fit_critical_surfaces": semantic.get("fit_critical_surfaces") or None,
        "functional_requirements": list(semantic.get("functional_requirements") or []),
        "assembly_orientation_locked": bool(semantic.get("assembly_orientation_locked")),
    }
    return {
        "status": "inferred",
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
