"""Separate manufacturing objectives. There is no universal weighted score."""

from __future__ import annotations

from typing import Any

from studio.optimizer.contract import objective_value
from studio.optimizer.geometry import load_alignment_indicator, stair_step_proxy


def objectives_from_sources(
    *,
    layer_height_mm: float | None,
    mesh: Any = None,
    stats: dict[str, Any] | None = None,
    inspection: dict[str, Any] | None = None,
    load_direction: str | None = None,
    prediction_error_ratio: float | None = None,
) -> dict[str, dict[str, Any]]:
    stats = stats or {}
    inspection = inspection or {}
    time_s = stats.get("prediction_seconds")
    if time_s is None and stats.get("estimated_time_minutes") is not None:
        time_s = float(stats["estimated_time_minutes"]) * 60.0
    grams = stats.get("filament_grams")
    if grams is None:
        grams = stats.get("estimated_filament_grams")
    support_g = stats.get("support_grams")
    purge_g = stats.get("purge_grams")
    stair = stair_step_proxy(mesh, float(layer_height_mm)) if mesh is not None and layer_height_mm else {"value_mm": None, "evidence_class": "unknown", "note": "No mesh was available."}
    alignment = load_alignment_indicator(load_direction)
    time_uncertainty = None
    if prediction_error_ratio is not None and time_s is not None:
        time_uncertainty = f"Historical slicer-time ratio median {prediction_error_ratio:.3f}. This adjusts the forecast note only."
    values = {
        "time_s": objective_value("time_s", None if time_s is None else float(time_s), evidence_class="slicer_derived" if stats.get("prediction_seconds") is not None or stats.get("estimated_time_minutes") is not None else "unknown", unit="s", uncertainty=time_uncertainty),
        "material_g": objective_value("material_g", None if grams is None else float(grams), evidence_class="slicer_derived" if grams is not None else "unknown", unit="g", uncertainty="Total filament reported by the evaluator. Support and purge are separate when the evaluator measured them."),
        "support_g": objective_value("support_g", None if support_g is None else float(support_g), evidence_class="slicer_derived" if support_g is not None else "unknown", unit="g"),
        "purge_g": objective_value("purge_g", None if purge_g is None else float(purge_g), evidence_class="slicer_derived" if purge_g is not None else "unknown", unit="g"),
        "stair_proxy_mm": objective_value("stair_proxy_mm", stair.get("value_mm"), evidence_class="geometry_derived" if stair.get("value_mm") is not None else "unknown", unit="mm", uncertainty=stair.get("note")),
        "support_contact_segments": objective_value(
            "support_contact_segments",
            None if inspection.get("support_extrusion_segments") is None else float(inspection["support_extrusion_segments"]),
            evidence_class="slicer_derived" if inspection.get("support_extrusion_segments") is not None else "unknown",
            unit="segments",
            uncertainty="Segment counts are not converted into mass.",
        ),
    }
    values["load_alignment"] = {
        "name": "load_alignment",
        "value": alignment.get("aligned"),
        "known": alignment.get("aligned") is not None,
        "direction": "maximize",
        "evidence_class": alignment["evidence_class"],
        "uncertainty": alignment["note"],
        "unit": None,
    }
    if prediction_error_ratio is not None and values["time_s"]["known"]:
        values["time_forecast_s"] = objective_value(
            "time_forecast_s",
            float(time_s) * float(prediction_error_ratio),
            evidence_class="surrogate_estimate",
            unit="s",
            uncertainty="Slicer time multiplied by a historical ratio. Not a measured duration.",
        )
    return values


def _numeric(row: dict[str, Any], key: str) -> float | None:
    objective = (row.get("objectives") or {}).get(key) or {}
    if not objective.get("known"):
        return None
    value = objective.get("value")
    if isinstance(value, bool) or value is None:
        return None
    return float(value)


def dominates(left: dict[str, Any], right: dict[str, Any], keys: list[str]) -> bool:
    """Missing required evidence cannot create dominance."""
    better = False
    for key in keys:
        a = _numeric(left, key)
        b = _numeric(right, key)
        if a is None or b is None:
            return False
        direction = ((left.get("objectives") or {}).get(key) or {}).get("direction", "minimize")
        if direction == "maximize":
            if a < b:
                return False
            if a > b:
                better = True
        else:
            if a > b:
                return False
            if a < b:
                better = True
    return better


def nondominated(rows: list[dict[str, Any]], keys: list[str]) -> list[dict[str, Any]]:
    kept = []
    for row in rows:
        if any(dominates(other, row, keys) for other in rows if other is not row):
            continue
        kept.append(row)
    return kept


