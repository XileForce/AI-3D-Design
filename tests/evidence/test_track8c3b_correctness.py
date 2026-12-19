"""Track 8C.3B optimizer correctness: lifecycle, feasibility, fallback, isolation."""
from __future__ import annotations

import gc

import pytest

from benchmarks.track7e2.problems import Problem
from benchmarks.track8c3.adapters.base import ADAPTER_REGISTRY, run_adapter
from benchmarks.track8c3.decision_context import FORBIDDEN_CONTEXT_ATTRS, build_decision_context
from benchmarks.track8c3.evaluation_service import create_service, live_service_count
from studio.evidence.invariants import check_budget_ledger_reconciliation

ENGINE_IDS = sorted(ADAPTER_REGISTRY)


def test_service_close_releases_live_count():
    before = live_service_count()
    service = create_service(Problem("separable", 0), trial_budget=2, expense_budget_s=1e6)
    assert live_service_count() == before + 1
    service.evaluate(service.available_candidates()[0]["candidate_id"])
    service.close()
    assert live_service_count() == before
    with pytest.raises(Exception):
        service.available_candidates()


def test_context_manager_closes_service():
    before = live_service_count()
    with create_service(Problem("mixed", 1), trial_budget=1, expense_budget_s=1e6) as service:
        service.evaluate(service.available_candidates()[0]["candidate_id"])
        assert live_service_count() == before + 1
    assert live_service_count() == before


def test_decision_context_hides_privileged_problem_api():
    context = build_decision_context(Problem("separable", 0), trial_budget=4, expense_budget_s=30.0)
    for name in FORBIDDEN_CONTEXT_ATTRS:
        assert not hasattr(context, name)
        assert not hasattr(context.brief, name)


@pytest.mark.parametrize("engine_id", ENGINE_IDS)
def test_none_feasible_never_selects_manufacturing_configuration(engine_id):
    result = run_adapter(engine_id, Problem("none_feasible", 0), trial_budget=8)
    assert result.selected_candidate_id is None
    assert result.selection_status != "FEASIBLE_CONFIGURATION_SELECTED"
    assert result.fallback_used is False
    assert result.trace_verified, result.trace_findings


def test_stub_algorithm_cannot_receive_native_credit_from_fallback():
    import benchmarks.track8c3.adapters.base as base
    import benchmarks.track8c3.adapters.hybrid as hybrid

    original = hybrid.run_controlled

    def stub(service, context, trial_budget, collector):
        cid = service.available_candidates()[0]["candidate_id"]
        service.evaluate(cid)
        return {"selected_candidate_id": None, "stopping_reason": "stub_no_winner"}

    hybrid.run_controlled = stub
    base._IMPORTED_RUNNERS.pop("HYBRID_CURRENT", None)
    try:
        result = run_adapter("HYBRID_CURRENT", Problem("separable", 0), trial_budget=4)
    finally:
        hybrid.run_controlled = original
        base._IMPORTED_RUNNERS.pop("HYBRID_CURRENT", None)
    assert result.native_selected_candidate_id is None
    assert result.selected_candidate_id is None
    assert result.best_observed_candidate_id is not None
    assert result.fallback_used is False
    assert result.selection_source == "none"
    assert result.selection_status == "ALGORITHM_FAILURE"


def test_contradictory_expense_declaration_is_rejected():
    ok, message = check_budget_ledger_reconciliation({
        "budget_id": "budget-control-1",
        "expense_budgets_s": [1.0],
        "max_budget_s": 20.0,
        "cost_ledger": [{"cost_s": 2.0, "cumulative_spent_s": 2.0}, {"cost_s": 3.0, "cumulative_spent_s": 5.0}],
    })
    assert not ok
    assert "contradict" in message


def test_repeated_service_lifecycle_does_not_accumulate():
    gc.collect()
    before = live_service_count()
    for index in range(50):
        service = create_service(Problem("separable", index % 5), trial_budget=1, expense_budget_s=1e6)
        service.evaluate(service.available_candidates()[0]["candidate_id"])
        service.close()
    gc.collect()
    assert live_service_count() == before
