"""Track 8C.3 adapter registration, execution-trace, and information-isolation tests.

Covers all registered adapters (12+), trace verification, and all 7
information-isolation invariants. Deliberately uses small budgets/problems so
the suite stays fast.
"""
from __future__ import annotations

import pytest

from benchmarks.track7e2.problems import Problem
from benchmarks.track8c3.adapters.base import ADAPTER_REGISTRY, build_adapter_trace_registry, run_adapter
from benchmarks.track8c3.evaluation_service import BudgetExhausted, create_service
from benchmarks.track8c3.information_isolation import (
    _all_candidate_ids,
    _deep_scan,
    _prefix_k,
    check_reconstruction_immutability,
    check_structural_isolation,
)

ENGINE_IDS = sorted(ADAPTER_REGISTRY)


def test_twelve_plus_adapters_registered():
    assert len(ADAPTER_REGISTRY) >= 12, sorted(ADAPTER_REGISTRY)


def test_adapter_registry_source_fingerprints_verify():
    registry = build_adapter_trace_registry()
    ok, findings = registry.verify_registration_sources()
    assert ok, [str(f) for f in findings]


@pytest.mark.parametrize("engine_id", ENGINE_IDS)
def test_adapter_smoke_execution_and_trace_verified(engine_id):
    problem = Problem("separable", 0)
    result = run_adapter(engine_id, problem, trial_budget=5)
    assert result.error is None, result.error
    assert result.trace_verified, result.trace_findings
    assert result.eval_count >= 1
    assert result.selected_candidate_id is not None
    # Independent evaluation count must match adapter-reported count.
    assert result.summary["eval_count"] == result.eval_count


@pytest.mark.parametrize("engine_id", ENGINE_IDS)
def test_trace_independent_eval_ids_match_service_ledger(engine_id):
    problem = Problem("mixed", 1)
    result = run_adapter(engine_id, problem, trial_budget=4)
    assert result.trace_verified, result.trace_findings


def test_service_never_exposes_outcome_keys_in_candidates():
    problem = Problem("separable", 0)
    service = create_service(problem, trial_budget=2, expense_budget_s=1e6)
    leaks = _deep_scan(service.available_candidates(), {"seconds", "grams", "realized_cost_s", "feasible", "verified"})
    assert not leaks, leaks


def test_service_slots_hide_private_state():
    service = create_service(Problem("separable", 0), trial_budget=1, expense_budget_s=1e6)
    with pytest.raises(TypeError):
        vars(service)
    assert not hasattr(service, "outcomes")
    assert not hasattr(service, "oracle")
    assert not hasattr(service, "hidden")


def test_evaluate_returns_only_single_candidate_outcome():
    problem = Problem("separable", 0)
    service = create_service(problem, trial_budget=2, expense_budget_s=1e6)
    cid = service.available_candidates()[0]["candidate_id"]
    observed = service.evaluate(cid)
    assert observed["candidate_id"] == cid
    # No information about any other candidate is present.
    other_ids = [row["candidate_id"] for row in service.available_candidates() if row["candidate_id"] != cid]
    assert not any(oid in str(observed) for oid in other_ids)


def test_can_afford_predicted_uses_only_predicted_costs():
    problem = Problem("separable", 0)
    # Mutate realized costs far above predicted; affordability must not change.
    mutations = {cid: {"realized_cost_s": 999.0} for cid in _all_candidate_ids(problem)}
    plain = create_service(problem, trial_budget=1, expense_budget_s=100.0)
    mutated = create_service(problem, trial_budget=1, expense_budget_s=100.0, outcome_mutations=mutations)
    for row in plain.available_candidates()[:6]:
        cid = row["candidate_id"]
        assert plain.can_afford_predicted(cid) == mutated.can_afford_predicted(cid)
        assert plain.predict_cost(cid) == mutated.predict_cost(cid)


def test_budget_exhaustion_blocks_further_evaluations():
    problem = Problem("separable", 0)
    service = create_service(problem, trial_budget=1, expense_budget_s=1e6)
    cid = service.available_candidates()[0]["candidate_id"]
    service.evaluate(cid)
    with pytest.raises(BudgetExhausted):
        service.evaluate(cid)


