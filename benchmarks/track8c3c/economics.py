"""Manufacturing economics for Track 8C.3C.

Gross manufacturing savings and net elapsed benefit are distinct. Search and
evaluation expense are subtracted. Repeated production uses explicit plate
accounting. Synthetic estimates are labeled as such.
"""
from __future__ import annotations

import math
from typing import Any

# H2D single-nozzle plate used only as a synthetic packing approximation.
PLATE_X_MM = 325.0
PLATE_Y_MM = 320.0
DEFAULT_GAP_MM = 8.0


def objects_per_plate(footprint_mm2: float | None, *, gap_mm: float = DEFAULT_GAP_MM) -> int:
    if footprint_mm2 is None or footprint_mm2 <= 0:
        return 1
    side = math.sqrt(float(footprint_mm2)) + gap_mm
    nx = max(1, int(PLATE_X_MM // max(side, 1.0)))
    ny = max(1, int(PLATE_Y_MM // max(side, 1.0)))
    return max(1, nx * ny)


def plate_count(quantity: int, per_plate: int) -> int:
    qty = max(1, int(quantity))
    cap = max(1, int(per_plate))
    return int(math.ceil(qty / cap))


def single_build_economics(
    *,
    baseline_seconds: float | None,
    selected_seconds: float | None,
    baseline_feasible: bool,
    selected_feasible: bool,
    baseline_prep_s: float,
    optimized_prep_s: float,
    generation_s: float = 0.0,
    evaluation_s: float = 0.0,
    search_overhead_s: float = 0.0,
    surrogate_s: float = 0.0,
    compilation_s: float = 0.0,
    verification_s: float = 0.0,
    cache_hit: bool = False,
    shared_baseline_eval_s: float = 0.0,
) -> dict[str, Any]:
    """Single-build gross and net elapsed accounting."""
    incremental_components = {
        "candidate_generation_s": float(generation_s),
        "evaluation_expense_s": float(evaluation_s),
        "search_overhead_s": float(search_overhead_s),
        "surrogate_fitting_s": float(surrogate_s),
        "compilation_s": float(compilation_s),
        "verification_s": float(verification_s),
        "shared_baseline_eval_s": float(shared_baseline_eval_s),
        "cache_hit": bool(cache_hit),
    }
    incremental_prep = float(optimized_prep_s) - float(baseline_prep_s)
    recovery = (not baseline_feasible) and selected_feasible
    if not selected_feasible or selected_seconds is None:
        return {
            "gross_manufacturing_savings_s": None,
            "incremental_preparation_expense_s": incremental_prep,
            "net_elapsed_benefit_s": None,
            "infeasible_baseline_recovery": False,
            "economically_unjustified": True,
            "components": incremental_components,
            "estimate_class": "synthetic_simulation",
        }
    if recovery:
        gross = None
        net = None
    elif baseline_seconds is None or not baseline_feasible:
        gross = None
        net = None
    else:
        gross = float(baseline_seconds) - float(selected_seconds)
        net = gross - incremental_prep
    return {
        "gross_manufacturing_savings_s": gross,
        "incremental_preparation_expense_s": incremental_prep,
        "net_elapsed_benefit_s": net,
        "infeasible_baseline_recovery": recovery,
        "economically_unjustified": bool(net is not None and net <= 0.0),
        "components": incremental_components,
        "estimate_class": "synthetic_simulation",
    }


def repeated_manufacturing(
    *,
    quantity: int,
    baseline_seconds: float | None,
    selected_seconds: float | None,
    baseline_feasible: bool,
    selected_feasible: bool,
    baseline_prep_s: float,
    optimized_prep_s: float,
    footprint_mm2: float | None = None,
    baseline_grams: float | None = None,
    selected_grams: float | None = None,
    support_grams_baseline: float = 0.0,
    support_grams_selected: float = 0.0,
    routing_overhead_s: float = 0.0,
) -> dict[str, Any]:
    per_plate = objects_per_plate(footprint_mm2)
    plates = plate_count(quantity, per_plate)
    last_plate_objects = int(quantity) - per_plate * (plates - 1)
    baseline_total = None
    selected_total = None
    if baseline_feasible and baseline_seconds is not None:
        baseline_total = float(baseline_prep_s) + plates * float(baseline_seconds) + float(routing_overhead_s)
    if selected_feasible and selected_seconds is not None:
        selected_total = float(optimized_prep_s) + plates * float(selected_seconds) + float(routing_overhead_s)
    gross = None
    net = None
    if baseline_total is not None and selected_total is not None:
        # Gross uses manufacturing durations only; net includes preparation.
        gross = plates * (float(baseline_seconds) - float(selected_seconds))
        net = baseline_total - selected_total
    material_delta = None
    if baseline_grams is not None and selected_grams is not None:
        material_delta = float(quantity) * (float(baseline_grams) - float(selected_grams))
    return {
        "quantity": int(quantity),
        "objects_per_plate": per_plate,
        "plate_count": plates,
        "partial_final_plate_objects": last_plate_objects,
        "baseline_total_s": baseline_total,
        "selected_total_s": selected_total,
        "gross_manufacturing_savings_s": gross,
        "net_elapsed_benefit_s": net,
        "material_consumption_delta_g": material_delta,
        "support_consumption_delta_g": float(quantity) * (float(support_grams_baseline) - float(support_grams_selected)),
        "routing_overhead_s": float(routing_overhead_s),
        "reusable_preparation": True,
        "estimate_class": "synthetic_simulation",
        "physical_measurement": False,
    }


def break_even_quantity(
    *,
    baseline_seconds: float | None,
    selected_seconds: float | None,
    incremental_prep_s: float,
    footprint_mm2: float | None = None,
    max_quantity: int = 1000,
) -> int | None:
    if baseline_seconds is None or selected_seconds is None:
        return None
    save = float(baseline_seconds) - float(selected_seconds)
    if save <= 1e-9:
        return None
    per_plate = objects_per_plate(footprint_mm2)
    for qty in range(1, max_quantity + 1):
        plates = plate_count(qty, per_plate)
        if plates * save >= float(incremental_prep_s):
            return qty
    return None


def summarize_jobs(rows: list[dict[str, Any]]) -> dict[str, Any]:
    gross = [row["gross_manufacturing_savings_s"] for row in rows if row.get("gross_manufacturing_savings_s") is not None]
    net = [row["net_elapsed_benefit_s"] for row in rows if row.get("net_elapsed_benefit_s") is not None]
    positive = [value for value in net if value > 0]
    unjustified = [row for row in rows if row.get("economically_unjustified")]
    recoveries = [row for row in rows if row.get("infeasible_baseline_recovery")]
    expense = [row.get("incremental_preparation_expense_s") for row in rows if row.get("incremental_preparation_expense_s") is not None]
    per_saved = []
    for row in rows:
        g = row.get("gross_manufacturing_savings_s")
        e = row.get("incremental_preparation_expense_s")
        if g is not None and e is not None and g > 1e-9:
            per_saved.append(float(e) / float(g))
    worst_prep = max((float(row.get("incremental_preparation_expense_s") or 0.0) for row in rows), default=0.0)
    return {
        "n": len(rows),
        "mean_gross_savings_s": None if not gross else sum(gross) / len(gross),
        "mean_net_savings_s": None if not net else sum(net) / len(net),
        "positive_net_jobs": len(positive),
        "positive_net_fraction": None if not net else len(positive) / len(net),
        "economically_unjustified_fraction": None if not rows else len(unjustified) / len(rows),
        "infeasible_baseline_recoveries": len(recoveries),
        "mean_expense_per_second_saved": None if not per_saved else sum(per_saved) / len(per_saved),
        "worst_unnecessary_preparation_s": worst_prep,
        "mean_incremental_prep_s": None if not expense else sum(float(v) for v in expense) / len(expense),
        "estimate_class": "synthetic_simulation",
    }
