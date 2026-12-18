"""Comparisons and cautious summaries of physical prints. Synthetic rows stay out of advice."""

from __future__ import annotations

import statistics
from typing import Any


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    return float(statistics.median(values))


def evidence_strength(*, attempts: int, geometries: int, controlled: bool) -> str:
    if attempts <= 0:
        return "NONE"
    if controlled and geometries >= 2 and attempts >= 2:
        return "CONTROLLED_EXPERIMENT"
    if attempts == 1:
        return "SINGLE_ANECDOTE"
    if geometries <= 1:
        return "REPEATED_ON_ONE_GEOMETRY"
    if geometries >= 3 and attempts >= 4:
        return "MULTIPLE_CONSISTENT_OBSERVATIONS"
    return "LIMITED_OBSERVATIONS"


def compare_bundles(earlier: dict[str, Any], later: dict[str, Any], *, controlled: bool = False) -> dict[str, Any]:
    earlier_geo = earlier.get("geometry_sha256")
    later_geo = later.get("geometry_sha256")
    if earlier_geo and later_geo and earlier_geo != later_geo:
        classification = "NOT_COMPARABLE"
    elif not earlier.get("outcome") or not later.get("outcome"):
        classification = "INCONCLUSIVE"
    else:
        classification = _outcome_class(earlier, later)
    changed = _changed_settings(earlier.get("settings") or [], later.get("settings") or [])
    material_changed = (earlier.get("material_variant") or earlier.get("material_family")) != (
        later.get("material_variant") or later.get("material_family")
    )
    if material_changed:
        changed = [*changed, "material"]
    causal = False
    evidence_class = "USER_REPORTED_OUTCOME"
    if controlled and len(changed) == 1 and classification not in {"NOT_COMPARABLE", "INCONCLUSIVE"}:
        evidence_class = "CONTROLLED_EXPERIMENT"
    return {
        "classification": classification,
        "causal_certainty": causal,
        "single_cause_assigned": None,
        "confounding_changes": changed if len(changed) > 1 else [],
        "associated_changes": changed,
        "evidence_class": evidence_class,
        "controlled": bool(controlled),
        "geometry_same": bool(earlier_geo and later_geo and earlier_geo == later_geo),
        "duration": _pair(earlier.get("actual_duration_s"), later.get("actual_duration_s")),
        "material_g": _pair(earlier.get("actual_material_g"), later.get("actual_material_g")),
        "advisory": True,
        "automatic_manufacturing_change": False,
    }


def _pair(before: Any, after: Any) -> dict[str, Any]:
    if before is None or after is None:
        return {"before": before, "after": after, "delta": None}
    return {"before": before, "after": after, "delta": float(after) - float(before)}


def _rank(bundle: dict[str, Any]) -> tuple[int, int]:
    rating = {"excellent": 5, "good": 4, "acceptable": 3, "poor": 2, "failed": 1}.get(str((bundle.get("outcome") or {}).get("quick_rating")), 0)
    severities = {"UNKNOWN": 0, "COSMETIC_MINOR": 1, "COSMETIC_SIGNIFICANT": 2, "FUNCTIONALLY_DEGRADED": 3, "FUNCTIONALLY_FAILED": 4, "PRINT_FAILED": 5}
    worst = 0
    for defect in bundle.get("defects") or []:
        worst = max(worst, severities.get(str(defect.get("severity")), 0))
    return rating, worst


def _outcome_class(earlier: dict[str, Any], later: dict[str, Any]) -> str:
    before_rating, before_severity = _rank(earlier)
    after_rating, after_severity = _rank(later)
    better = after_rating > before_rating or after_severity < before_severity
    worse = after_rating < before_rating or after_severity > before_severity
    if better and worse:
        return "MIXED"
    if better:
        return "IMPROVED"
    if worse:
        return "WORSENED"
    if before_rating == 0 and after_rating == 0:
        return "INCONCLUSIVE"
    return "UNCHANGED"