def required_keys(objective: str) -> list[str]:
    if objective == "visual_quality":
        return ["time_s", "material_g", "stair_proxy_mm"]
    if objective == "strength":
        return ["time_s", "material_g"]
    if objective == "precision":
        return ["time_s", "material_g", "stair_proxy_mm"]
    return ["time_s", "material_g"]


def select_policy(
    rows: list[dict[str, Any]],
    objective: str,
    baseline_fingerprint: str | None,
    *,
    quality_contract: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Pick a verified candidate. Keep the baseline when the alternative is not justified."""
    verified = [row for row in rows if row.get("verified") and row.get("constraints", {}).get("passed")]
    baseline = next((row for row in verified if row.get("fingerprint") == baseline_fingerprint), None)
    if not verified:
        return {
            "selected": None,
            "reason": "No fully verified feasible candidate.",
            "frontier": [],
            "optimality": "not_claimed",
            "quality_tradeoffs": [],
            "savings_accounting": {"savings_category": "DISALLOWED_SAVINGS", "time_saved_s": 0.0, "material_saved_g": 0.0},
        }

    # Phase 5: Evaluate manufacturing quality contract for every verified candidate
    quality_tradeoffs: list[dict[str, Any]] = []
    if quality_contract is not None and baseline is not None:
        from studio.optimizer.quality_contract import (
            QUALITY_REQUIREMENT_VIOLATION,
            QUALITY_TRADEOFF,
            evaluate_candidate_quality,
        )
        eligible: list[dict[str, Any]] = []
        for row in verified:
            qeval = evaluate_candidate_quality(baseline, row, quality_contract)
            row["quality_evaluation"] = qeval
            cls = qeval["outcome"]
            if cls == QUALITY_REQUIREMENT_VIOLATION:
                continue
            if cls == QUALITY_TRADEOFF and objective != "fastest":
                quality_tradeoffs.append({
                    "fingerprint": row.get("fingerprint"),
                    "name": row.get("name"),
                    "classification": cls,
                    "savings_category": qeval.get("savings_category"),
                    "time_s": _numeric(row, "time_s"),
                    "material_g": _numeric(row, "material_g"),
                    "estimated_time_saved_s": round(
                        (_numeric(baseline, "time_s") or 0.0) - (_numeric(row, "time_s") or 0.0), 2
                    ) if (_numeric(baseline, "time_s") is not None and _numeric(row, "time_s") is not None) else None,
                    "tradeoff_details": qeval.get("tradeoffs") or [],
                    "config": row.get("config") or {},
                    "physical_appearance_compared": False,
                })
                continue
            eligible.append(row)
        if baseline not in eligible:
            eligible.insert(0, baseline)
        pool = eligible
    else:
        pool = verified

    keys = required_keys(objective)
    frontier = nondominated(pool, keys)
    chosen = baseline or pool[0]
    reason = "The validated baseline is retained."

    def time_of(row: dict[str, Any]) -> float | None:
        return _numeric(row, "time_s")

    def mass_of(row: dict[str, Any]) -> float | None:
        return _numeric(row, "material_g")

    def stair_of(row: dict[str, Any]) -> float | None:
        return _numeric(row, "stair_proxy_mm")

    if objective == "fastest":
        ranked = [row for row in pool if time_of(row) is not None]
        ranked.sort(key=lambda row: (time_of(row), mass_of(row) if mass_of(row) is not None else 1e18))
        if ranked:
            chosen = ranked[0]
            reason = "Lowest verified predicted time among candidates that passed every hard constraint and quality contract."
    elif objective == "minimum_material":
        ranked = [row for row in pool if mass_of(row) is not None]
        ranked.sort(key=lambda row: (mass_of(row), time_of(row) if time_of(row) is not None else 1e18))
        if ranked:
            chosen = ranked[0]
            reason = "Lowest verified filament mass. Support or purge mass is included only when the evaluator reported it inside that total."
    elif objective == "visual_quality":
        ranked = [row for row in pool if stair_of(row) is not None and time_of(row) is not None]
        ranked.sort(key=lambda row: (stair_of(row), time_of(row)))
        if ranked and (baseline is None or stair_of(ranked[0]) <= (stair_of(baseline) or 1e18)):
            chosen = ranked[0]
            reason = "Lowest geometric stair-step proxy without dropping verified candidates that lack the proxy."
        elif baseline is not None:
            chosen = baseline
            reason = "Stair-step evidence was incomplete, so the baseline stays."
    elif objective == "precision":
        ranked = [row for row in pool if stair_of(row) is not None]
        ranked.sort(key=lambda row: (stair_of(row), time_of(row) or 1e18))
        if ranked and baseline is not None and stair_of(ranked[0]) < (stair_of(baseline) or 1e18):
            if ranked[0].get("calibration_fingerprint") == baseline.get("calibration_fingerprint"):
                chosen = ranked[0]
                reason = "Finer geometric discretization with the same calibration fingerprint."
            else:
                chosen = baseline
                reason = "A finer candidate changed the calibration fingerprint, so the baseline stays."
        elif baseline is not None:
            chosen = baseline
            reason = "Precision keeps the baseline unless a finer verified candidate preserves calibration."
    elif objective == "strength":
        ranked = [row for row in pool if time_of(row) is not None]
        ranked.sort(key=lambda row: (time_of(row), mass_of(row) or 1e18))
        if ranked:
            chosen = ranked[0]
            reason = "Among candidates that kept the structural floors, the lower verified time is preferred. More infill is not treated as proportionally stronger."
    else:
        if baseline is not None:
            challengers = []
            base_time = time_of(baseline)
            base_mass = mass_of(baseline)
            base_stair = stair_of(baseline)
            for row in pool:
                if row is baseline or base_time is None or time_of(row) is None:
                    continue
                mass = mass_of(row)
                stair = stair_of(row)
                if mass is None or (base_mass is not None and mass > base_mass + 1e-6):
                    continue
                if base_stair is not None and stair is not None and stair > base_stair + 1e-6:
                    continue
                if time_of(row) < 0.98 * base_time:
                    challengers.append(row)
            if challengers:
                challengers.sort(key=lambda row: time_of(row) or 1e18)
                chosen = challengers[0]
                reason = "Verified time improved by more than 2 percent without a higher mass, worse stair-step proxy, or quality contract trade-off."
            else:
                chosen = baseline
                if quality_tradeoffs:
                    reason = (
                        "The selected configuration preserves the manufacturing quality contract. "
                        "A faster alternative was evaluated but would introduce a surface or quality trade-off."
                    )
                else:
                    reason = "No alternative showed a justified time improvement, so the baseline stays."

    sel_qeval = chosen.get("quality_evaluation") if isinstance(chosen, dict) else None
    b_t = time_of(baseline) if baseline is not None else None
    c_t = time_of(chosen) if chosen is not None else None
    b_m = mass_of(baseline) if baseline is not None else None
    c_m = mass_of(chosen) if chosen is not None else None
    savings_accounting = {
        "savings_category": (sel_qeval or {}).get("savings_category", "REQUIREMENTS_PRESERVED_SAVINGS"),
        "quality_classification": (sel_qeval or {}).get("outcome", "QUALITY_REQUIREMENTS_PRESERVED"),
        "time_saved_s": round(b_t - c_t, 2) if (b_t is not None and c_t is not None) else 0.0,
        "material_saved_g": round(b_m - c_m, 3) if (b_m is not None and c_m is not None) else 0.0,
    }
    return {
        "selected": chosen,
        "reason": reason,
        "frontier": frontier,
        "optimality": "not_claimed",
        "objective": objective,
        "quality_tradeoffs": quality_tradeoffs,
        "savings_accounting": savings_accounting,
    }


def present_alternatives(result: dict[str, Any]) -> list[dict[str, Any]]:
    """Up to three genuine trade-offs. One feasible configuration stays one option."""
    selected = result.get("selected")
    verified = [row for row in result.get("rows") or [] if row.get("verified") and row.get("constraints", {}).get("passed")]
    if selected is None or not verified:
        return []
    options = [{"role": "recommended", "fingerprint": selected.get("fingerprint"), "reason": result.get("reason")}]
    if len(verified) == 1:
        return options

    def time_of(row: dict[str, Any]) -> float:
        return _numeric(row, "time_s") if _numeric(row, "time_s") is not None else 1e18

    def mass_of(row: dict[str, Any]) -> float:
        return _numeric(row, "material_g") if _numeric(row, "material_g") is not None else 1e18

    def stair_of(row: dict[str, Any]) -> float:
        return _numeric(row, "stair_proxy_mm") if _numeric(row, "stair_proxy_mm") is not None else 1e18

    faster = min(verified, key=time_of)
    if faster.get("fingerprint") != selected.get("fingerprint") and time_of(faster) + 1e-6 < time_of(selected):
        options.append({"role": "faster", "fingerprint": faster.get("fingerprint"), "reason": "Lower verified predicted time, with a different quality or material trade-off."})
    finer = min(verified, key=stair_of)
    lighter = min(verified, key=mass_of)
    if finer.get("fingerprint") not in {row["fingerprint"] for row in options} and stair_of(finer) + 1e-6 < stair_of(selected):
        options.append({"role": "higher_quality_proxy", "fingerprint": finer.get("fingerprint"), "reason": "Lower geometric stair-step proxy."})
    elif lighter.get("fingerprint") not in {row["fingerprint"] for row in options} and mass_of(lighter) + 1e-6 < mass_of(selected):
        options.append({"role": "lower_material", "fingerprint": lighter.get("fingerprint"), "reason": "Lower verified filament mass."})
    return options[:3]
