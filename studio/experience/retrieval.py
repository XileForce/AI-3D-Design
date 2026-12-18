"""Confidence-aware advisory experience retrieval with shrinkage.

Shadow-only: never modifies production recommendations or enables historical
influence automatically.
"""

from __future__ import annotations

import math
from typing import Any

OUTCOME_DIMENSIONS = (
    "PRINTER_REPORTED_COMPLETION",
    "VISUALLY_OBSERVED_COMPLETION",
    "USER_REPORTED_OUTCOME",
    "USER_MEASURED_OUTCOME",
    "FUNCTIONAL_TEST_RESULT",
    "CONFIRMED_PHYSICAL_SUCCESS",
    "CONFIRMED_PHYSICAL_FAILURE",
    "UNKNOWN_OUTCOME",
)


def classify_outcome_dimensions(record: dict[str, Any]) -> dict[str, bool]:
    """Keep independent physical evidence dimensions strictly separate."""
    rating = str(record.get("quick_rating") or "").lower()
    completed = record.get("print_completed")
    has_measurement = bool(record.get("has_measurements"))
    has_functional = bool(record.get("functional_test_passed") is not None)
    return {
        "PRINTER_REPORTED_COMPLETION": bool(record.get("printer_reported_complete")),
        "VISUALLY_OBSERVED_COMPLETION": bool(record.get("visually_observed_complete")),
        "USER_REPORTED_OUTCOME": bool(rating or (record.get("original_text") or "").strip()),
        "USER_MEASURED_OUTCOME": has_measurement,
        "FUNCTIONAL_TEST_RESULT": has_functional,
        "CONFIRMED_PHYSICAL_SUCCESS": rating in {"excellent", "good", "acceptable"} and completed == 1 and not record.get("synthetic"),
        "CONFIRMED_PHYSICAL_FAILURE": rating in {"failed"} and not record.get("synthetic"),
        "UNKNOWN_OUTCOME": not rating and completed is None,
    }


def _similarity(query: dict[str, Any], candidate: dict[str, Any]) -> tuple[float, list[str], list[str]]:
    score = 0.0
    total = 0.0
    same: list[str] = []
    diff: list[str] = []
    checks = (
        ("material_family", 2.0),
        ("material_variant", 2.5),
        ("nozzle_mm", 1.5),
        ("layer_height_mm", 1.5),
        ("support_policy", 1.5),
        ("orientation", 1.0),
        ("project_id", 1.5),
        ("geometry_sha256", 3.0),
    )
    for key, weight in checks:
        qv = query.get(key)
        cv = candidate.get(key)
        if qv in (None, "") or cv in (None, ""):
            continue
        total += weight
        if str(qv).lower() == str(cv).lower():
            score += weight
            same.append(key)
        else:
            diff.append(key)
    return (score / total if total > 0 else 0.0), same, diff


def retrieve_shadow_advice(
    query: dict[str, Any],
    history: list[dict[str, Any]],
    *,
    prior_mean: float = 0.5,
    shrinkage_strength: float = 5.0,
) -> dict[str, Any]:
    """Return conservative advisory retrieval with empirical-Bayes shrinkage.

    Excludes synthetic, replayed, and model-only records from physical history.
    """
    eligible = []
    seen_occurrences: set[str] = set()
    for row in history:
        if row.get("synthetic") or row.get("replay") or row.get("model_only"):
            continue
        rating = str(row.get("quick_rating") or "").lower()
        if rating not in {"excellent", "good", "acceptable", "poor", "failed"}:
            continue
        sim, same, diff = _similarity(query, row)
        if sim <= 0.0:
            continue
        occ = str(row.get("occurrence_id") or row.get("physical_print_id") or "")
        is_independent = occ not in seen_occurrences
        if occ:
            seen_occurrences.add(occ)
        y = {"excellent": 1.0, "good": 0.85, "acceptable": 0.65, "poor": 0.25, "failed": 0.0}[rating]
        eligible.append({
            "physical_print_id": row.get("physical_print_id"),
            "occurrence_id": occ,
            "similarity": round(sim, 3),
            "outcome_score": y,
            "rating": rating,
            "independent": is_independent,
            "similarities": same,
            "differences": diff,
        })

    n = len(eligible)
    w_sum = sum(e["similarity"] for e in eligible)
    w_sq_sum = sum(e["similarity"] ** 2 for e in eligible)
    n_eff = (w_sum**2 / w_sq_sum) if w_sq_sum > 0 else 0.0
    weighted_mean = (sum(e["similarity"] * e["outcome_score"] for e in eligible) / w_sum) if w_sum > 0 else prior_mean
    # Shrink strongly toward prior when effective independent sample size is small
    shrunk = (n_eff * weighted_mean + shrinkage_strength * prior_mean) / (n_eff + shrinkage_strength)
    contradictory = any(e["outcome_score"] >= 0.65 for e in eligible) and any(e["outcome_score"] <= 0.25 for e in eligible)
    uncertainty = round(1.0 / math.sqrt(n_eff + 1.0), 3)

    if n_eff < 2.0:
        confidence = "INSUFFICIENT_EVIDENCE"
    elif contradictory:
        confidence = "LOW_CONFIDENCE"
    elif n_eff < 5.0:
        confidence = "PLAUSIBLE"
    else:
        confidence = "SUPPORTED"

    return {
        "advisory_only": True,
        "shadow_only": True,
        "historical_influence_applied": False,
        "sample_size": n,
        "effective_sample_size": round(n_eff, 3),
        "shrunk_success_estimate": round(shrunk, 3),
        "uncertainty": uncertainty,
        "contradictory_history": contradictory,
        "confidence": confidence,
        "matches": sorted(eligible, key=lambda e: e["similarity"], reverse=True)[:10],
        "rationale": (
            "No eligible physical observations match this configuration."
            if n == 0
            else f"Based on {n} physical observation(s) (n_eff={n_eff:.2f}); shrunk toward {prior_mean:.2f} to prevent single-print overconfidence."
        ),
    }
