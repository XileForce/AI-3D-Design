"""Canonical benchmark accounting and comparative metrics module (Track 7C/7D).

Single source of truth used by benchmark execution, JSON reports, Markdown
summaries, production assessment, and regression tests.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

DEFAULT_SENSITIVITY_THRESHOLDS: tuple[dict[str, Any], ...] = (
    {"label": "5s", "kind": "seconds", "value": 5.0},
    {"label": "10s", "kind": "seconds", "value": 10.0},
    {"label": "30s", "kind": "seconds", "value": 30.0},
    {"label": "1%", "kind": "percent", "value": 1.0},
    {"label": "2%", "kind": "percent", "value": 2.0},
    {"label": "5%", "kind": "percent", "value": 5.0},
)


def _is_meaningful(baseline_print_s: float, ref_print_s: float, threshold: dict[str, Any]) -> bool:
    saving = baseline_print_s - ref_print_s
    if saving <= 0:
        return False
    if threshold["kind"] == "seconds":
        return saving >= float(threshold["value"])
    if threshold["kind"] == "percent":
        return baseline_print_s > 0 and (saving / baseline_print_s) * 100.0 >= float(threshold["value"])
    raise ValueError(f"Unknown threshold kind: {threshold}")


def _prep_seconds(row: dict[str, Any]) -> float:
    val = row.get("cold_wall_clock_s")
    if val is None:
        val = row.get("preparation_s")
    return float(val or 0.0)


def index_comparable_pairs(
    runs: list[dict[str, Any]],
    *,
    baseline_arm: str = "track6c",
    candidate_arm: str = "apms_automatic",
    reference_arm: str = "apms_standard",
    pipeline: str = "production",
) -> dict[str, Any]:
    """Group runs into comparable (fixture, material) populations with explicit exclusions."""
    by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in runs:
        if row.get("pipeline", pipeline) != pipeline:
            continue
        key = (str(row.get("fixture")), str(row.get("material")), str(row.get("arm")))
        by_key[key] = row

    all_pairs = sorted({(f, m) for (f, m, a) in by_key if a == baseline_arm})
    comparable: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []

    for fixture, material in all_pairs:
        b = by_key.get((fixture, material, baseline_arm))
        c = by_key.get((fixture, material, candidate_arm))
        r = by_key.get((fixture, material, reference_arm)) if reference_arm else None
        if b is None or c is None or (reference_arm and r is None):
            excluded.append({
                "fixture": fixture,
                "material": material,
                "reason": "missing_arm",
            })
            continue
        arms_to_check = [b, c] + ([r] if r is not None else [])
        if not all(bool(x.get("verified")) and x.get("prediction_seconds") is not None for x in arms_to_check):
            excluded.append({
                "fixture": fixture,
                "material": material,
                "reason": "unverified_or_rejected",
                "baseline_verified": bool(b.get("verified")),
                "candidate_verified": bool(c.get("verified")),
                "reference_verified": bool(r.get("verified")) if r is not None else None,
            })
            continue
        comparable.append({
            "fixture": fixture,
            "material": material,
            "baseline": b,
            "candidate": c,
            "reference": r,
        })

    return {
        "total_pairs": len(all_pairs),
        "comparable_count": len(comparable),
        "excluded_count": len(excluded),
        "comparable": comparable,
        "excluded": excluded,
    }


def compute_opportunity_retention(
    comparable: list[dict[str, Any]],
    *,
    threshold: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute opportunity retention by count and magnitude with explicit capping."""
    thresh = threshold or {"label": "5s", "kind": "seconds", "value": 5.0}
    opportunities: list[dict[str, Any]] = []
    for item in comparable:
        b = item["baseline"]
        c = item["candidate"]
        r = item["reference"]
        if r is None:
            continue
        b_t = float(b["prediction_seconds"])
        c_t = float(c["prediction_seconds"])
        r_t = float(r["prediction_seconds"])
        if _reference_violates_quality_contract(b, r):
            continue
        if _is_meaningful(b_t, r_t, thresh):
            ref_saving = b_t - r_t
            raw_cand_saving = b_t - c_t
            capped_cand_saving = max(0.0, min(raw_cand_saving, ref_saving))
            excess_saving = max(0.0, raw_cand_saving - ref_saving)
            retained_flag = _is_meaningful(b_t, c_t, thresh) and capped_cand_saving >= 0.5 * ref_saving
            discovered = raw_cand_saving > 0 and _is_meaningful(b_t, c_t, thresh)
            retained_90 = capped_cand_saving >= PRIMARY_RETENTION_FRACTION * ref_saving and raw_cand_saving > 0
            opportunities.append({
                "fixture": item["fixture"],
                "material": item["material"],
                "baseline_print_s": b_t,
                "reference_print_s": r_t,
                "candidate_print_s": c_t,
                "reference_saving_s": round(ref_saving, 3),
                "candidate_saving_raw_s": round(raw_cand_saving, 3),
                "candidate_saving_capped_s": round(capped_cand_saving, 3),
                "candidate_excess_saving_s": round(excess_saving, 3),
                "retained": retained_flag,
                "discovered": discovered,
                "retained_at_90pct": retained_90,
            })

    opp_count = len(opportunities)
    retained_count = sum(1 for o in opportunities if o["retained"])
    discovered_count = sum(1 for o in opportunities if o["discovered"])
    retained_90_count = sum(1 for o in opportunities if o["retained_at_90pct"])
    ref_total_s = sum(o["reference_saving_s"] for o in opportunities)
    cand_capped_s = sum(o["candidate_saving_capped_s"] for o in opportunities)
    cand_excess_s = sum(o["candidate_excess_saving_s"] for o in opportunities)

    return {
        "threshold": thresh,
        "opportunity_count": opp_count,
        "retained_count": retained_count,
        "retention_by_count": round(retained_count / opp_count, 6) if opp_count > 0 else None,
        "discovery_count": discovered_count,
        "discovery_rate": round(discovered_count / opp_count, 6) if opp_count > 0 else None,
        "retained_at_90pct_count": retained_90_count,
        "retention_by_count_at_90pct": round(retained_90_count / opp_count, 6) if opp_count > 0 else None,
        "reference_total_savings_s": round(ref_total_s, 3),
        "candidate_capped_savings_s": round(cand_capped_s, 3),
        "candidate_excess_savings_s": round(cand_excess_s, 3),
        "retention_by_magnitude": round(cand_capped_s / ref_total_s, 6) if ref_total_s > 0 else None,
        "opportunities": opportunities,
    }


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = (len(ordered) - 1) * (pct / 100.0)
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return ordered[lo]
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (idx - lo)


