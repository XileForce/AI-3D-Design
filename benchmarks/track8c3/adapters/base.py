"""Adapter registry and shared execution harness for Track 8C.3/8C.3B comparison.

Every adapter invokes the REAL registered production callable (or, for
policy-level baselines, the documented controlled-mode implementation in this
package) with evaluator callbacks wired directly to ``service.evaluate``.
Adapters receive a restricted DecisionContext, never the privileged problem
object. Native algorithm selection is never silently replaced by a fallback.
"""
from __future__ import annotations

import hashlib
import importlib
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

from benchmarks.track8c3.decision_context import DecisionContext, build_decision_context
from benchmarks.track8c3.evaluation_service import (
    BudgetExhausted,
    EvaluationService,
    SealedProblem,
    create_service,
)

SELECTION_STATUSES = (
    "FEASIBLE_CONFIGURATION_SELECTED",
    "NO_FEASIBLE_CONFIGURATION",
    "NO_FEASIBLE_CONFIGURATION_OBSERVED",
    "EVALUATION_BUDGET_EXHAUSTED",
    "EXPENSE_BUDGET_EXHAUSTED",
    "DEPENDENCY_UNAVAILABLE",
    "ALGORITHM_FAILURE",
    "INVALID_SELECTION",
)

UNSUCCESSFUL_SELECTION_STATUSES = tuple(
    status for status in SELECTION_STATUSES if status != "FEASIBLE_CONFIGURATION_SELECTED"
)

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
    "AMS_EXPERIMENTAL": {
        "module": "benchmarks.track8c3.adapters.ams",
        "callable": "run_controlled",
        "native_module": "studio.optimizer.ams",
        "native_callable": "run_adaptive_manufacturing_search",
        "mode": "native",
    },
    "AMS_ADAPTIVE": {
        "module": "benchmarks.track8c3.adapters.ams_adaptive",
        "callable": "run_controlled",
        "native_module": "studio.optimizer.ams",
        "native_callable": "run_adaptive_manufacturing_search",
        "mode": "native",
    },
    "MOSAIC_EXPERIMENTAL": {
        "module": "benchmarks.track8c3.adapters.mosaic",
        "callable": "run_controlled",
        "native_module": "studio.optimizer.mosaic",
        "native_callable": "run_mosaic",
        "mode": "native",
    },
    "MOSAIC_ADAPTIVE": {
        "module": "benchmarks.track8c3.adapters.mosaic",
        "callable": "run_controlled_adaptive",
        "native_module": "studio.optimizer.mosaic",
        "native_callable": "run_mosaic",
        "mode": "native",
    },
    "MOSAIC_RANDOM_EXPERT": {
        "module": "benchmarks.track8c3.adapters.mosaic",
        "callable": "run_controlled_random_expert",
        "native_module": "studio.optimizer.mosaic",
        "native_callable": "run_mosaic",
        "mode": "native",
    },
    "MOSAIC_DETERMINISTIC_PORTFOLIO": {
        "module": "benchmarks.track8c3.adapters.mosaic",
        "callable": "run_controlled_deterministic",
        "native_module": "studio.optimizer.mosaic",
        "native_callable": "run_mosaic",
        "mode": "native",
    },
}

ENGINE_IDS = tuple(ADAPTER_REGISTRY)

_TRACE_REGISTRY: AlgorithmRegistry | None = None
_TRACE_REGISTRY_FP: str | None = None
_IMPORTED_RUNNERS: dict[str, Callable[..., Any]] = {}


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
    native_selected_candidate_id: Any = None
    best_observed_candidate_id: Any = None
    fallback_selected_candidate_id: Any = None
    fallback_used: bool = False
    fallback_reason: str | None = None
    selection_source: str = "none"
    selection_status: str = "NO_FEASIBLE_CONFIGURATION_OBSERVED"
    operational_selected_candidate_id: Any = None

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
            "native_selected_candidate_id": self.native_selected_candidate_id,
            "best_observed_candidate_id": self.best_observed_candidate_id,
            "fallback_selected_candidate_id": self.fallback_selected_candidate_id,
            "fallback_used": self.fallback_used,
            "fallback_reason": self.fallback_reason,
            "selection_source": self.selection_source,
            "selection_status": self.selection_status,
            "operational_selected_candidate_id": self.operational_selected_candidate_id,
        }


def _registry_fingerprint() -> str:
    payload = {
        engine_id: {key: spec[key] for key in ("module", "callable", "native_module", "native_callable", "mode")}
        for engine_id, spec in ADAPTER_REGISTRY.items()
    }
    return hashlib.sha256(repr(payload).encode("utf-8")).hexdigest()


