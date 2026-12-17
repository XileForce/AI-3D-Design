"""Batch production optimization economics, break-even analysis, and urgency scaling (Phase 5)."""

from __future__ import annotations

import math
from typing import Any


def effective_production_quantity(brief: Any) -> dict[str, Any]:
    """Resolve effective print quantity, repeat jobs, and fill-plate flag without inventing defaults."""
    qty = max(1, int(getattr(brief, "print_quantity", 1) or 1))
    req_parts = getattr(brief, "requested_part_count", None)
    exp_prod = getattr(brief, "expected_production_quantity", None)
    exp_rep = getattr(brief, "expected_repeat_jobs", None)
    fill_plate = bool(getattr(brief, "fill_plate", False))

    effective = max(
        qty,
        int(req_parts or 1),
        int(exp_prod or 1),
        int(exp_rep or 1),
    )
    return {
        "print_quantity": qty,
        "requested_part_count": int(req_parts) if req_parts is not None else None,
        "expected_production_quantity": int(exp_prod) if exp_prod is not None else effective,
        "expected_repeat_jobs": int(exp_rep) if exp_rep is not None else effective,
        "effective_quantity": effective,
        "fill_plate": fill_plate,
    }


def urgency_budget_multiplier(urgency: str | None) -> float:
    key = str(urgency or "balanced").strip().lower()
    if key == "immediate":
        return 0.4
    if key == "background":
        return 2.0
    return 1.0


def break_even_quantity(additional_prep_s: float, savings_per_print_s: float) -> dict[str, Any]:
    """Compute approximate number of repeat prints needed to amortize additional preparation time."""
    prep = max(0.0, float(additional_prep_s))
    sav = float(savings_per_print_s)
    if prep <= 0.0:
        return {"break_even_quantity": 1, "confident": True, "note": "No additional preparation overhead."}
    if sav <= 0.0:
        return {
            "break_even_quantity": None,
            "confident": False,
            "note": "Predicted per-print savings are <= 0s; break-even is not reached.",
        }
    be = int(math.ceil(prep / sav))
    return {
        "break_even_quantity": max(1, be),
        "confident": True,
        "note": f"Breaks even at {max(1, be)} repeat(s) ({prep:.1f}s prep / {sav:.1f}s saved per repeat).",
    }


def estimate_plate_capacity(
    extents_mm: list[float] | tuple[float, ...] | None,
    *,
    plate_xy_mm: tuple[float, float] = (300.0, 300.0),
    margin_mm: float = 10.0,
    part_gap_mm: float = 8.0,
) -> int:
    """Conservative single-plate part count estimate respecting H2D usable area and spacing."""
    if not extents_mm or len(extents_mm) < 2:
        return 1
    dx = max(float(extents_mm[0] or 10.0), 5.0)
    dy = max(float(extents_mm[1] or 10.0), 5.0)
    usable_x = max(10.0, float(plate_xy_mm[0]) - 2.0 * margin_mm)
    usable_y = max(10.0, float(plate_xy_mm[1]) - 2.0 * margin_mm)
    cols = max(1, int(math.floor((usable_x + part_gap_mm) / (dx + part_gap_mm))))
    rows = max(1, int(math.floor((usable_y + part_gap_mm) / (dy + part_gap_mm))))
    if dx > usable_x or dy > usable_y:
        # Try 90-deg rotation
        cols_r = max(0, int(math.floor((usable_x + part_gap_mm) / (dy + part_gap_mm))))
        rows_r = max(0, int(math.floor((usable_y + part_gap_mm) / (dx + part_gap_mm))))
        if cols_r * rows_r > 0:
            return cols_r * rows_r
        return 1
    return max(1, cols * rows)


def evaluate_batch_economics(
    *,
    additional_prep_s: float,
    baseline_print_s: float | None,
    selected_print_s: float | None,
    baseline_mass_g: float | None = None,
    selected_mass_g: float | None = None,
    quantity: int = 1,
    extents_mm: list[float] | None = None,
    fill_plate: bool = False,
    filament_cost_per_kg: float | None = None,
    actual_plate_count: int | None = None,
    actual_plate_print_s: float | None = None,
    evidence_kind: str = "extrapolated_from_single_slice",
) -> dict[str, Any]:
    """Compute separate time, plate, break-even, and optional material-cost economics."""
    qty = max(1, int(quantity))
    cap = estimate_plate_capacity(extents_mm)
    target_parts = cap if (fill_plate and qty <= 1) else qty
    plates = actual_plate_count or int(math.ceil(target_parts / max(1, cap)))

    b_t = float(baseline_print_s) if baseline_print_s is not None else None
    s_t = float(selected_print_s) if selected_print_s is not None else None
    per_part_saved_s = (b_t - s_t) if (b_t is not None and s_t is not None) else None

    # Shared plate startup overhead (~45s per plate) is NOT multiplied by N parts on one plate
    startup_overhead_s = 45.0
    if per_part_saved_s is not None:
        # Total production savings across target_parts (for repeated single or multi-plate batches)
        if actual_plate_print_s is not None and b_t is not None:
            # When an actual multi-object plate was sliced, use plate-level measurement
            est_total_saved_s = max(0.0, (b_t * target_parts) - (actual_plate_print_s * plates))
        else:
            est_total_saved_s = per_part_saved_s * target_parts
        net_time_benefit_s = est_total_saved_s - float(additional_prep_s)
        be = break_even_quantity(additional_prep_s, per_part_saved_s)
    else:
        est_total_saved_s = None
        net_time_benefit_s = None
        be = {"break_even_quantity": None, "confident": False, "note": "Print duration unavailable."}

    # Optional material economics (never invent filament pricing)
    mat_saved_per_part_g = (
        (float(baseline_mass_g) - float(selected_mass_g))
        if (baseline_mass_g is not None and selected_mass_g is not None)
        else None
    )
    mat_saved_total_g = (mat_saved_per_part_g * target_parts) if mat_saved_per_part_g is not None else None
    mat_cost_saved = None
    if filament_cost_per_kg is not None and float(filament_cost_per_kg) > 0 and mat_saved_total_g is not None:
        mat_cost_saved = round((mat_saved_total_g / 1000.0) * float(filament_cost_per_kg), 4)

    return {
        "quantity": target_parts,
        "fill_plate": bool(fill_plate),
        "estimated_plate_capacity": cap,
        "estimated_plates_required": plates,
        "shared_plate_startup_s": startup_overhead_s,
        "additional_preparation_s": round(float(additional_prep_s), 3),
        "estimated_saving_per_part_s": round(per_part_saved_s, 2) if per_part_saved_s is not None else None,
        "estimated_total_print_time_saved_s": round(est_total_saved_s, 2) if est_total_saved_s is not None else None,
        "net_time_benefit_s": round(net_time_benefit_s, 2) if net_time_benefit_s is not None else None,
        "break_even": be,
        "material_saved_per_part_g": round(mat_saved_per_part_g, 3) if mat_saved_per_part_g is not None else None,
        "material_saved_total_g": round(mat_saved_total_g, 3) if mat_saved_total_g is not None else None,
        "filament_cost_per_kg": float(filament_cost_per_kg) if filament_cost_per_kg is not None else None,
        "estimated_material_cost_saved": mat_cost_saved,
        "evidence_kind": evidence_kind,
    }
