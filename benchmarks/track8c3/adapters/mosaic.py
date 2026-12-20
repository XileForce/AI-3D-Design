"""MOSAIC_EXPERIMENTAL adapter over studio.optimizer.mosaic.run_mosaic."""
from __future__ import annotations

from typing import Any

from studio.optimizer.mosaic import run_mosaic

from benchmarks.track8c3.adapters.base import build_pool, evaluate_index, select_result
from benchmarks.track8c3.evaluation_service import EvaluationService


def _run(service: EvaluationService, context: Any, trial_budget: int, *, execution_mode: str, arbitration: str,
         expert_subset: tuple[str, ...] | None = None) -> dict[str, Any]:
    pool, keys = build_pool(service)
    result = run_mosaic(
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
        execution_mode=execution_mode,
        expert_subset=expert_subset,
        arbitration=arbitration,
    )
    payload = select_result(service, pool, result, stopping=str(result.get("stopping_reason") or "completed"))
    payload["native_result_keys"] = list(result.keys())
    payload["expert_log"] = result.get("expert_log")
    return payload


def run_controlled(service: EvaluationService, context: Any, trial_budget: int, collector) -> dict[str, Any]:
    return _run(service, context, trial_budget, execution_mode="FIXED_BUDGET", arbitration="rank_aggregation")


def run_controlled_adaptive(service: EvaluationService, context: Any, trial_budget: int, collector) -> dict[str, Any]:
    return _run(service, context, trial_budget, execution_mode="ADAPTIVE_BUDGET", arbitration="rank_aggregation")


def run_controlled_random_expert(service: EvaluationService, context: Any, trial_budget: int, collector) -> dict[str, Any]:
    return _run(service, context, trial_budget, execution_mode="FIXED_BUDGET", arbitration="random_expert")


def run_controlled_deterministic(service: EvaluationService, context: Any, trial_budget: int, collector) -> dict[str, Any]:
    return _run(service, context, trial_budget, execution_mode="FIXED_BUDGET", arbitration="deterministic_portfolio")
