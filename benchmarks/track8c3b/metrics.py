"""Metric helpers for Track 8C.3B. Independent audit reimplements these separately."""
from __future__ import annotations

from typing import Any

import numpy as np


def normalized_regret(selected_seconds: float | None, baseline_seconds: float, oracle_seconds: float | None,
                      selected_feasible: bool) -> float | None:
    if oracle_seconds is None:
        return None
    if not selected_feasible or selected_seconds is None:
        return 1.0
    denom = max(1e-9, abs(baseline_seconds - oracle_seconds) if baseline_seconds != oracle_seconds else max(abs(baseline_seconds), 1.0))
    return max(0.0, float(selected_seconds) - float(oracle_seconds)) / denom


def opportunity_retained(selected_seconds: float | None, baseline_seconds: float, oracle_seconds: float | None,
                         selected_feasible: bool, baseline_feasible: bool) -> float | None:
    if oracle_seconds is None:
        return None
    opportunity = (baseline_seconds - oracle_seconds) if baseline_feasible else None
    if opportunity is None or opportunity <= 1e-9:
        return 1.0 if selected_feasible else 0.0
    if not selected_feasible or selected_seconds is None:
        return 0.0
    retained = (baseline_seconds - selected_seconds) / opportunity
    return float(max(0.0, min(1.0, retained)))


def summarize(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"n": 0, "mean": None, "median": None, "p90": None, "p95": None, "worst": None}
    arr = np.asarray(values, dtype=np.float64)
    return {
        "n": int(arr.size),
        "mean": float(arr.mean()),
        "median": float(np.median(arr)),
        "p90": float(np.quantile(arr, 0.90)),
        "p95": float(np.quantile(arr, 0.95)),
        "worst": float(arr.max()),
    }


def bootstrap_mean_diff(a: list[float], b: list[float], *, draws: int = 2000, seed: int = 17) -> dict[str, Any]:
    if len(a) != len(b) or not a:
        return {"n": 0, "mean_diff": None, "ci95": [None, None], "draws": draws}
    rng = np.random.default_rng(seed)
    diffs = np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64)
    samples = []
    n = len(diffs)
    for _ in range(draws):
        idx = rng.integers(0, n, size=n)
        samples.append(float(diffs[idx].mean()))
    lo, hi = np.quantile(samples, [0.025, 0.975])
    return {
        "n": n,
        "mean_diff": float(diffs.mean()),
        "ci95": [float(lo), float(hi)],
        "draws": draws,
        "effect_size": float(diffs.mean() / (diffs.std(ddof=1) + 1e-12)),
    }


def holm_adjust(p_values: list[float]) -> list[float]:
    m = len(p_values)
    order = sorted(range(m), key=lambda i: p_values[i])
    adjusted = [0.0] * m
    running = 0.0
    for rank, index in enumerate(order):
        value = min(1.0, (m - rank) * p_values[index])
        running = max(running, value)
        adjusted[index] = running
    return adjusted
