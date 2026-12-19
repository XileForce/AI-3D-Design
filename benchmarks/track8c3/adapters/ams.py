"""AMS_EXPERIMENTAL adapter over studio.optimizer.ams.run_adaptive_manufacturing_search."""
from __future__ import annotations

from typing import Any

from studio.optimizer.ams import run_adaptive_manufacturing_search

from benchmarks.track8c3.adapters.base import build_pool, evaluate_index, select_result
from benchmarks.track8c3.evaluation_service import EvaluationService


def run_controlled(service: EvaluationService, context: Any, trial_budget: int, collector) -> dict[str, Any]:
    pool, keys = build_pool(service)
    result = run_adaptive_manufacturing_search(
        pool,
        keys,
        evaluate_index(service, pool),
        trial_budget,
        features=dict(context.features),
        brief=context.brief,
        quantity=int(getattr(context, "quantity", 1) or 1),
        cost_fn=lambda index: service.predict_cost(pool[index]["candidate_id"]),
        remaining_expense_fn=lambda: float(service.remaining_budget()["expense_budget_remaining_s"]),
        seed=int(getattr(context, "seed", 0) or 0),
    )
    payload = select_result(service, pool, result, stopping=str(result.get("stopping_reason") or "completed"))
    payload["native_result_keys"] = list(result.keys())
    return payload
