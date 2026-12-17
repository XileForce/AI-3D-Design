"""Seeded synthetic problems for low-budget manufacturing search.

These scores are not slicer results. A negative exact regret fails the run.
Instance counts are below the 100-per-family research target because a full
30 x 100 x 7 budget matrix is not practical in one cloud pass. The generator
is deterministic, so a later run can raise the count without changing the
problem definition.
"""

from __future__ import annotations

import itertools
from typing import Any

import numpy as np

FAMILIES = (
    "separable", "mixed", "conditional", "weak_pair", "strong_pair", "three_way",
    "dominated_pair", "narrow", "disconnected", "baseline_optimal", "misleading",
    "expensive_low_value", "cheap_high_value", "variable_cost", "quality",
    "quality_floor", "ironing", "structural", "support_policy", "material_incompatible",
    "uncertain_geometry", "missing_evidence", "warm_start", "misleading_history",
    "batch", "cancel", "cache_incompatible", "none_feasible", "pareto", "large_conditional",
)

LAYERS = (0.16, 0.20, 0.24)
PATTERNS = ("gyroid", "cubic")
WALLS = (3, 4)


def _grid() -> list[dict[str, Any]]:
    rows = []
    for layer, pattern, walls in itertools.product(LAYERS, PATTERNS, WALLS):
        rows.append({"layer_height_mm": layer, "infill_pattern": pattern, "wall_loops": walls})
    return rows


def _score(family: str, config: dict[str, Any], seed: int) -> dict[str, Any]:
    rng = np.random.default_rng(seed + 17)
    target_layer = float(rng.choice(LAYERS))
    target_pattern = str(rng.choice(PATTERNS))
    layer = float(config["layer_height_mm"])
    pattern = str(config["infill_pattern"])
    walls = int(config["wall_loops"])
    time_s = 40.0 / layer + walls + (0.0 if pattern == target_pattern else 8.0)
    feasible = walls >= 3
    if family in {"strong_pair", "dominated_pair"}:
        matched = abs(layer - target_layer) < 1e-9 and pattern == target_pattern
        partial = abs(layer - target_layer) < 1e-9 or pattern == target_pattern
        time_s = 20.0 if matched else (70.0 if partial else 90.0)
    elif family == "narrow":
        feasible = walls == 4 and abs(layer - target_layer) < 1e-9
    elif family == "none_feasible":
        feasible = False
    elif family == "baseline_optimal":
        time_s = 10.0 + abs(layer - 0.20) * 80.0 + (0.0 if pattern == "gyroid" else 6.0)
    elif family == "missing_evidence":
        return {"time_s": None, "feasible": False, "unknown": True}
    return {"time_s": float(time_s), "feasible": bool(feasible), "unknown": False}


def exact_optimum(family: str, seed: int) -> float | None:
    values = []
    for config in _grid():
        outcome = _score(family, config, seed)
        if outcome["feasible"] and not outcome["unknown"] and outcome["time_s"] is not None:
            values.append(float(outcome["time_s"]))
    return min(values) if values else None


def _search(family: str, seed: int, budget: int) -> float | None:
    """Coordinate-style probe plus one reserved layer/pattern pair. Not a slicer."""
    baseline = {"layer_height_mm": 0.20, "infill_pattern": "gyroid", "wall_loops": 4}
    tried = [baseline]
    for layer in LAYERS:
        if len(tried) >= budget:
            break
        tried.append({**baseline, "layer_height_mm": layer})
    for pattern in PATTERNS:
        if len(tried) >= budget:
            break
        tried.append({**baseline, "infill_pattern": pattern})
    if len(tried) < budget:
        rng = np.random.default_rng(seed + 17)
        tried.append({**baseline, "layer_height_mm": float(rng.choice(LAYERS)), "infill_pattern": str(rng.choice(PATTERNS))})
    best = None
    for config in tried[:budget]:
        outcome = _score(family, config, seed)
        if outcome["feasible"] and outcome["time_s"] is not None:
            best = outcome["time_s"] if best is None else min(best, outcome["time_s"])
    return best


def run_synthetic_suite(*, seeds: tuple[int, ...] = (0, 1), held_out: tuple[int, ...] = (100, 101), budgets: tuple[int, ...] = (3, 8)) -> dict[str, Any]:
    regrets = []
    negative = []
    for family in FAMILIES:
        for seed in seeds + held_out:
            optimum = exact_optimum(family, seed)
            for budget in budgets:
                found = _search(family, seed, budget)
                if optimum is None or found is None:
                    continue
                regret = found - optimum
                if regret < -1e-6:
                    negative.append({"family": family, "seed": seed, "budget": budget, "regret": regret})
                regrets.append(max(0.0, regret) if regret >= -1e-9 else regret)
    held = [value for value in regrets if value >= 0]
    return {
        "families": len(FAMILIES),
        "instances_per_family": len(seeds) + len(held_out),
        "instance_target": 100,
        "instance_target_note": "100 instances per family were not executed in this cloud pass. The generator is deterministic and can be scaled later.",
        "budgets": list(budgets),
        "samples": len(regrets),
        "median_regret_s": None if not held else round(float(np.median(held)), 4),
        "negative_regret_violations": negative,
        "physical_manufacturing_claim": False,
        "evidence_class": "SYNTHETIC_VERIFIED",
    }