def build_adapter_trace_registry(*, force: bool = False) -> AlgorithmRegistry:
    """Trusted registry of the controlled adapter implementations themselves."""
    global _TRACE_REGISTRY, _TRACE_REGISTRY_FP
    fingerprint = _registry_fingerprint()
    if not force and _TRACE_REGISTRY is not None and _TRACE_REGISTRY_FP == fingerprint:
        ok, _findings = _TRACE_REGISTRY.verify_registration_sources()
        if ok:
            return _TRACE_REGISTRY
    registrations = []
    for engine_id, spec in ADAPTER_REGISTRY.items():
        registrations.append(
            _register_real_algorithm(
                spec["module"], spec["callable"], engine_id,
                ("service", "context", "budget"), ("controlled", "native"),
            )
        )
    registry = AlgorithmRegistry(registrations)
    _TRACE_REGISTRY = registry
    _TRACE_REGISTRY_FP = fingerprint
    return registry


def _runner_for(engine_id: str) -> Callable[..., Any]:
    spec = ADAPTER_REGISTRY[engine_id]
    cached = _IMPORTED_RUNNERS.get(engine_id)
    if cached is not None:
        return cached
    module = importlib.import_module(spec["module"])
    runner: Callable[..., Any] = getattr(module, spec["callable"])
    _IMPORTED_RUNNERS[engine_id] = runner
    return runner


def objective_value(observed: dict[str, Any]) -> float:
    """Deterministic controlled-comparison objective: minimize production seconds."""
    seconds = float(observed["seconds"])
    if observed["feasible"] and observed["verified"]:
        return seconds
    return 1.0e6 + seconds


