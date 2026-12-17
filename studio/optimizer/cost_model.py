"""Cost-aware evaluation cost prediction, multi-fidelity screening, and automatic effort sizing."""

from __future__ import annotations

import math
from typing import Any

from studio.optimizer.constraints import pre_slice_constraints, summarize_constraints
from studio.optimizer.geometry import classify_manufacturing_behavior, classify_parameter_relevance


def estimate_evaluation_cost_s(
    features: dict[str, Any] | None,
    config: dict[str, Any],
    *,
    observed_baseline_s: float | None = None,
    baseline_config: dict[str, Any] | None = None,
    cached: bool = False,
    history_records: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Estimate incremental Bambu Studio slicing + verification wall-clock time in seconds."""
    if cached:
        return {"predicted_s": 0.25, "confidence": "high", "source": "cache_hit_estimate"}

    inferred = (features or {}).get("inferred") or {}
    tris = max(int(inferred.get("triangle_count") or 1000), 100)
    height = max(float(inferred.get("build_height_mm") or 20.0), 1.0)
    layer = max(float(config.get("layer_height_mm") or 0.20), 0.06)
    est_layers = height / layer
    supports = bool(config.get("supports"))
    adv = (config.get("advanced_settings") or {}).get("overrides") or {}
    ironing = str(adv.get("ironing_type") or "no ironing") != "no ironing"
    arachne = str(adv.get("wall_generator") or "classic") == "arachne"

    if observed_baseline_s is not None and observed_baseline_s > 0.05:
        base_layer = max(float((baseline_config or config).get("layer_height_mm") or 0.20), 0.06)
        layer_ratio = base_layer / layer
        scale = 0.55 + 0.45 * layer_ratio
        if supports and not bool((baseline_config or {}).get("supports")):
            scale *= 1.15
        if ironing:
            scale *= 1.08
        if arachne and str((((baseline_config or {}).get("advanced_settings") or {}).get("overrides") or {}).get("wall_generator") or "") != "arachne":
            scale *= 1.06
        return {
            "predicted_s": round(max(0.5, float(observed_baseline_s) * scale), 3),
            "confidence": "medium",
            "source": "baseline_calibrated_estimate",
        }

    # Pre-baseline deterministic surrogate from geometry complexity + historical median if compatible
    hist_times = [
        float(r["optimization_runtime_s"])
        for r in (history_records or [])
        if r.get("optimization_runtime_s") is not None and float(r["optimization_runtime_s"]) > 0
    ]
    prior_s = 2.5 + 0.00025 * min(tris, 200000) + 0.015 * est_layers + (6.0 if supports else 0.0)
    if hist_times:
        hist_med = sorted(hist_times)[len(hist_times) // 2]
        prior_s = 0.5 * prior_s + 0.5 * hist_med
    return {
        "predicted_s": round(max(1.0, prior_s), 3),
        "confidence": "low" if not hist_times else "medium",
        "source": "geometry_prior_estimate",
    }


def screen_candidate_multifidelity(
    baseline: dict[str, Any],
    candidate: dict[str, Any],
    brief: Any,
    features: dict[str, Any] | None,
    *,
    observed_baseline_s: float | None = None,
    baseline_config: dict[str, Any] | None = None,
    cached: bool = False,
    history_records: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Screen a candidate through Levels 0, 1, and 2 before expensive Level 3 Bambu Studio slicing."""
    feats = features or {}
    inferred = feats.get("inferred") or {}
    pre = summarize_constraints(pre_slice_constraints(candidate, brief, geometry=feats))
    level0_ok = bool(pre["passed"])
    if not level0_ok:
        return {
            "level0_feasible": False,
            "level1_2_promising": False,
            "eliminated_at": "level_0",
            "reason": "; ".join(r["detail"] for r in pre["results"] if r["status"] != "pass") or "Pre-slice constraint failed.",
            "predicted_eval_s": 0.0,
            "expected_benefit": 0.0,
            "benefit_per_second": 0.0,
            "constraints": pre,
        }

    base_lh = max(float(baseline.get("layer_height_mm") or 0.20), 0.06)
    cand_lh = max(float(candidate.get("layer_height_mm") or 0.20), 0.06)
    base_infill = float(baseline.get("infill_density_pct") or 15)
    cand_infill = float(candidate.get("infill_density_pct") or 15)
    base_walls = int(baseline.get("wall_loops") or 3)
    cand_walls = int(candidate.get("wall_loops") or 3)
    objective = str(candidate.get("objective") or baseline.get("objective") or "balanced")

    curved_pct = float(inferred.get("curved_surface_pct") or 0.0)
    top_area = float(inferred.get("largest_contiguous_top_area_mm2") or inferred.get("top_horizontal_area_mm2") or 0.0)
    thin_z = bool(inferred.get("thin_in_z"))
    supports_on = bool(candidate.get("supports"))
    over_ratio = float(inferred.get("overhang_severity_ratio") or 0.0)

    # Level 1 & 2 analytical expected relative gains (dimensionless 0..1 benefit score)
    # Coarser layer height saves print time (~proportional to layer reduction); finer reduces cusp height on curved faces.
    time_saving_proxy = max(0.0, (cand_lh - base_lh) / max(cand_lh, 0.06)) * (0.65 if not supports_on else 0.25)
    infill_saving_proxy = (0.0 if thin_z else max(0.0, (base_infill - cand_infill) / 100.0) * 0.45)
    wall_saving_proxy = max(0.0, (base_walls - cand_walls) * 0.04)
    pattern_change = 1.0 if candidate.get("infill_pattern") != baseline.get("infill_pattern") and not thin_z else 0.0
    if supports_on and over_ratio >= 0.08:
        # Support-heavy organic meshes show tiny relative return from infill/pattern tweaks.
        infill_saving_proxy *= 0.25
        pattern_change *= 0.25

    base_adv = (baseline.get("advanced_settings") or {}).get("overrides") or {}
    cand_adv = (candidate.get("advanced_settings") or {}).get("overrides") or {}
    ironing_changed = cand_adv.get("ironing_type") != base_adv.get("ironing_type")
    wall_gen_changed = cand_adv.get("wall_generator") != base_adv.get("wall_generator")

    quality_proxy = 0.0
    if cand_lh < base_lh and curved_pct >= 15.0:
        quality_proxy += 0.25 * (curved_pct / 100.0)
    if ironing_changed and top_area >= 200.0:
        quality_proxy += 0.20 if str(cand_adv.get("ironing_type")) != "no ironing" else 0.12
    if wall_gen_changed and (inferred.get("thin_wall_risk") or feats.get("thin_features")):
        quality_proxy += 0.18

    if objective == "visual_quality":
        expected_benefit = quality_proxy * 1.4 + 0.3 * time_saving_proxy + 0.15 * infill_saving_proxy + 0.04 * pattern_change
    elif objective == "fastest":
        expected_benefit = time_saving_proxy * 1.4 + infill_saving_proxy + wall_saving_proxy + 0.06 * pattern_change
    elif objective == "minimum_material":
        expected_benefit = infill_saving_proxy * 1.5 + wall_saving_proxy * 1.4 + 0.2 * time_saving_proxy + 0.05 * pattern_change
    else:
        expected_benefit = time_saving_proxy + infill_saving_proxy + wall_saving_proxy + quality_proxy + 0.06 * pattern_change

    # Layout or orientation changes always carry modest exploration benefit when available
    if candidate.get("rotation_deg") != baseline.get("rotation_deg") or candidate.get("fixed_layout") != baseline.get("fixed_layout"):
        expected_benefit = max(expected_benefit, 0.14)

    cost_info = estimate_evaluation_cost_s(
        feats,
        candidate,
        observed_baseline_s=observed_baseline_s,
        baseline_config=baseline_config or baseline,
        cached=cached,
        history_records=history_records,
    )
    pred_s = max(float(cost_info["predicted_s"]), 0.25)
    # Cost-aware Expected Improvement per Unit Cost (Snoek et al., 2012)
    benefit_per_s = expected_benefit / pred_s

    # Preserve baseline & interaction candidates; eliminate clearly zero-benefit expensive candidates
    is_baseline = candidate.get("family") == "baseline" or candidate.get("configuration_fingerprint") == baseline.get("configuration_fingerprint")
    is_interaction = candidate.get("family") == "interaction"
    promising = is_baseline or is_interaction or cached or expected_benefit >= 0.02

    return {
        "level0_feasible": True,
        "level1_2_promising": promising,
        "eliminated_at": None if promising else "level_1_2",
        "reason": "Promising candidate for Level 3 slicing." if promising else "Expected manufacturing benefit is negligible relative to evaluation cost.",
        "predicted_eval_s": pred_s,
        "cost_source": cost_info["source"],
        "expected_benefit": round(expected_benefit, 4),
        "benefit_per_second": round(benefit_per_s, 6),
        "constraints": pre,
    }


def recommend_automatic_effort(
    brief: Any,
    features: dict[str, Any] | None,
    config: dict[str, Any],
    *,
    observed_baseline_s: float | None = None,
    history_records: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Dynamically size automatic optimization trial cap (1..18) by geometry, relevance, and eval cost."""
    feats = features or {}
    inferred = feats.get("inferred") or {}
    relevance = classify_parameter_relevance(config, brief, feats)
    behaviors = classify_manufacturing_behavior(feats, brief)["classifications"]
    high_rel = sum(1 for v in relevance.values() if v["relevance"] in {"HIGH_RELEVANCE", "REQUIRED"})
    med_rel = sum(1 for v in relevance.values() if v["relevance"] == "MEDIUM_RELEVANCE")

    eval_s = observed_baseline_s
    if eval_s is None:
        eval_s = estimate_evaluation_cost_s(feats, config, history_records=history_records)["predicted_s"]

    over_ratio = float(inferred.get("overhang_severity_ratio") or 0.0)
    top_area = float(inferred.get("largest_contiguous_top_area_mm2") or inferred.get("top_horizontal_area_mm2") or 0.0)
    tris = int(inferred.get("triangle_count") or 0)
    explicit_finish = getattr(brief, "surface_appearance", "") == "high_detail" or "ironing" in str(getattr(brief, "description", "") or "").lower()

    # Heavy expensive geometry (e.g. >30s per slice) with few high-leverage opportunities -> stop early (cap 1-2)
    if eval_s >= 30.0 and high_rel <= 1 and not explicit_finish:
        cap = 1 if (over_ratio >= 0.08 or tris >= 50000) else 2
        reason = (
            f"High baseline evaluation cost (~{eval_s:.1f}s/slice) with limited high-relevance parameter leverage; "
            "capping exploration to avoid wasteful slicing."
        )
    elif eval_s <= 14.0 and (high_rel >= 1 or med_rel >= 2 or top_area >= 250.0):
        # Fast-to-slice part with real opportunities (e.g. plaque, bracket, rocket body)
        cap = 8 if (high_rel >= 2 or explicit_finish) else 5
        reason = (
            f"Low evaluation cost (~{eval_s:.1f}s/slice) and active parameter opportunities "
            f"(high={high_rel}, med={med_rel}) justify targeted exploration."
        )
    elif explicit_finish or "multipart_assembly" in behaviors:
        cap = 6
        reason = "Explicit quality/finish goal or multipart assembly justifies bounded multi-trial comparison."
    else:
        cap = 3
        reason = f"Moderate evaluation cost (~{eval_s:.1f}s/slice); reserving bounded 3-trial check."

    return {
        "max_trials": cap,
        "discretionary_seconds": min(900.0, max(45.0, cap * max(float(eval_s), 5.0) * 1.5)),
        "estimated_eval_s": round(float(eval_s), 2),
        "classifications": behaviors,
        "high_relevance_count": high_rel,
        "medium_relevance_count": med_rel,
        "reason": reason,
    }
