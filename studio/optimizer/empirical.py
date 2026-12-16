"""Conservative reading of physical print outcomes.

A handful of prints is not a model of strength. Associations stay associations.
Nothing here writes a calibration profile or a geometry clearance.
"""

from __future__ import annotations

from statistics import median
from typing import Any

MIN_EXACT = 3


def _known(record: dict[str, Any], field: str) -> Any:
    unverified = record.get("legacy_unverified") or {}
    if unverified.get(field):
        return None
    observed = record.get("observed_fields")
    if isinstance(observed, dict) and field in observed and not observed[field]:
        return None
    value = record.get(field)
    if value is None or value == "" or value == "unknown":
        return None
    return value


def match_level(record: dict[str, Any], *, material: str, nozzle_mm: float, filament_variant: str | None = None, calibration_id: str | None = None) -> str:
    rec_material = _known(record, "material")
    rec_nozzle = _known(record, "nozzle_mm")
    if rec_material is None or rec_nozzle is None:
        return "none"
    if str(rec_material).lower() != str(material).lower() or abs(float(rec_nozzle) - float(nozzle_mm)) > 0.05:
        return "none"
    if filament_variant and _known(record, "filament_variant") and _known(record, "filament_variant") != filament_variant:
        return "family"
    if calibration_id and _known(record, "calibration_id") and _known(record, "calibration_id") != calibration_id:
        return "family"
    return "exact"


def recommend_from_outcomes(
    records: list[dict[str, Any]],
    *,
    material: str = "pla",
    nozzle_mm: float = 0.4,
    min_evidence_count: int = MIN_EXACT,
    filament_variant: str | None = None,
    calibration_id: str | None = None,
) -> dict[str, Any]:
    exact = [row for row in records if match_level(row, material=material, nozzle_mm=nozzle_mm, filament_variant=filament_variant, calibration_id=calibration_id) == "exact"]
    family = [row for row in records if match_level(row, material=material, nozzle_mm=nozzle_mm, filament_variant=filament_variant, calibration_id=calibration_id) == "family"]
    base = {
        "evidence_count": len(exact),
        "approximate_count": len(family),
        "required_evidence_count": min_evidence_count,
        "calibration_overwrite": False,
        "geometry_modified": False,
        "claim_class": "observed_association",
    }
    if len(exact) < min_evidence_count:
        base.update({
            "sufficient_evidence": False,
            "recommendations": [],
            "note": f"{len(exact)} exact and {len(family)} approximate outcome(s) for {material} at {nozzle_mm} mm. Sparse evidence is not generalized.",
        })
        return base

    def count(field: str, values: set[str]) -> int:
        return sum(1 for row in exact if str(_known(row, field) or "").lower() in values)

    recommendations = []
    tight = count("fit_accuracy", {"tight", "too_tight"})
    loose = count("fit_accuracy", {"loose", "too_loose"})
    hard_supports = count("support_removal", {"difficult", "damaged"})
    fragile = sum(1 for row in exact if _known(row, "fragile_features"))
    if tight >= 2:
        recommendations.append(
            f"Observed association: tight fit in {tight}/{len(exact)} exact {material} prints at {nozzle_mm} mm. "
            "This does not show that clearance caused the fit. A fit-coupon experiment can check a +0.05 mm sliding clearance. Geometry was not modified."
        )
    if loose >= 2:
        recommendations.append(
            f"Observed association: loose fit in {loose}/{len(exact)} exact prints. A coupon can check a smaller clearance. Geometry was not modified."
        )
    if hard_supports >= 2:
        recommendations.append(
            f"Observed association: support removal was difficult in {hard_supports}/{len(exact)} prints. This does not prove the support style caused it."
        )
    if fragile >= 2:
        recommendations.append(
            f"Observed association: fragile features were noted in {fragile}/{len(exact)} prints. Wall thickness was not changed."
        )
    durations = []
    for row in exact:
        actual = _known(row, "actual_duration_min")
        predicted = _known(row, "predicted_duration_min")
        if actual is not None and predicted not in (None, 0):
            durations.append(float(actual) / float(predicted))
    forecast = None
    if len(durations) >= min_evidence_count:
        mid = median(durations)
        spread = max(durations) - min(durations)
        forecast = {
            "median_actual_over_predicted": mid,
            "range": spread,
            "samples": len(durations),
            "evidence_class": "physically_measured",
            "note": "Median ratio of reported duration to the slicer prediction. Outliers move the median less than the mean. Not a correction of the slicer.",
        }
    base.update({
        "sufficient_evidence": True,
        "recommendations": recommendations,
        "time_forecast": forecast,
        "experiments": [
            "Fit tolerance coupon",
            "Thin-wall coverage coupon",
            "Ironing comparison",
            "Bridge and overhang coupon",
            "Support-removal comparison",
        ],
        "note": f"Read from {len(exact)} exact outcomes. No calibration profile was written and no causal claim is made.",
    })
    return base
