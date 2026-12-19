"""GEOMETRY_WEIGHTED_MAXIMIN adapter.

Uses the real ``studio.optimizer.diversity.relevance`` geometry/inventory-aware
feature weights (the Track 7E.2 weighting path) inside the real MixedDistance
and Acquisition machinery.
"""
from __future__ import annotations

from typing import Any

import numpy as np

from studio.optimizer.diversity import Acquisition, MixedDistance, relevance

from benchmarks.track8c3.adapters.base import build_pool
from benchmarks.track8c3.adapters.maximin import _assignments_parameters, _best_feasible
from benchmarks.track8c3.evaluation_service import EvaluationService


def run_controlled(service: EvaluationService, problem: Any, trial_budget: int, collector) -> dict[str, Any]:
    pool, _ = build_pool(service)
    assignments, parameters = _assignments_parameters(pool)
    weights = relevance(parameters, problem.features, problem.brief)
    distance = MixedDistance(assignments, parameters, weights=weights)
    acquisition = Acquisition(distance)
    choice = 0
    for _ in range(trial_budget):
        if choice is None:
            break
        if not service.can_afford_predicted(pool[choice]["candidate_id"]):
            break
        service.evaluate(pool[choice]["candidate_id"])
        acquisition.observe(choice)
        choice = acquisition.choose(np.ones(len(pool), dtype=bool))
    return {"selected_candidate_id": _best_feasible(service), "stopping_reason": "budget_or_pool"}
