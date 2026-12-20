"""Track 8C.3C auditor, provenance, economics, and stopping tests."""
from __future__ import annotations

from benchmarks.track7e2.problems import Problem
from benchmarks.track8c3.adapters.base import build_pool, run_adapter
from benchmarks.track8c3.evaluation_service import create_service
from benchmarks.track8c3c.economics import single_build_economics
from benchmarks.track8c3c.independent_audit import audit_payload, run_mutation_suite
from benchmarks.track8c3c.stats import holm_adjust, paired_randomization_test
from studio.optimizer.flags import PRODUCTION_ENGINE


def test_production_engine_remains_track6c():
    assert PRODUCTION_ENGINE == "track6c"


def test_build_pool_does_not_uniformly_label_pairwise_stage():
    service = create_service(Problem("separable", 0), trial_budget=4, expense_budget_s=1e6)
    pool, _ = build_pool(service)
    service.close()
    non_baseline = [row for row in pool if not row.get("baseline")]
    assert non_baseline
    assert not all(row.get("stage") == "C_pairwise_interaction" for row in non_baseline)
    orders = {row.get("interaction_order_stage") for row in pool}
    assert "B_single_change" in orders
    assert "C_pairwise_interaction" in orders or "D_higher_order" in orders


def test_pairwise_and_hierarchical_evaluation_orders_can_differ():
    problem = Problem("separable", 0)
    pairwise = run_adapter("PAIRWISE", problem, trial_budget=8)
    hierarchical = run_adapter("HIERARCHICAL_PAIRWISE", problem, trial_budget=8)
    assert pairwise.evaluation_order != hierarchical.evaluation_order


def test_unevaluated_selection_is_rejected():
    instances, report = __import__("benchmarks.track8c3c.independent_audit", fromlist=["_control_fixture"])._control_fixture()
    assert audit_payload(instances, report)["match"]
    instances[0]["rows"][0]["selected_candidate_id"] = "c9999"
    result = audit_payload(instances, report)
    assert result["selected_not_evaluated"] == 1
    assert result["findings"]
    assert not result["match"]


def test_all_mandatory_mutations_detected():
    payload = run_mutation_suite()
    assert payload["n_cases"] >= 30
    assert payload["all_detected"], payload["surviving"]


def test_net_benefit_subtracts_preparation():
    econ = single_build_economics(
        baseline_seconds=100.0,
        selected_seconds=70.0,
        baseline_feasible=True,
        selected_feasible=True,
        baseline_prep_s=5.0,
        optimized_prep_s=65.0,
    )
    assert econ["gross_manufacturing_savings_s"] == 30.0
    assert econ["net_elapsed_benefit_s"] == -30.0


def test_holm_adjusts_complete_family():
    adjusted = holm_adjust([0.01, 0.04, 0.03])
    assert len(adjusted) == 3
    assert adjusted[0] >= 0.01


def test_randomization_p_is_defined():
    result = paired_randomization_test([0.2, 0.3, 0.1, 0.4], [0.5, 0.4, 0.6, 0.5], draws=2000, seed=3)
    assert result["p_value"] is not None
    assert 0.0 < result["p_value"] <= 1.0


def test_ams_adaptive_quantity_changes_evaluations():
    low = run_adapter("AMS_ADAPTIVE", Problem("separable", 1), trial_budget=8, quantity=1)
    high = run_adapter("AMS_ADAPTIVE", Problem("separable", 1), trial_budget=8, quantity=100)
    assert low.eval_count <= high.eval_count
    assert high.eval_count >= 1


def test_mosaic_selects_feasible_or_none():
    result = run_adapter("MOSAIC_EXPERIMENTAL", Problem("separable", 0), trial_budget=8)
    assert result.trace_verified
    assert result.selection_status in {"FEASIBLE_CONFIGURATION_SELECTED", "NO_FEASIBLE_CONFIGURATION_OBSERVED"}
    none = run_adapter("MOSAIC_EXPERIMENTAL", Problem("none_feasible", 0), trial_budget=8)
    assert none.selected_candidate_id is None
