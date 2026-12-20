"""SEQUENTIAL_REFINEMENT and EXTRA_TREES_STYLE_SMBO adapters."""
from __future__ import annotations

from typing import Any

import numpy as np

from studio.optimizer.challengers_8c import select_extra_trees_smbo
from studio.optimizer.diversity import Acquisition, MixedDistance

from benchmarks.track8c3.adapters.base import best_observed_feasible, build_pool, evaluate_index, objective_value, select_result
from benchmarks.track8c3.adapters.maximin import _assignments_parameters
from benchmarks.track8c3.evaluation_service import EvaluationService


def run_controlled_sequential(service: EvaluationService, context: Any, trial_budget: int, collector) -> dict[str, Any]:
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
        center = incumbent_index if step >= 1 else None
        choice = acquisition.choose(np.ones(len(pool), dtype=bool), center=center)
    selected = best_observed_feasible(service)
    stopping = "budget_or_pool" if selected is not None else "no_feasible_configuration_observed"
    return {"selected_candidate_id": selected, "stopping_reason": stopping}


def run_controlled_smbo(service: EvaluationService, context: Any, trial_budget: int, collector) -> dict[str, Any]:
    pool, keys = build_pool(service)
    result = select_extra_trees_smbo(
        pool, keys, evaluate_index(service, pool), trial_budget,
        seed=int(getattr(context, "seed", 0) or 0),
        cost_fn=lambda index: service.predict_cost(pool[index]["candidate_id"]),
    )
    return select_result(service, pool, result, stopping="budget_exhausted")