def test_overrun_policy_first_eval_allowed():
    problem = Problem("separable", 0)
    service = create_service(problem, trial_budget=2, expense_budget_s=0.01)
    first = service.available_candidates()[0]["candidate_id"]
    assert service.can_afford_predicted(first) is True  # first eval allowed even if over budget
    service.evaluate(first)
    summary = service.summary()
    assert summary.overrun_count >= 1


def test_ledger_is_chronological_and_frozen():
    import dataclasses

    problem = Problem("separable", 0)
    service = create_service(problem, trial_budget=3, expense_budget_s=1e6)
    ids = [row["candidate_id"] for row in service.available_candidates()[:3]]
    for cid in ids:
        service.evaluate(cid)
    entries = service.summary().ledger
    assert [e["seq"] for e in entries] == [1, 2, 3]
    cumulative = [e["cumulative_cost_s"] for e in entries]
    assert cumulative == sorted(cumulative)
    # Returned ledger entries are defensive copies: mutation must not affect the service.
    mutated = [dict(e) for e in entries]
    mutated[0]["seconds"] = -1.0
    assert service.summary().ledger[0]["seconds"] != -1.0
    # Internal ledger entries are frozen dataclass instances (white-box implementation check).
    internal = service._state()["ledger"]
    assert internal and all(dataclasses.is_dataclass(e) for e in internal)
    with pytest.raises(dataclasses.FrozenInstanceError):
        internal[0].seconds = -1.0  # type: ignore[misc]


def test_structural_isolation_invariants_4_and_5():
    result = check_structural_isolation()
    assert result["ok"], result


def test_reconstruction_immutability_invariant_7():
    result = check_reconstruction_immutability()
    assert result["ok"], result
    assert result["ledger_entries_are_frozen_dataclasses"]
    assert result["frozen_dataclass_mutation_blocked"]
    assert result["copy_mutation_did_not_affect_service"]


@pytest.mark.parametrize("engine_id", ENGINE_IDS)
def test_metamorphic_prefix_isolation_invariants_1_2_3_6(engine_id):
    """Changing hidden future outcomes/costs cannot alter decisions before observation."""
    problem = Problem("separable", 0)
    budget = 5
    base = run_adapter(engine_id, problem, trial_budget=budget)
    order = base.evaluation_order
    k = _prefix_k(order)
    protected = list(dict.fromkeys(order[:k]))
    unprotected = [cid for cid in _all_candidate_ids(problem) if cid not in protected]

    cost_run = run_adapter(engine_id, problem, trial_budget=budget,
                           outcome_mutations={cid: {"realized_cost_s": 37.5} for cid in unprotected})
    assert cost_run.evaluation_order[:k] == order[:k], f"I1 violated for {engine_id}"

    obj_run = run_adapter(engine_id, problem, trial_budget=budget,
                          outcome_mutations={cid: {"seconds": 1.0} for cid in unprotected})
    assert obj_run.evaluation_order[:k] == order[:k], f"I2 violated for {engine_id}"

    combined = {cid: {"seconds": 1.0, "grams": 0.5, "realized_cost_s": 19.0, "feasible": False} for cid in unprotected}
    meta_run = run_adapter(engine_id, problem, trial_budget=budget, outcome_mutations=combined)
    assert meta_run.evaluation_order[:k] == order[:k], f"I3 violated for {engine_id}"
    # Until an altered outcome is actually observed, decisions must be identical.
    altered = set(unprotected)
    positions = [idx for idx, cid in enumerate(meta_run.evaluation_order) if cid in altered]
    boundary = positions[0] if positions else len(meta_run.evaluation_order)
    inclusive = min(len(order), boundary + 1) if positions else len(order)
    assert meta_run.evaluation_order[:inclusive] == order[:inclusive], f"I3 boundary violated for {engine_id}"

    # I6: pre-existing confirmation records on a separate service must not influence development.
    confirmation = create_service(problem, trial_budget=budget, expense_budget_s=1e6)
    for cid in _all_candidate_ids(problem)[:3]:
        confirmation.evaluate(cid)
    confirm_run = run_adapter(engine_id, problem, trial_budget=budget)
    assert confirm_run.evaluation_order == order, f"I6 violated for {engine_id}"
