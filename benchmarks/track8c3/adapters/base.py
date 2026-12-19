"""Adapter registry and shared execution harness for Track 8C.3 controlled comparison.

Every adapter invokes the REAL registered production callable (or, for
policy-level baselines, the documented controlled-mode implementation in this
package) with evaluator callbacks wired directly to ``service.evaluate``.
No adapter stubs search logic, inspects hidden outcomes, or uses prefix
shortcuts such as ``min(outcomes[:6])``.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from studio.evidence.algorithms import (
    AlgorithmRegistry,
    TraceCollector,
    _register_real_algorithm,
    verify_execution_trace,
)
from studio.evidence.provenance import sha256_json

from benchmarks.track8c3.evaluation_service import BudgetExhausted, EvaluationService, create_service

# engine_id -> (adapter module, controlled callable, native production callable description)
ADAPTER_REGISTRY: dict[str, dict[str, Any]] = {
    "TRACK6C_BASELINE": {
        "module": "benchmarks.track8c3.adapters.track6c",
        "callable": "run_controlled",
        "native_module": "studio.optimizer.engine",
        "native_callable": "prepare_with_engine",
        "mode": "controlled",
        "note": "Track 6C production strategy is the fixed baseline policy; controlled mode evaluates the baseline candidate only.",
    },
    "APMS_AUTOMATIC": {
        "module": "benchmarks.track8c3.adapters.apms",
        "callable": "run_controlled_automatic",
        "native_module": "studio.optimizer.search",
        "native_callable": "run_apms",
        "mode": "native",
    },
    "APMS_STANDARD": {
        "module": "benchmarks.track8c3.adapters.apms",
        "callable": "run_controlled_standard",
        "native_module": "studio.optimizer.search",
        "native_callable": "run_apms",
        "mode": "native",
    },
    "HYBRID_CURRENT": {
        "module": "benchmarks.track8c3.adapters.hybrid",
        "callable": "run_controlled",
        "native_module": "studio.optimizer.router",
        "native_callable": "run_adaptive_hybrid",
        "mode": "native",
    },
    "RANDOM_FEASIBLE": {
        "module": "benchmarks.track8c3.adapters.maximin",
        "callable": "run_controlled_random",
        "native_module": "benchmarks.track8c3.adapters.maximin",
        "native_callable": "run_controlled_random",
        "mode": "controlled",
    },
    "MAXIMIN": {
        "module": "benchmarks.track8c3.adapters.maximin",
        "callable": "run_controlled_maximin",
        "native_module": "studio.optimizer.diversity",
        "native_callable": "Acquisition.choose",
        "mode": "native",
    },
    "GEOMETRY_WEIGHTED_MAXIMIN": {
        "module": "benchmarks.track8c3.adapters.geometry_maximin",
        "callable": "run_controlled",
        "native_module": "studio.optimizer.diversity",
        "native_callable": "relevance",
        "mode": "native",
    },
    "PAIRWISE": {
        "module": "benchmarks.track8c3.adapters.pairwise",
        "callable": "run_controlled",
        "native_module": "studio.optimizer.challengers_8c",
        "native_callable": "select_pairwise",
        "mode": "native",
    },
    "HIERARCHICAL_PAIRWISE": {
        "module": "benchmarks.track8c3.adapters.hierarchical",
        "callable": "run_controlled",
        "native_module": "studio.optimizer.challengers_8c",
        "native_callable": "select_hierarchical_pairwise",
        "mode": "native",
    },
    "COST_AWARE_HIERARCHICAL_PAIRWISE": {
        "module": "benchmarks.track8c3.adapters.cost_aware",
        "callable": "run_controlled",
        "native_module": "studio.optimizer.challengers_8c",
        "native_callable": "select_hierarchical_pairwise",
        "mode": "native",
    },
    "SEQUENTIAL_REFINEMENT": {
        "module": "benchmarks.track8c3.adapters.sequential",
        "callable": "run_controlled_sequential",
        "native_module": "studio.optimizer.diversity",
        "native_callable": "Acquisition.choose",
        "mode": "native",
    },
    "EXTRA_TREES_STYLE_SMBO": {
        "module": "benchmarks.track8c3.adapters.sequential",
        "callable": "run_controlled_smbo",
        "native_module": "studio.optimizer.challengers_8c",
        "native_callable": "select_extra_trees_smbo",
        "mode": "native",
    },
}

ENGINE_IDS = tuple(ADAPTER_REGISTRY)


@dataclass
class AdapterResult:
    engine_id: str
    selected_candidate_id: Any
    best_feasible_candidate_id: Any
    eval_count: int
    evaluation_order: list[str]
    stopping_reason: str
    trace_verified: bool
    trace_findings: list[dict[str, Any]]
    summary: dict[str, Any]
    native_result_keys: list[str] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "engine_id": self.engine_id,
            "selected_candidate_id": self.selected_candidate_id,
            "best_feasible_candidate_id": self.best_feasible_candidate_id,
            "eval_count": self.eval_count,
            "evaluation_order": list(self.evaluation_order),
            "stopping_reason": self.stopping_reason,
            "trace_verified": self.trace_verified,
            "trace_findings": self.trace_findings,
            "summary": self.summary,
            "native_result_keys": list(self.native_result_keys),
            "error": self.error,
        }


def build_adapter_trace_registry() -> AlgorithmRegistry:
    """Trusted registry of the controlled adapter implementations themselves."""
    registrations = []
    seen = set()
    for engine_id, spec in ADAPTER_REGISTRY.items():
        key = (spec["module"], spec["callable"])
        if key in seen:
            # Multiple engine ids may share one controlled callable with different arguments.
            # Register first occurrence only; verification is per engine id with same source.
            pass
        seen.add(key)
        registrations.append(
            _register_real_algorithm(
                spec["module"], spec["callable"], engine_id,
                ("service", "problem", "budget"), ("controlled", "native"),
            )
        )
    return AlgorithmRegistry(registrations)


def objective_value(observed: dict[str, Any]) -> float:
    """Deterministic controlled-comparison objective: minimize production seconds.

    Infeasible or unverified outcomes carry a large finite penalty so no
    algorithm ever receives NaN/inf or a boolean.
    """
    seconds = float(observed["seconds"])
    if observed["feasible"] and observed["verified"]:
        return seconds
    return 1.0e6 + seconds


def run_adapter(engine_id: str, problem: Any, *, trial_budget: int,
                expense_budget_s: float = 1.0e6, overrun_policy: str = "first_eval_allowed",
                outcome_mutations: dict[str, dict[str, float]] | None = None,
                service: EvaluationService | None = None,
                collector: TraceCollector | None = None) -> AdapterResult:
    """Execute one registered adapter against a sealed evaluation service."""
    import importlib

    if engine_id not in ADAPTER_REGISTRY:
        raise KeyError(f"unregistered adapter engine: {engine_id}")
    spec = ADAPTER_REGISTRY[engine_id]
    registry = build_adapter_trace_registry()
    registration = registry.require(engine_id)

    input_fp = sha256_json({
        "engine_id": engine_id,
        "family": getattr(problem, "family", "unknown"),
        "seed": getattr(problem, "seed", None),
        "trial_budget": trial_budget,
        "expense_budget_s": expense_budget_s,
    }) or hashlib.sha256(repr((engine_id, trial_budget)).encode()).hexdigest()
    if collector is None:
        collector = TraceCollector(
            execution_id=f"exec-{uuid.uuid4().hex}",
            algorithm_id=engine_id,
            source_fingerprint=registration.source_fingerprint,
            input_fingerprint=input_fp,
        )
    if service is None:
        service = create_service(
            problem,
            trial_budget=trial_budget,
            expense_budget_s=expense_budget_s,
            overrun_policy=overrun_policy,
            quantity=int(getattr(problem.brief, "expected_production_quantity", 1) or 1),
            collector=collector,
            outcome_mutations=outcome_mutations,
        )

    module = importlib.import_module(spec["module"])
    runner: Callable[..., Any] = getattr(module, spec["callable"])

    collector.record("ALGORITHM_STARTED", payload={"engine_id": engine_id, "native": f"{spec['native_module']}:{spec['native_callable']}"})
    candidates = service.available_candidates()
    collector.record("INPUTS_NORMALIZED", payload={"pool_size": len(candidates), "trial_budget": trial_budget, "expense_budget_s": expense_budget_s})
    collector.record("POOL_GENERATED", payload={"pool_size": len(candidates), "candidate_ids": [row["candidate_id"] for row in candidates]})

    stopping_reason = "completed"
    selected = None
    native_keys: list[str] = []
    error = None
    try:
        outcome = runner(service, problem, trial_budget, collector)
        if isinstance(outcome, dict):
            selected = outcome.get("selected_candidate_id")
            stopping_reason = outcome.get("stopping_reason") or stopping_reason
            native_keys = sorted(outcome.get("native_result_keys") or [])
    except BudgetExhausted:
        stopping_reason = "expense_or_trial_budget_exhausted"
    except Exception as exc:  # adapters must fail honestly, never crash-report as pass
        error = f"{type(exc).__name__}: {exc}"
        stopping_reason = "adapter_error"

    history = service.observed_history()
    if selected is None and history:
        # Fallback policy (never used when the real callable returns cleanly):
        # best evaluated feasible candidate.
        feasible = [row for row in history if row["feasible"] and row["verified"]]
        if feasible:
            selected = min(feasible, key=lambda row: row["seconds"])["candidate_id"]
    service.mark_selected(selected)

    collector.record(
        "STOPPING_DECISION",
        candidate_id=selected,
        budget_state={"evaluations_completed": len(history)},
        payload={"stopping_reason": stopping_reason, "error": error},
    )
    collector.record(
        "FINAL_SELECTION",
        candidate_id=selected,
        budget_state={"evaluations_completed": len(history)},
        payload={"selected_candidate_id": selected},
    )
    collector.record("ALGORITHM_COMPLETED", budget_state={"evaluations_completed": len(history)}, payload={"eval_count": len(history)})

    summary = service.summary()
    independent_ids = [entry["candidate_id"] for entry in summary.ledger]
    verified, findings = verify_execution_trace(
        list(summary.trace_events),
        registry=registry,
        expected_algorithm_id=engine_id,
        independent_eval_ids=independent_ids,
    )
    if error:
        verified = False
    return AdapterResult(
        engine_id=engine_id,
        selected_candidate_id=summary.selected_candidate_id,
        best_feasible_candidate_id=summary.best_feasible_candidate_id,
        eval_count=summary.eval_count,
        evaluation_order=list(independent_ids),
        stopping_reason=stopping_reason,
        trace_verified=bool(verified),
        trace_findings=[getattr(f, "__dict__", dict(f) if isinstance(f, dict) else {"message": str(f)}) for f in findings],
        summary={
            "eval_count": summary.eval_count,
            "unique_evaluated_ids": list(summary.unique_evaluated_ids),
            "realized_expense_s": summary.realized_expense_s,
            "overrun_count": summary.overrun_count,
            "overrun_s": summary.overrun_s,
            "hard_constraint_violations": list(summary.hard_constraint_violations),
        },
        native_result_keys=native_keys,
        error=error,
    )


# ---- shared pool construction helpers (observable data only) ----

POOL_KEYS = ["layer_height_mm", "infill_pattern", "infill_density_pct", "wall_loops", "wall_generator",
             "ironing_type", "brim_type", "support_strategy", "rotation_deg", "layout_mode"]


def build_pool(service: EvaluationService) -> tuple[list[dict[str, Any]], list[str]]:
    """Observable pool rows for challenger callables, plus key names."""
    pool = []
    for row in service.available_candidates():
        obs = dict(row["observable"])
        obs["candidate_id"] = row["candidate_id"]
        obs["stage"] = "A_baseline" if row["baseline"] else "C_pairwise_interaction"
        pool.append(obs)
    return pool, list(POOL_KEYS)


def evaluate_index(service: EvaluationService, pool: list[dict[str, Any]]):
    """Challenger-style evaluate(index) wired directly to service.evaluate."""
    def evaluate(index: int) -> float:
        observed = service.evaluate(pool[index]["candidate_id"])
        return objective_value(observed)
    return evaluate


def select_result(service: EvaluationService, pool: list[dict[str, Any]], result: dict[str, Any], *,
                  stopping: str) -> dict[str, Any]:
    selected_index = result.get("selected")
    selected = pool[selected_index]["candidate_id"] if isinstance(selected_index, int) and 0 <= selected_index < len(pool) else None
    return {
        "selected_candidate_id": selected,
        "stopping_reason": result.get("stopping_reason") or stopping,
        "native_result_keys": list(result.keys()),
    }
