"""Short photo requests. Routine praise does not demand a photo set."""

from __future__ import annotations


def capture_guidance(*, defects: list[dict] | None = None, photos: list[dict] | None = None, rating: str | None = None) -> list[str]:
    codes = {str(item.get("code")) for item in (defects or []) if item.get("code")}
    views = {str(item.get("viewpoint") or "") for item in (photos or [])}
    has_scale = any(item.get("scale_reference") for item in (photos or []))
    tips: list[str] = []
    if rating in {"excellent", "good"} and not codes:
        return []
    if codes & {"overhang_droop", "bridge_sag", "unsupported_failure"} and "underside" not in views:
        tips.append("Photograph the underside of the drooping area.")
    if codes & {"peg_tight", "peg_loose", "incorrect_clearance", "failed_snap", "hole_undersize", "hole_oversize"}:
        tips.append("Include a close-up of the joint that does not fit.")
        if not has_scale:
            tips.append("Include a ruler or caliper when the size matters.")
    if codes & {"rough_top", "visible_infill", "ironing_streaks", "ironing_ridges", "uneven_sheen"} and "closeup" not in views:
        tips.append("Include a close-up of the rough surface under even lighting.")
    if not photos and codes:
        tips.append("Include a wider view that shows the whole part.")
    return tips[:4]
