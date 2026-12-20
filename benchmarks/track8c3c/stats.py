"""Paired statistical procedures for Track 8C.3C.

The previous sign-proportion p-value is not used. Primary inference uses paired
mean differences, family-aware bootstrap confidence intervals, and paired
randomization tests, with Holm adjustment across the registered comparison family.
"""
from __future__ import annotations

from typing import Any

import numpy as np


def holm_adjust(p_values: list[float]) -> list[float]:
    m = len(p_values)
    if m == 0:
        return []
    order = sorted(range(m), key=lambda i: p_values[i])
    adjusted = [0.0] * m
    running = 0.0
    for rank, index in enumerate(order):
        value = min(1.0, (m - rank) * float(p_values[index]))
        running = max(running, value)
        adjusted[index] = running
    return adjusted


def paired_mean_difference(a: list[float], b: list[float]) -> dict[str, Any]:
    if len(a) != len(b) or not a:
        return {"n": 0, "mean_diff": None, "ties": 0}
    diffs = np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64)
    ties = int(np.sum(np.abs(diffs) <= 1e-15))
    return {
        "n": int(diffs.size),
        "mean_diff": float(diffs.mean()),
        "median_diff": float(np.median(diffs)),
        "ties": ties,
        "std_diff": float(diffs.std(ddof=1)) if diffs.size > 1 else 0.0,
    }


def family_aware_bootstrap(
    values_a: list[float],
    values_b: list[float],
    families: list[str],
    *,
    draws: int = 2000,
    seed: int = 17,
) -> dict[str, Any]:
    if not (len(values_a) == len(values_b) == len(families)) or not values_a:
        return {"n": 0, "mean_diff": None, "ci95": [None, None], "draws": draws}
    draws = max(2000, int(draws))
    rng = np.random.default_rng(seed)
    diffs = np.asarray(values_a, dtype=np.float64) - np.asarray(values_b, dtype=np.float64)
    grouped: dict[str, np.ndarray] = {}
    for family in sorted(set(families)):
        idx = np.array([i for i, name in enumerate(families) if name == family], dtype=int)
        grouped[family] = idx
    family_names = list(grouped)
    samples = np.empty(draws, dtype=np.float64)
    for draw in range(draws):
        chosen = rng.choice(family_names, size=len(family_names), replace=True)
        parts = []
        for name in chosen:
            idx = grouped[name]
            take = rng.integers(0, idx.size, size=idx.size)
            parts.append(diffs[idx[take]])
        samples[draw] = float(np.concatenate(parts).mean())
    lo, hi = np.quantile(samples, [0.025, 0.975])
    return {
        "n": int(diffs.size),
        "families": len(family_names),
        "mean_diff": float(diffs.mean()),
        "ci95": [float(lo), float(hi)],
        "draws": draws,
        "method": "family_aware_bootstrap",
    }


def paired_randomization_test(
    values_a: list[float],
    values_b: list[float],
    *,
    draws: int = 2000,
    seed: int = 23,
) -> dict[str, Any]:
    """Two-sided paired randomization test of mean difference. Ties contribute 0."""
    if len(values_a) != len(values_b) or not values_a:
        return {"n": 0, "p_value": None, "draws": draws, "observed_mean_diff": None}
    draws = max(2000, int(draws))
    rng = np.random.default_rng(seed)
    diffs = np.asarray(values_a, dtype=np.float64) - np.asarray(values_b, dtype=np.float64)
    observed = float(diffs.mean())
    extreme = 0
    for _ in range(draws):
        signs = rng.choice(np.array([-1.0, 1.0]), size=diffs.size)
        stat = float((diffs * signs).mean())
        if abs(stat) >= abs(observed) - 1e-15:
            extreme += 1
    p = (extreme + 1) / (draws + 1)
    return {
        "n": int(diffs.size),
        "observed_mean_diff": observed,
        "p_value": float(p),
        "draws": draws,
        "ties": int(np.sum(np.abs(diffs) <= 1e-15)),
        "method": "paired_randomization",
        "alternative": "two_sided",
    }


def compare_engines(
    rows: list[dict[str, Any]],
    challenger: str,
    comparator: str,
    *,
    field: str = "normalized_regret",
    draws: int = 2000,
    seed: int = 17,
) -> dict[str, Any]:
    a, b, families = [], [], []
    for instance in rows:
        by_engine = {row["engine_id"]: row for row in instance.get("rows") or []}
        if challenger not in by_engine or comparator not in by_engine:
            continue
        va = by_engine[challenger].get(field)
        vb = by_engine[comparator].get(field)
        if va is None or vb is None:
            continue
        a.append(float(va))
        b.append(float(vb))
        families.append(str(instance.get("family") or "unknown"))
    paired = paired_mean_difference(a, b)
    boot = family_aware_bootstrap(a, b, families, draws=draws, seed=seed)
    rand = paired_randomization_test(a, b, draws=draws, seed=seed + 6)
    return {
        "challenger": challenger,
        "comparator": comparator,
        "field": field,
        "paired": paired,
        "bootstrap": boot,
        "randomization": rand,
        "p_value": rand.get("p_value"),
    }


def analyze_family(
    instances: list[dict[str, Any]],
    comparisons: list[tuple[str, str]],
    *,
    field: str = "normalized_regret",
    draws: int = 2000,
    seed: int = 17,
) -> dict[str, Any]:
    results = []
    p_values = []
    for challenger, comparator in comparisons:
        row = compare_engines(instances, challenger, comparator, field=field, draws=draws, seed=seed)
        results.append(row)
        p_values.append(float(row["p_value"] if row["p_value"] is not None else 1.0))
    adjusted = holm_adjust(p_values)
    for row, adj in zip(results, adjusted):
        row["holm_adjusted_p"] = adj
        row["holm_family_size"] = len(comparisons)
    return {
        "comparisons": results,
        "holm_family_size": len(comparisons),
        "draws": max(2000, int(draws)),
        "method": "paired_randomization_with_family_aware_bootstrap_and_holm",
    }
