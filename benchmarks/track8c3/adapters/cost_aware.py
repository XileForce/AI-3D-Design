"""COST_AWARE_HIERARCHICAL_PAIRWISE adapter.

Invokes the real ``select_hierarchical_pairwise`` with ``cost_fn`` wired ONLY to
``service.predict_cost`` — never realized costs — and affordability checked
through ``service.can_afford_predicted`` against the chronological ledger.
"""
from __future__ import annotations

from typing import Any

from studio.optimizer.challengers_8c import select_hierarchical_pairwise

from benchmarks.track8c3.adapters.base import build_pool, objective_value, select_result
from benchmarks.track8c3.evaluation_service import BudgetExhausted, EvaluationService


def run_controlled(service: EvaluationService, problem: Any, trial_budget: int, collector) -> dict[str, Any]:
    pool, keys = build_pool(service)

    def evaluate(index: int) -> float:
        cid = pool[index]["candidate_id"]
        if not service.can_afford_predicted(cid):
            raise BudgetExhausted(f"cannot afford predicted cost for {cid}")
        return objective_value(service.evaluate(cid))

    def cost_fn(index: int) -> float:
        return service.predict_cost(pool[index]["candidate_id"])

    result = select_hierarchical_pairwise(pool, keys, evaluate, trial_budget, cost_fn=cost_fn)
    return select_result(service, pool, result, stopping="budget_or_pool")
