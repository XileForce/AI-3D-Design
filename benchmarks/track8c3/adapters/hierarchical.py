"""HIERARCHICAL_PAIRWISE adapter invoking the real select_hierarchical_pairwise."""
from __future__ import annotations

from typing import Any

from studio.optimizer.challengers_8c import select_hierarchical_pairwise

from benchmarks.track8c3.adapters.base import build_pool, evaluate_index, select_result
from benchmarks.track8c3.evaluation_service import EvaluationService


def run_controlled(service: EvaluationService, context: Any, trial_budget: int, collector) -> dict[str, Any]:
    pool, keys = build_pool(service)
    result = select_hierarchical_pairwise(pool, keys, evaluate_index(service, pool), trial_budget)
    return select_result(service, pool, result, stopping="budget_or_pool")