def _changed_settings(before: list[dict[str, Any]], after: list[dict[str, Any]]) -> list[str]:
    left = {item.get("name"): item.get("value") for item in before if item.get("name")}
    right = {item.get("name"): item.get("value") for item in after if item.get("name")}
    names = sorted(set(left) | set(right))
    return [name for name in names if left.get(name) != right.get(name)]


def _same_text(left: Any, right: Any) -> bool:
    return str(left).lower() == str(right).lower()


def _compatible(row: dict[str, Any], query: dict[str, Any]) -> str | None:
    """Return an exclusion reason, or None when the row may be used."""
    question = query.get("question") or "generic"
    strict = question in {"dimensional", "moisture", "finish"}
    if query.get("printer_profile"):
        if not row.get("printer_profile"):
            if strict:
                return "printer_unknown"
        elif row["printer_profile"] != query["printer_profile"]:
            return "different_printer"
    if query.get("material_family"):
        if not row.get("material_family"):
            if strict:
                return "material_unknown"
        elif not _same_text(row["material_family"], query["material_family"]):
            return "different_material_family"
    if question == "moisture":
        if query.get("spool_id") and row.get("spool_id") and row["spool_id"] != query["spool_id"]:
            return "different_spool"
    if question == "dimensional":
        if query.get("material_variant") and row.get("material_variant") and row["material_variant"] != query["material_variant"]:
            return "different_material_variant"
        if query.get("nozzle_mm") is not None and row.get("nozzle_mm") is not None and float(row["nozzle_mm"]) != float(query["nozzle_mm"]):
            return "different_nozzle"
        if query.get("calibration_id") and row.get("calibration_id") and row["calibration_id"] != query["calibration_id"]:
            return "different_calibration"
    if query.get("defect_code") and row.get("defect_codes") is not None and query["defect_code"] not in row["defect_codes"]:
        return "different_defect"
    return None


def summarize_experience(rows: list[dict[str, Any]], query: dict[str, Any]) -> dict[str, Any]:
    included = []
    excluded = []
    for row in rows:
        if row.get("synthetic"):
            excluded.append({"id": row.get("attempt_id"), "reason": "synthetic"})
            continue
        reason = _compatible(row, query)
        if reason:
            excluded.append({"id": row.get("attempt_id"), "reason": reason})
        else:
            included.append(row)
    per_attempt: list[float] = []
    geometries = set()
    for row in included:
        errors = [float(value) for value in row.get("attempt_errors_mm") or [] if value is not None]
        if errors:
            per_attempt.append(float(statistics.median(errors)))
        if row.get("geometry_sha256"):
            geometries.add(row["geometry_sha256"])
    strength = evidence_strength(attempts=len(included), geometries=len(geometries), controlled=any(row.get("controlled") for row in included))
    median = _median(per_attempt)
    recommendation = None
    if included and query.get("question") == "dimensional" and median is not None:
        recommendation = (
            f"Similar {query.get('material_family') or 'material'} features have measured errors. "
            f"Relevant print attempts: {len(included)}. Independent designs: {len(geometries)}. "
            f"Median observed error: {median:.2f} mm. "
            "This is a description of those prints, not a printer calibration change."
        )
        if strength in {"NONE", "SINGLE_ANECDOTE", "REPEATED_ON_ONE_GEOMETRY", "LIMITED_OBSERVATIONS"}:
            recommendation += " There are not enough separate designs to treat this as a stable bias."
    elif not included:
        recommendation = None
    return {
        "included_attempts": len(included),
        "independent_geometries": len(geometries),
        "measurement_rows_are_not_prints": True,
        "median_signed_error_mm": median,
        "missing_error_attempts": sum(1 for row in included if not row.get("attempt_errors_mm")),
        "strength": strength,
        "selection_bias": "These are the prints someone chose to record, not a random sample.",
        "excluded": excluded,
        "recommendation": recommendation,
        "automatic_override": False,
        "evidence_class": "MEASURED_PHYSICAL_OUTCOME" if median is not None else "USER_REPORTED_OUTCOME",
    }