def compute_comparative_metrics(
    runs: list[dict[str, Any]],
    *,
    baseline_arm: str = "track6c",
    candidate_arm: str = "apms_automatic",
    reference_arm: str = "apms_standard",
    pipeline: str = "production",
    primary_threshold: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute canonical comparative metrics, sensitivity analyses, and populations."""
    pop = index_comparable_pairs(
        runs,
        baseline_arm=baseline_arm,
        candidate_arm=candidate_arm,
        reference_arm=reference_arm,
        pipeline=pipeline,
    )
    comp = pop["comparable"]
    b_prints = [float(x["baseline"]["prediction_seconds"]) for x in comp]
    c_prints = [float(x["candidate"]["prediction_seconds"]) for x in comp]
    r_prints = [float(x["reference"]["prediction_seconds"]) for x in comp if x["reference"] is not None]

    b_preps = [_prep_seconds(x["baseline"]) for x in comp]
    c_preps = [_prep_seconds(x["candidate"]) for x in comp]
    r_preps = [_prep_seconds(x["reference"]) for x in comp if x["reference"] is not None]

    b_mass = [float(x["baseline"].get("filament_grams") or 0.0) for x in comp]
    c_mass = [float(x["candidate"].get("filament_grams") or 0.0) for x in comp]
    r_mass = [float(x["reference"].get("filament_grams") or 0.0) for x in comp if x["reference"] is not None]

    net_benefits = [
        (bp_prep + bp_prt) - (cp_prep + cp_prt)
        for bp_prep, bp_prt, cp_prep, cp_prt in zip(b_preps, b_prints, c_preps, c_prints)
    ]
    overheads = [cp_prep - bp_prep for bp_prep, cp_prep in zip(b_preps, c_preps)]

    # Exclude largest single improvement sensitivity check
    max_saving_idx = max(range(len(comp)), key=lambda i: b_prints[i] - c_prints[i], default=None)
    net_excl_largest = (
        sum(nb for i, nb in enumerate(net_benefits) if i != max_saving_idx)
        if max_saving_idx is not None else 0.0
    )

    thresh = primary_threshold or {"label": "5s", "kind": "seconds", "value": 5.0}
    primary_ret = compute_opportunity_retention(comp, threshold=thresh)
    sensitivity = [
        compute_opportunity_retention(comp, threshold=t)
        for t in DEFAULT_SENSITIVITY_THRESHOLDS
    ]

    # Unnecessary search rate: candidate spent >2s extra prep on a case where reference found <5s saving
    unnecessary_count = 0
    for x in comp:
        ref_t = float(x["reference"]["prediction_seconds"]) if x["reference"] is not None else float(x["baseline"]["prediction_seconds"])
        b_t = float(x["baseline"]["prediction_seconds"])
        if (b_t - ref_t) < 5.0 and (_prep_seconds(x["candidate"]) - _prep_seconds(x["baseline"])) > 2.0:
            unnecessary_count += 1

    return {
        "population": {
            "pipeline": pipeline,
            "baseline_arm": baseline_arm,
            "candidate_arm": candidate_arm,
            "reference_arm": reference_arm,
            "total_pairs": pop["total_pairs"],
            "comparable_count": pop["comparable_count"],
            "excluded_count": pop["excluded_count"],
            "excluded": pop["excluded"],
        },
        "totals": {
            "baseline_print_s": round(sum(b_prints), 3),
            "candidate_print_s": round(sum(c_prints), 3),
            "reference_print_s": round(sum(r_prints), 3) if r_prints else None,
            "baseline_prep_s": round(sum(b_preps), 3),
            "candidate_prep_s": round(sum(c_preps), 3),
            "reference_prep_s": round(sum(r_preps), 3) if r_preps else None,
            "baseline_material_g": round(sum(b_mass), 3),
            "candidate_material_g": round(sum(c_mass), 3),
            "reference_material_g": round(sum(r_mass), 3) if r_mass else None,
            "estimated_print_savings_vs_baseline_s": round(sum(b_prints) - sum(c_prints), 3),
            "net_elapsed_time_benefit_vs_baseline_s": round(sum(net_benefits), 3),
            "net_elapsed_time_benefit_excl_largest_s": round(net_excl_largest, 3),
            "relative_computational_overhead_vs_baseline_s": round(sum(overheads), 3),
        },
        "prep_distribution_s": {
            "baseline_median": round(_percentile(b_preps, 50), 3),
            "candidate_median": round(_percentile(c_preps, 50), 3),
            "reference_median": round(_percentile(r_preps, 50), 3) if r_preps else None,
            "candidate_mean": round(sum(c_preps) / len(c_preps), 3) if c_preps else 0.0,
            "candidate_p90": round(_percentile(c_preps, 90), 3),
            "candidate_worst": round(max(c_preps), 3) if c_preps else 0.0,
        },
        "opportunity_retention": primary_ret,
        "sensitivity": [
            {
                "threshold": s["threshold"],
                "opportunity_count": s["opportunity_count"],
                "retained_count": s["retained_count"],
                "retention_by_count": s["retention_by_count"],
                "retention_by_magnitude": s["retention_by_magnitude"],
                "reference_total_savings_s": s["reference_total_savings_s"],
                "candidate_capped_savings_s": s["candidate_capped_savings_s"],
                "candidate_excess_savings_s": s["candidate_excess_savings_s"],
            }
            for s in sensitivity
        ],
        "unnecessary_search_count": unnecessary_count,
        "unnecessary_search_rate": round(unnecessary_count / len(comp), 4) if comp else 0.0,
    }


# Preregistered before Track 7D.1 tuning. Historical comparisons keep the 5 second
# threshold. New retention-by-count uses 90% of the reference improvement.
PRIMARY_RETENTION_FRACTION = 0.90
HISTORICAL_THRESHOLD = {"label": "5s", "kind": "seconds", "value": 5.0}


def preparation_reduction(
    runs: list[dict[str, Any]],
    *,
    reference_arm: str,
    candidate_arm: str,
    pipeline: str = "production",
) -> dict[str, Any]:
    """Compare preparation time of two engines directly.

    The reference arm is the population being reduced against. It is not silently
    replaced by Track 6C.
    """
    metrics = compute_comparative_metrics(
        runs,
        baseline_arm=reference_arm,
        candidate_arm=candidate_arm,
        reference_arm=reference_arm,
        pipeline=pipeline,
    )
    ref_prep = float(metrics["totals"]["baseline_prep_s"])
    cand_prep = float(metrics["totals"]["candidate_prep_s"])
    paired = []
    for item in index_comparable_pairs(runs, baseline_arm=reference_arm, candidate_arm=candidate_arm, reference_arm=reference_arm, pipeline=pipeline)["comparable"]:
        ref_s = _prep_seconds(item["baseline"])
        cand_s = _prep_seconds(item["candidate"])
        paired.append(0.0 if ref_s <= 0 else (ref_s - cand_s) / ref_s)
    return {
        "reference_arm": reference_arm,
        "candidate_arm": candidate_arm,
        "comparable_count": metrics["population"]["comparable_count"],
        "reference_prep_s": ref_prep,
        "candidate_prep_s": cand_prep,
        "aggregate_reduction_ratio": round((ref_prep - cand_prep) / ref_prep, 6) if ref_prep > 0 else None,
        "median_paired_reduction_ratio": round(_percentile(paired, 50), 6) if paired else None,
        "mean_paired_reduction_ratio": round(sum(paired) / len(paired), 6) if paired else None,
    }


_INELIGIBLE_SAVINGS = {
    "OPTIONAL_QUALITY_TRADEOFF_SAVINGS",
    "UNVERIFIED_QUALITY_SAVINGS",
    "DISALLOWED_SAVINGS",
}


def _reference_violates_quality_contract(baseline: dict[str, Any], reference: dict[str, Any]) -> bool:
    """A faster reference that dropped a required finish is not an opportunity to capture."""
    category = (reference.get("savings_accounting") or {}).get("savings_category")
    if category in _INELIGIBLE_SAVINGS:
        return True
    base_iron = baseline.get("toolpath_ironing_segments")
    ref_iron = reference.get("toolpath_ironing_segments")
    if base_iron is None or ref_iron is None:
        return False
    return int(base_iron) > 0 and int(ref_iron) == 0


def total_slicer_launch_reduction(reference_launches: int, candidate_launches: int) -> float | None:
    """Fraction fewer slicer launches. This is not unnecessary-search reduction."""
    if reference_launches <= 0:
        return None
    return round((reference_launches - candidate_launches) / reference_launches, 6)


def classify_unnecessary_search(row: dict[str, Any]) -> dict[str, Any]:
    """Extra launches are unnecessary only when decision-time evidence did not justify them.

    A search that had positive expected value, a required investigation, or an
    explicit extended-effort request is reasonable even if it later saved no time.
    An engine with no such decision (fixed-budget APMS) counts its extra launches
    as unnecessary when they were spent past a verified baseline.
    """
    launches = int(row.get("actual_slicer_launches") or 0)
    verified = bool(row.get("verified"))
    extra = max(0, launches - 1) if verified else 0
    routing = row.get("routing") or {}
    strategy = routing.get("selected_strategy")
    expected = routing.get("expected_net_benefit_s")
    highest = str(routing.get("highest_opportunity") or "")
    if not verified or extra == 0:
        unnecessary = 0
        justified = True
        justification = "NO_EXTRA_WORK"
    elif strategy is None:
        # Missing routing metadata is not evidence that the work was unjustified.
        unnecessary = None
        justified = None
        justification = "UNKNOWN"
    elif strategy == "BASELINE_ONLY":
        unnecessary = extra
        justified = extra == 0
        justification = "BASELINE_ONLY_WITH_EXTRA_LAUNCHES" if extra else "BASELINE_ONLY"
    elif highest == "REQUIRED_INVESTIGATION" or strategy == "EXTENDED_SEARCH" or (expected is not None and float(expected) > 0):
        unnecessary = 0
        justified = True
        justification = "POSITIVE_EXPECTED_BENEFIT"
    else:
        unnecessary = extra
        justified = False
        justification = "NO_POSITIVE_EXPECTED_BENEFIT"
    return {
        "strategy": strategy,
        "extra_launches": extra,
        "unnecessary_launches": unnecessary,
        "decision_time_justified": justified,
        "decision_justification": justification,
        "retrospective_value": classify_retrospective_value(row),
        "unnecessary_preparation_s": round(_prep_seconds(row), 3) if unnecessary else 0.0,
    }


def classify_retrospective_value(row: dict[str, Any], baseline: dict[str, Any] | None = None) -> str:
    """Engine-neutral outcome of an investigation. Missing telemetry is not waste."""
    if not row.get("verified") or row.get("prediction_seconds") is None:
        return "INSUFFICIENT_EVIDENCE"
    if baseline is None or baseline.get("prediction_seconds") is None:
        return "INSUFFICIENT_EVIDENCE"
    delta = float(baseline["prediction_seconds"]) - float(row["prediction_seconds"])
    if delta >= 5.0:
        return "MEANINGFUL_ELIGIBLE_IMPROVEMENT"
    if delta > 1.0:
        return "MINOR_ELIGIBLE_IMPROVEMENT"
    if delta < -1.0:
        return "NEGATIVE_OUTCOME"
    return "NO_OBSERVED_IMPROVEMENT"


def unnecessary_search_reduction(reference_rows: list[dict[str, Any]], candidate_rows: list[dict[str, Any]]) -> dict[str, Any]:
    ref = [classify_unnecessary_search(row) for row in reference_rows]
    cand = [classify_unnecessary_search(row) for row in candidate_rows]
    unknown = any(item["unnecessary_launches"] is None for item in ref + cand)
    ref_launches = None if unknown else sum(int(item["unnecessary_launches"]) for item in ref)
    cand_launches = None if unknown else sum(int(item["unnecessary_launches"]) for item in cand)
    ref_requests = sum(1 for item in ref if (item["unnecessary_launches"] or 0) > 0)
    cand_requests = sum(1 for item in cand if (item["unnecessary_launches"] or 0) > 0)
    return {
        "reference_unnecessary_launches": ref_launches,
        "candidate_unnecessary_launches": cand_launches,
        "reference_unnecessary_requests": ref_requests,
        "candidate_unnecessary_requests": cand_requests,
        "unnecessary_launch_reduction": None if unknown else total_slicer_launch_reduction(int(ref_launches), int(cand_launches)),
        "unknown_decision_justification": unknown,
        "avoided_unnecessary_requests": None if unknown else ref_requests - cand_requests,
        "reference_classifications": ref,
        "candidate_classifications": cand,
    }


def benefit_distribution(comparable: list[dict[str, Any]]) -> dict[str, Any]:
    """Separate improved, unchanged, and harmed objects. Do not let one case hide the rest."""
    benefits = []
    for item in comparable:
        b_prep = _prep_seconds(item["baseline"])
        c_prep = _prep_seconds(item["candidate"])
        b_print = float(item["baseline"]["prediction_seconds"])
        c_print = float(item["candidate"]["prediction_seconds"])
        benefits.append((b_prep + b_print) - (c_prep + c_print))
    ordered = sorted(benefits, reverse=True)
    improved = sum(1 for value in benefits if value > 1.0)
    harmed = sum(1 for value in benefits if value < -1.0)
    unchanged = len(benefits) - improved - harmed
    excl1 = sum(ordered[1:]) if len(ordered) > 1 else 0.0
    excl2 = sum(ordered[2:]) if len(ordered) > 2 else 0.0
    return {
        "count": len(benefits),
        "improved_fraction": round(improved / len(benefits), 4) if benefits else None,
        "unchanged_fraction": round(unchanged / len(benefits), 4) if benefits else None,
        "harmed_fraction": round(harmed / len(benefits), 4) if benefits else None,
        "worst_case_s": round(min(benefits), 3) if benefits else None,
        "aggregate_s": round(sum(benefits), 3),
        "excluding_largest_s": round(excl1, 3),
        "excluding_two_largest_s": round(excl2, 3),
    }


def reconcile_track7c_results(results_path: Path | None = None) -> dict[str, Any]:
    """Reproduce Track 7C canonical metrics directly from committed reports/track7c_results.json."""
    path = results_path or (Path(__file__).resolve().parents[2] / "reports" / "track7c_results.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    runs = list(data.get("runs") or [])
    metrics = compute_comparative_metrics(
        runs,
        baseline_arm="track6c",
        candidate_arm="apms_automatic",
        reference_arm="apms_standard",
        pipeline="production",
    )
    metrics["discrepancy_notes"] = [
        "Track 7C written assessment reported '7/9 pairs (78%)' by counting dragon (+3s auto vs +1s std) as an opportunity.",
        "Under the canonical >=5s meaningful threshold, there are 8 Standard opportunities (flat_plaque PLA/PETG, overhang PLA/PETG, multi_part_assembly PLA/PETG, saturn_v_rocket_body PETG, held_out_flanged_collar PLA), of which Automatic retained 6 (6/8 = 75.0% by count) and 565/635s = 88.98% by capped magnitude.",
        "Total all-27-pair print-time delta was 568s (auto) vs 636s (std) = 89.31%, because dragon saved 3s under Automatic vs 1s under Standard.",
    ]
    return metrics
