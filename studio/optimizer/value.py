"""Cost-sensitive value of additional manufacturing computation.

Expected net benefit is estimated before another slice is launched:

    expected printing savings
        = P(meaningful improvement)
          * E(printing seconds saved | meaningful improvement)
          * applicable repetitions
    expected net benefit
        = expected printing savings - expected additional preparation

Priors are conservative and geometry-based. Compatible historical observations
shrink the prior. They never declare a configuration verified.
"""

from __future__ import annotations

from typing import Any


def _inferred(features: dict[str, Any] | None) -> dict[str, Any]:
    feats = features or {}
    inferred = feats.get("inferred")
    return inferred if isinstance(inferred, dict) else {}


def layer_time_prior(
    features: dict[str, Any] | None,
    config: dict[str, Any],
    *,
    baseline_print_s: float,
) -> tuple[float, float]:
    """Return (probability, conditional savings seconds) for a layer-height change."""
    inferred = _inferred(features)
    over = float(inferred.get("overhang_severity_ratio") or 0.0)
    curved = float(inferred.get("curved_surface_pct") or 0.0)
    top = float(inferred.get("largest_contiguous_top_area_mm2") or inferred.get("top_horizontal_area_mm2") or 0.0)
    tris = int(inferred.get("triangle_count") or 0)
    supports = bool(config.get("supports"))
    print_s = max(0.0, float(baseline_print_s))
    # The default support flag is not evidence that supports dominate the slice.
    # Only a measured overhang on an expensive mesh suppresses layer-height search.
    support_dominated = bool(supports) and over >= 0.08 and (tris >= 20000 or curved >= 70.0)
    if support_dominated:
        return 0.08, min(12.0, print_s * 0.001)
    # Curved functional parts can hide a layer/pattern interaction that is
    # invisible in the best single-parameter change. The prior stays bounded
    # and does not apply to very long sculptures, which stay on the expensive-mesh path.
    if curved >= 15.0 and 400.0 <= print_s <= 8000.0:
        return 0.35, min(180.0, max(30.0, print_s * 0.06))
    if over >= 0.04:
        return 0.55, min(80.0, max(25.0, print_s * 0.03))
    if top >= 800.0 and curved < 30.0:
        return 0.65, min(120.0, max(20.0, print_s * 0.045))
    return 0.12, min(15.0, print_s * 0.006)


def estimate_value_of_computation(
    *,
    features: dict[str, Any] | None,
    config: dict[str, Any],
    baseline_print_s: float | None,
    observed_baseline_s: float,
    quantity: int,
    proposal_count: int,
    history_summary: dict[str, Any] | None = None,
    required_investigation: bool = False,
) -> dict[str, Any]:
    """Estimate whether another evaluation is worth its preparation cost."""
    hist = history_summary or {}
    print_s = float(baseline_print_s or 0.0)
    cost_s = max(0.5, float(observed_baseline_s or 0.0))
    reps = max(1, int(quantity))
    inferred = _inferred(features)
    tris = int(inferred.get("triangle_count") or 0)
    over = float(inferred.get("overhang_severity_ratio") or 0.0)
    top = float(inferred.get("largest_contiguous_top_area_mm2") or inferred.get("top_horizontal_area_mm2") or 0.0)
    supports = bool(config.get("supports"))
    expensive_mesh = cost_s >= 20.0 or tris >= 50000

    probability, conditional = layer_time_prior(features, config, baseline_print_s=print_s)
    hist_gain = hist.get("param_expected_gain_s") or {}
    hist_conf = float(hist.get("confidence") or 0.0)
    if "layer_height_mm" in hist_gain and hist_conf > 0:
        hist_s = max(0.0, float(hist_gain["layer_height_mm"]))
        conditional = (1.0 - hist_conf) * conditional + hist_conf * hist_s
        probability = min(0.9, probability + 0.25 * hist_conf)

    expected_one = probability * conditional
    expected_total = expected_one * reps
    # A short discrete portfolio is only covered when each extra slice is cheap.
    # Expensive meshes pay the observed baseline cost and are not enumerated.
    if expensive_mesh:
        extra_trials = 0 if expected_one < cost_s else 1
    elif required_investigation:
        extra_trials = min(max(1, proposal_count - 1), 6)
    elif cost_s <= 8.0 and over >= 0.04 and expected_one >= cost_s * 2.0:
        extra_trials = max(0, min(proposal_count - 1, 8))
    elif expected_one >= 8.0 and cost_s <= 12.0:
        extra_trials = min(2, max(0, proposal_count - 1))
    else:
        extra_trials = 0
    if reps >= 25 and expected_one >= 5.0 and not expensive_mesh:
        extra_trials = max(extra_trials, min(4, max(0, proposal_count - 1)))

    prep_cost = cost_s * extra_trials
    # Zero scheduled trials means the cheapest extra slice is not worth buying.
    net = (expected_total - cost_s) if extra_trials <= 0 else (expected_total - prep_cost)
    return {
        "probability": round(probability, 3),
        "conditional_savings_s": round(conditional, 2),
        "expected_savings_per_repeat_s": round(expected_one, 2),
        "expected_total_save_s": round(expected_total, 2),
        "expected_search_cost_s": round(prep_cost, 2),
        "expected_net_benefit_s": round(net, 2),
        "extra_trials": int(extra_trials),
        "expensive_mesh": bool(expensive_mesh),
        "quantity": reps,
        "historical_confidence": round(hist_conf, 3),
    }
