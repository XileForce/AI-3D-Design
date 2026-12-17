"""Interpretable geometry + manufacturing-purpose similarity (Phase 6.4)."""

from __future__ import annotations

import math
from typing import Any


def _safe_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
        return None if (math.isnan(f) or math.isinf(f)) else f
    except (TypeError, ValueError):
        return None


def extract_similarity_vector(
    features: dict[str, Any] | None,
    *,
    purpose_kind: str = "auto",
    objective: str = "balanced",
    behaviors: list[str] | None = None,
) -> dict[str, Any]:
    """Extract normalized, interpretable feature summary for similarity comparison."""
    feats = features or {}
    inferred = feats.get("inferred") or feats
    semantic = feats.get("semantic") or {}
    extents = [_safe_float(x) for x in (inferred.get("extents_mm") or [])]
    if len(extents) == 3 and all(x is not None and x > 0 for x in extents):
        s_ext = sorted(float(x) for x in extents)
        max_e = max(s_ext[2], 1e-6)
        ratios = [s_ext[0] / max_e, s_ext[1] / max_e]
        log_scale = math.log1p(max_e)
    else:
        ratios = None
        log_scale = None

    vol = _safe_float(inferred.get("volume_mm3"))
    area = _safe_float(inferred.get("surface_area_mm2"))
    stv = _safe_float(inferred.get("surface_to_volume_ratio"))
    if stv is None and vol is not None and abs(vol) > 1e-6 and area is not None:
        stv = area / abs(vol)

    footprint = _safe_float(inferred.get("footprint_mm2"))
    top_area = _safe_float(inferred.get("largest_contiguous_top_area_mm2") or inferred.get("top_horizontal_area_mm2"))
    top_cov = (top_area / max(footprint, 1.0)) if (top_area is not None and footprint is not None and footprint > 0) else None

    return {
        "dim_ratios": ratios,
        "log_scale": log_scale,
        "log_build_height": math.log1p(max(0.0, float(inferred.get("build_height_mm") or 0.0))) if inferred.get("build_height_mm") is not None else None,
        "log_stv": math.log1p(max(0.0, stv)) if stv is not None else None,
        "curved_surface_pct": _safe_float(inferred.get("curved_surface_pct")),
        "overhang_severity_ratio": _safe_float(inferred.get("overhang_severity_ratio")),
        "top_coverage": min(1.0, max(0.0, top_cov)) if top_cov is not None else None,
        "thin_in_z": bool(inferred.get("thin_in_z")) if "thin_in_z" in inferred else None,
        "thin_wall_risk": bool(inferred.get("thin_wall_risk")) if "thin_wall_risk" in inferred else None,
        "component_count": int(inferred.get("component_count") or 1),
        "purpose_kind": str(purpose_kind or "auto").lower(),
        "objective": str(objective or "balanced").lower(),
        "has_fit_critical": bool(semantic.get("fit_critical_surfaces")),
        "behaviors": list(behaviors or []),
    }


def _purpose_family(vec: dict[str, Any]) -> str:
    p = str(vec.get("purpose_kind") or "auto").lower()
    behs = set(vec.get("behaviors") or [])
    if p in {"functional", "precision"} or vec.get("has_fit_critical") or (
        behs & {"functional_mechanical_component", "thin_wall_enclosure", "structural_bracket", "dimensionally_sensitive_interface"}
    ):
        return "mechanical"
    if p in {"decorative", "artistic"} or (behs & {"curved_organic_sculpture", "highly_detailed_miniature"}):
        return "organic_artistic"
    return "general"


def geometry_similarity(left_vec: dict[str, Any], right_vec: dict[str, Any]) -> dict[str, Any]:
    """Compute interpretable similarity in [0, 1] with missing-value handling and purpose gating."""
    fam_l = _purpose_family(left_vec)
    fam_r = _purpose_family(right_vec)
    # Prevent a large organic sculpture from matching a mechanically precise enclosure
    purpose_mismatch = (
        (fam_l == "mechanical" and fam_r == "organic_artistic")
        or (fam_l == "organic_artistic" and fam_r == "mechanical")
    )

    terms: list[tuple[str, float, float]] = []

    if left_vec.get("dim_ratios") and right_vec.get("dim_ratios"):
        dr_l, dr_r = left_vec["dim_ratios"], right_vec["dim_ratios"]
        d = (abs(dr_l[0] - dr_r[0]) + abs(dr_l[1] - dr_r[1])) / 2.0
        terms.append(("dim_ratios", min(1.0, d), 1.4))

    for key, scale, weight in (
        ("log_scale", 3.0, 1.0),
        ("log_build_height", 3.0, 1.0),
        ("log_stv", 2.0, 1.0),
        ("curved_surface_pct", 50.0, 1.4),
        ("overhang_severity_ratio", 0.25, 1.5),
        ("top_coverage", 1.0, 1.3),
    ):
        a = _safe_float(left_vec.get(key))
        b = _safe_float(right_vec.get(key))
        if a is not None and b is not None:
            terms.append((key, min(1.0, abs(a - b) / scale), weight))

    for bkey, weight in (("thin_in_z", 1.2), ("thin_wall_risk", 1.2)):
        if left_vec.get(bkey) is not None and right_vec.get(bkey) is not None:
            terms.append((bkey, 0.0 if bool(left_vec[bkey]) == bool(right_vec[bkey]) else 1.0, weight))

    cc_l = int(left_vec.get("component_count") or 1)
    cc_r = int(right_vec.get("component_count") or 1)
    terms.append(("component_count", 0.0 if (cc_l > 1) == (cc_r > 1) else 1.0, 1.2))

    if not terms:
        return {"similarity": 0.0, "distance": 1.0, "purpose_compatible": not purpose_mismatch, "breakdown": {}}

    w_sum = sum(w for _, _, w in terms)
    dist = sum(d * w for _, d, w in terms) / w_sum
    if purpose_mismatch:
        dist = min(1.0, dist + 0.45)
    sim = max(0.0, min(1.0, 1.0 - dist))
    return {
        "similarity": round(sim, 4),
        "distance": round(dist, 4),
        "purpose_compatible": not purpose_mismatch,
        "breakdown": {k: round(d, 4) for k, d, _ in terms},
    }
