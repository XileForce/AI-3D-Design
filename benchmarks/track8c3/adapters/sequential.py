"""SEQUENTIAL_REFINEMENT and EXTRA_TREES_STYLE_SMBO adapters.

EXTRA_TREES_STYLE_SMBO invokes the real
``studio.optimizer.challengers_8c.select_extra_trees_smbo`` unchanged.
SEQUENTIAL_REFINEMENT is a trust-region-style local refinement built on the
real ``studio.optimizer.diversity`` acquisition machinery: evaluate the
baseline, then repeatedly refine around the incumbent center.
"""
from __future__ import annotations

from typing import Any

import numpy as np

from studio.optimizer.challengers_8c import select_extra_trees_smbo
from studio.optimizer.diversity import Acquisition, MixedDistance

from benchmarks.track8c3.adapters.base import build_pool, evaluate_index, objective_value, select_result
from benchmarks.track8c3.adapters.maximin import _assignments_parameters, _best_feasible
from benchmarks.track8c3.evaluation_service import EvaluationService


def run_controlled_sequential(service: EvaluationService, problem: Any, trial_budget: int, collector) -> dict[str, Any]:
    pool, _ = build_pool(service)
    assignments, parameters = _assignments_parameters(pool)
    distance = MixedDistance(assignments, parameters)
    acquisition = Acquisition(distance)
    ids = [row["candidate_id"] for row in pool]
    incumbent_index = 0
    best_value = None
    choice = 0
    for step in range(trial_budget):
        if choice is None:
            break
        if not service.can_afford_predicted(ids[choice]):
            break
        value = objective_value(service.evaluate(ids[choice]))
        acquisition.observe(choice)
        if best_value is None or value < best_value:
            best_value = value
            incumbent_index = choice
        # Trust-region refinement: after the first evaluation, exploit around
        # the incumbent center; the real acquisition chooses the nearest
        # unevaluated neighbor with a diversity bonus.
        center = incumbent_index if step >= 1 else None
        choice = acquisition.choose(np.ones(len(pool), dtype=bool), center=center)
    return {"selected_candidate_id": _best_feasible(service), "stopping_reason": "budget_or_pool"}


def run_controlled_smbo(service: EvaluationService, problem: Any, trial_budget: int, collector) -> dict[str, Any]:
    pool, keys = build_pool(service)
    result = select_extra_trees_smbo(
        pool, keys, evaluate_index(service, pool), trial_budget,
        seed=int(getattr(problem, "seed", 0) or 0),
        cost_fn=lambda index: service.predict_cost(pool[index]["candidate_id"]),
    )
    return select_result(service, pool, result, stopping="budget_exhausted")