def _history_index(history: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {row["candidate_id"]: row for row in history}


def _is_eligible(row: dict[str, Any] | None) -> bool:
    return bool(row and row.get("feasible") and row.get("verified"))


def classify_selection(
    *,
    native_selected: Any,
    history: list[dict[str, Any]],
    domain_size: int,
    stopping_reason: str,
    error: str | None,
    trial_budget: int,
    expense_exhausted: bool,
) -> dict[str, Any]:
    """Independent selection semantics. Never substitutes a fallback winner."""
    index = _history_index(history)
    evaluated_ids = set(index)
    best_observed = None
    feasible_rows = [row for row in history if _is_eligible(row)]
    if feasible_rows:
        best_observed = min(feasible_rows, key=lambda row: row["seconds"])["candidate_id"]

    native_row = index.get(native_selected) if native_selected is not None else None
    native_eligible = _is_eligible(native_row)
    domain_exhausted = len(evaluated_ids) >= int(domain_size) and domain_size > 0
    any_feasible_in_domain_observed = bool(feasible_rows)

    fallback_used = False
    fallback_selected = None
    fallback_reason = None
    operational = None
    selection_source = "none"
    status = "NO_FEASIBLE_CONFIGURATION_OBSERVED"

    if error:
        status = "ALGORITHM_FAILURE"
        selection_source = "none"
    elif native_selected is not None and native_selected not in evaluated_ids:
        if trial_budget <= 0 or not history:
            status = "EVALUATION_BUDGET_EXHAUSTED"
            selection_source = "none"
            native_selected = None
        else:
            status = "INVALID_SELECTION"
            selection_source = "native_invalid"
    elif native_selected is not None and not native_eligible:
        status = "INVALID_SELECTION"
        selection_source = "native_invalid"
    elif native_selected is not None and native_eligible:
        status = "FEASIBLE_CONFIGURATION_SELECTED"
        operational = native_selected
        selection_source = "native"
    else:
        # Native algorithm returned no winner. Do not credit best-observed.
        if domain_exhausted and not any_feasible_in_domain_observed:
            status = "NO_FEASIBLE_CONFIGURATION"
        elif expense_exhausted or stopping_reason in {"expense_or_trial_budget_exhausted", "expense_budget_exhausted"}:
            status = "EXPENSE_BUDGET_EXHAUSTED" if expense_exhausted else "EVALUATION_BUDGET_EXHAUSTED"
            if not any_feasible_in_domain_observed:
                status = "NO_FEASIBLE_CONFIGURATION_OBSERVED" if not expense_exhausted else "EXPENSE_BUDGET_EXHAUSTED"
        elif len(history) >= trial_budget:
            status = "EVALUATION_BUDGET_EXHAUSTED" if not any_feasible_in_domain_observed else "NO_FEASIBLE_CONFIGURATION_OBSERVED"
            if not any_feasible_in_domain_observed:
                status = "NO_FEASIBLE_CONFIGURATION_OBSERVED"
        elif not any_feasible_in_domain_observed:
            status = "NO_FEASIBLE_CONFIGURATION_OBSERVED"
        else:
            # Observed a feasible candidate but the algorithm declined to select it.
            status = "ALGORITHM_FAILURE"
        selection_source = "none"

    if status == "FEASIBLE_CONFIGURATION_SELECTED" and operational is None:
        status = "INVALID_SELECTION"

    return {
        "native_selected_candidate_id": native_selected,
        "best_observed_candidate_id": best_observed,
        "fallback_selected_candidate_id": fallback_selected,
        "fallback_used": fallback_used,
        "fallback_reason": fallback_reason,
        "selection_source": selection_source,
        "selection_status": status,
        "operational_selected_candidate_id": operational,
        "best_feasible_candidate_id": best_observed,
    }


def run_adapter(engine_id: str, problem: Any, *, trial_budget: int,
                expense_budget_s: float = 1.0e6, overrun_policy: str = "first_eval_allowed",
                outcome_mutations: dict[str, dict[str, float]] | None = None,
                service: EvaluationService | None = None,
                collector: TraceCollector | None = None,
                sealed: SealedProblem | None = None,
                context: DecisionContext | None = None,
                quantity: int | None = None,
                close_service: bool = True) -> AdapterResult:
    """Execute one registered adapter against a sealed evaluation service."""
    if engine_id not in ADAPTER_REGISTRY:
        raise KeyError(f"unregistered adapter engine: {engine_id}")
    spec = ADAPTER_REGISTRY[engine_id]
    registry = build_adapter_trace_registry()
    registration = registry.require(engine_id)

    if context is None:
        context = build_decision_context(
            problem, trial_budget=trial_budget, expense_budget_s=expense_budget_s, quantity=quantity,
        )

    input_fp = sha256_json({
        "engine_id": engine_id,
        "seed": getattr(problem, "seed", None),
        "trial_budget": trial_budget,
        "expense_budget_s": expense_budget_s,
        "quantity": context.quantity,
    }) or hashlib.sha256(repr((engine_id, trial_budget)).encode()).hexdigest()
    if collector is None:
        collector = TraceCollector(
            execution_id=f"exec-{uuid.uuid4().hex}",
            algorithm_id=engine_id,
            source_fingerprint=registration.source_fingerprint,
            input_fingerprint=input_fp,
        )
    owns_service = service is None
    if service is None:
        service = create_service(
            problem,
            trial_budget=trial_budget,
            expense_budget_s=expense_budget_s,
            overrun_policy=overrun_policy,
            quantity=context.quantity,
            collector=collector,
            outcome_mutations=outcome_mutations,
            sealed=sealed,
        )

    runner = _runner_for(engine_id)

    collector.record("ALGORITHM_STARTED", payload={"engine_id": engine_id, "native": f"{spec['native_module']}:{spec['native_callable']}"})
    candidates = service.available_candidates()
    collector.record("INPUTS_NORMALIZED", payload={"pool_size": len(candidates), "trial_budget": trial_budget, "expense_budget_s": expense_budget_s})
    collector.record("POOL_GENERATED", payload={"pool_size": len(candidates), "candidate_ids": [row["candidate_id"] for row in candidates]})

    stopping_reason = "completed"
    native_selected = None
    native_keys: list[str] = []
    error = None
    expense_exhausted = False
    try:
        outcome = runner(service, context, trial_budget, collector)
        if isinstance(outcome, dict):
            native_selected = outcome.get("selected_candidate_id")
            stopping_reason = outcome.get("stopping_reason") or stopping_reason
            native_keys = sorted(outcome.get("native_result_keys") or [])
            if outcome.get("selection_status"):
                stopping_reason = outcome.get("stopping_reason") or stopping_reason
    except BudgetExhausted:
        stopping_reason = "expense_or_trial_budget_exhausted"
        expense_exhausted = trial_budget > 0
        if trial_budget <= 0:
            stopping_reason = "evaluation_budget_exhausted"
    except ImportError as exc:
        error = f"{type(exc).__name__}: {exc}"
        stopping_reason = "dependency_unavailable"
    except Exception as exc:  # adapters must fail honestly, never crash-report as pass
        error = f"{type(exc).__name__}: {exc}"
        stopping_reason = "adapter_error"

    history = service.observed_history()
    classified = classify_selection(
        native_selected=native_selected,
        history=history,
        domain_size=service.domain_size(),
        stopping_reason=stopping_reason,
        error=error,
        trial_budget=trial_budget,
        expense_exhausted=expense_exhausted,
    )
    operational = classified["operational_selected_candidate_id"]
    service.mark_selected(operational)

    collector.record(
        "STOPPING_DECISION",
        candidate_id=operational,
        budget_state={"evaluations_completed": len(history)},
        payload={
            "stopping_reason": stopping_reason,
            "error": error,
            "selection_status": classified["selection_status"],
            "native_selected_candidate_id": classified["native_selected_candidate_id"],
            "fallback_used": classified["fallback_used"],
        },
    )
    collector.record(
        "FINAL_SELECTION",
        candidate_id=operational,
        budget_state={"evaluations_completed": len(history)},
        payload={
            "selected_candidate_id": operational,
            "selection_status": classified["selection_status"],
            "selection_source": classified["selection_source"],
            "native_selected_candidate_id": classified["native_selected_candidate_id"],
            "best_observed_candidate_id": classified["best_observed_candidate_id"],
            "fallback_used": classified["fallback_used"],
        },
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
    if classified["selection_status"] == "INVALID_SELECTION":
        verified = False
    result = AdapterResult(
        engine_id=engine_id,
        selected_candidate_id=operational,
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
        native_selected_candidate_id=classified["native_selected_candidate_id"],
        best_observed_candidate_id=classified["best_observed_candidate_id"],
        fallback_selected_candidate_id=classified["fallback_selected_candidate_id"],
        fallback_used=classified["fallback_used"],
        fallback_reason=classified["fallback_reason"],
        selection_source=classified["selection_source"],
        selection_status=classified["selection_status"],
        operational_selected_candidate_id=operational,
    )
    if owns_service and close_service:
        service.close()
    return result


# ---- shared pool construction helpers (observable data only) ----

POOL_KEYS = ["layer_height_mm", "infill_pattern", "infill_density_pct", "wall_loops", "wall_generator",
             "ironing_type", "brim_type", "support_strategy", "rotation_deg", "layout_mode"]


def build_pool(service: EvaluationService) -> tuple[list[dict[str, Any]], list[str]]:
    """Observable pool rows for challenger callables, plus key names.

    Genuine generator stages are preserved. Reference-domain candidates keep
    interaction-order classification derived from observable parameter deltas.
    Non-baseline candidates are never uniformly labeled as pairwise interactions.
    """
    pool = []
    for row in service.available_candidates():
        obs = dict(row["observable"])
        provenance = dict(row.get("provenance") or {})
        obs["candidate_id"] = row["candidate_id"]
        obs["baseline"] = bool(row["baseline"])
        obs["stage"] = provenance.get("stage")
        obs["stage_source"] = provenance.get("stage_source") or "unavailable"
        obs["interaction_order"] = provenance.get("interaction_order")
        obs["interaction_order_stage"] = provenance.get("interaction_order_stage")
        obs["parent_candidate_id"] = provenance.get("parent_candidate_id")
        obs["parameter_changes"] = list(provenance.get("parameter_changes") or [])
        obs["generator_identity"] = provenance.get("generator_identity")
        obs["generation_rationale"] = provenance.get("generation_rationale")
        obs["conditional_activation"] = provenance.get("conditional_activation")
        obs["creation_sequence"] = provenance.get("creation_sequence")
        obs["observations_available_at_generation"] = provenance.get("observations_available_at_generation")
        if obs["stage"] is None and row["baseline"]:
            obs["stage"] = "A_baseline"
            obs["stage_source"] = "baseline_identity"
        pool.append(obs)
    return pool, list(POOL_KEYS)


def evaluate_index(service: EvaluationService, pool: list[dict[str, Any]]):
    """Challenger-style evaluate(index) wired directly to service.evaluate."""
    def evaluate(index: int) -> float:
        observed = service.evaluate(pool[index]["candidate_id"])
        return objective_value(observed)
    return evaluate


def best_observed_feasible(service: EvaluationService) -> str | None:
    history = [row for row in service.observed_history() if row["feasible"] and row["verified"]]
    if not history:
        return None
    return min(history, key=lambda row: row["seconds"])["candidate_id"]


def select_result(service: EvaluationService, pool: list[dict[str, Any]], result: dict[str, Any], *,
                  stopping: str) -> dict[str, Any]:
    selected_index = result.get("selected")
    native = pool[selected_index]["candidate_id"] if isinstance(selected_index, int) and 0 <= selected_index < len(pool) else None
    history = _history_index(service.observed_history())
    stopping_reason = result.get("stopping_reason") or stopping
    if native is None and not any(_is_eligible(row) for row in history.values()):
        stopping_reason = stopping_reason or "no_feasible_configuration_observed"
    return {
        "selected_candidate_id": native,
        "stopping_reason": stopping_reason,
        "native_result_keys": list(result.keys()),
        "native_raw_selected_candidate_id": native,
    }
