"""RANDOM_FEASIBLE and MAXIMIN controlled adapters.

MAXIMIN uses the real ``studio.optimizer.diversity`` outcome-blind mixed-variable
distance and incremental acquisition (the same machinery Track 7E.2 uses) to
order evaluations by maximin diversity. RANDOM_FEASIBLE evaluates in a fixed
seeded pseudo-random order. Both select the best evaluated feasible candidate.
"""
from __future__ import annotations

from random import Random
from typing import Any

import numpy as np

from studio.optimizer.diversity import Acquisition, MixedDistance, Parameter

from benchmarks.track8c3.adapters.base import POOL_KEYS, build_pool, objective_value
from benchmarks.track8c3.evaluation_service import EvaluationService

ORDERED = {"layer_height_mm", "infill_density_pct", "wall_loops"}


def _best_feasible(service: EvaluationService) -> str | None:
    history = [row for row in service.observed_history() if row["feasible"] and row["verified"]]
    if not history:
        return None
    return min(history, key=lambda row: row["seconds"])["candidate_id"]


def _assignments_parameters(pool):
    assignments = []
    for row in pool:
        entry = dict(row)
        entry["supports"] = row.get("support_strategy") not in {None, "none"}
        assignments.append(entry)
    full_domain = {}
    for key in POOL_KEYS:
        full_domain[key] = tuple(dict.fromkeys(row.get(key) for row in pool))
    parameters = [
        Parameter(name, "number" if name in ORDERED else "nominal", full_domain[name],
                  active_when=("supports", (True,)) if name == "support_strategy" else None)
        for name in POOL_KEYS
    ]
    return assignments, parameters


def run_controlled_random(service: EvaluationService, problem: Any, trial_budget: int, collector) -> dict[str, Any]:
    pool, _ = build_pool(service)
    order = list(range(len(pool)))
    Random(1337 + int(getattr(problem, "seed", 0) or 0)).shuffle(order)
    # Baseline always first: it is the verified incumbent reference.
    order.sort(key=lambda i: 0 if pool[i]["stage"] == "A_baseline" else 1)
    evaluated = 0
    for index in order:
        if evaluated >= trial_budget:
            break
        if not service.can_afford_predicted(pool[index]["candidate_id"]):
            break
        service.evaluate(pool[index]["candidate_id"])
        evaluated += 1
    return {"selected_candidate_id": _best_feasible(service), "stopping_reason": "budget_or_pool"}


def run_controlled_maximin(service: EvaluationService, problem: Any, trial_budget: int, collector) -> dict[str, Any]:
    pool, _ = build_pool(service)
    assignments, parameters = _assignments_parameters(pool)
    distance = MixedDistance(assignments, parameters)
    acquisition = Acquisition(distance)
    choice = 0  # baseline first
    for _ in range(trial_budget):
        if choice is None:
            break
        if not service.can_afford_predicted(pool[choice]["candidate_id"]):
            break
        service.evaluate(pool[choice]["candidate_id"])
        acquisition.observe(choice)
        allowed = np.ones(len(pool), dtype=bool)
        choice = acquisition.choose(allowed)
    return {"selected_candidate_id": _best_feasible(service), "stopping_reason": "budget_or_pool"}
