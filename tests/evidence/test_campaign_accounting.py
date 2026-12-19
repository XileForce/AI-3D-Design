"""Independent campaign-population, slicer, budget, regret, and statistics reconstruction tests."""

from __future__ import annotations

import pytest

from studio.evidence.reconstruction import (
    reconstruct_optimizer_budget,
    reconstruct_population,
    reconstruct_regret_decomposition,
    reconstruct_slicer_aggregation,
    reconstruct_statistics,
)


def codes(findings):
    return {finding.code for finding in findings}


def test_population_reconstructs_exact_logical_job_buckets_without_retry_inflation():
    out = reconstruct_population(
        ["j-success", "j-failed", "j-expected", "j-unexpected", "j-blocked", "j-unavailable", "j-skipped"],
        [
            {"logical_job_id": "j-success", "status": "succeeded", "attempt": 1},
            {"logical_job_id": "j-success", "status": "failed", "attempt": 2},
        ],
    )
    # Conflicting retry outcomes are invalid rather than allowing the retry to inflate success.
    assert out["scheduled"] == 7
    assert out["attempted"] == 1
    assert out["successful"] == 0
    assert out["failed"] == 0
    assert out["unaccounted"] == 7
    assert "CONFLICTING_LOGICAL_JOB_OUTCOMES" in codes(out["findings"])
    assert not out["reconciliation_clean"]

    clean_rows = [
        {"logical_job_id": "j-success", "status": "succeeded"},
        {"logical_job_id": "j-success", "status": "succeeded"},
        {"logical_job_id": "j-failed", "status": "failed"},
        {"logical_job_id": "j-expected", "status": "expected_rejection"},
        {"logical_job_id": "j-unexpected", "status": "unexpected_rejection"},
        {"logical_job_id": "j-blocked", "status": "blocked"},
        {"logical_job_id": "j-unavailable", "status": "unavailable"},
        {"logical_job_id": "j-skipped", "status": "skipped"},
    ]
    clean = reconstruct_population(
        ["j-success", "j-failed", "j-expected", "j-unexpected", "j-blocked", "j-unavailable", "j-skipped"],
        clean_rows,
    )
    assert clean["successful"] == 1
    assert clean["failed"] == 1
    assert clean["expected_rejection"] == 1
    assert clean["unexpected_rejection"] == 1
    assert clean["blocked"] == 1
    assert clean["unavailable"] == 1
    assert clean["skipped"] == 1
    assert clean["unaccounted"] == 0
    assert clean["additive_terminal_total"] == 7
    assert clean["reconciliation_clean"]


def test_population_rejects_empty_schedule_unscheduled_rows_and_conflicting_terminal_outcomes():
    empty = reconstruct_population([], [{"logical_job_id": "x", "status": "succeeded"}])
    assert "SCHEDULED_POPULATION_EMPTY" in codes(empty["findings"])
    assert "RESULT_JOB_UNSCHEDULED" in codes(empty["findings"])

    conflict = reconstruct_population(
        ["job"],
        [
            {"logical_job_id": "job", "status": "succeeded"},
            {"logical_job_id": "job", "status": "failed"},
        ],
    )
    assert "CONFLICTING_LOGICAL_JOB_OUTCOMES" in codes(conflict["findings"])
    assert not conflict["reconciliation_clean"]


def test_slicer_aggregation_recomputes_totals_and_never_converts_nulls_to_zero():
    rows = [
        {"case_id": "case-a", "engine": "pairwise", "preparation_duration_s": 1.5, "estimated_print_duration_s": 10.0, "material_usage_g": 2.5, "output_verified": True},
        {"case_id": "case-b", "engine": "pairwise", "preparation_duration_s": 2.0, "estimated_print_duration_s": None, "material_usage_g": 3.0},
        {"case_id": "case-a", "engine": "hybrid", "preparation_duration_s": 1.0, "estimated_print_duration_s": 11.0, "material_usage_g": 2.5, "output_verified": True},
        {"case_id": "case-b", "engine": "hybrid", "preparation_duration_s": 2.5, "estimated_print_duration_s": 9.0, "material_usage_g": None},
    ]
    out = reconstruct_slicer_aggregation(rows, expected_cases=2)
    assert out["logical_jobs"] == 2
    assert out["subprocess_invocations"] == 4
    assert out["verified_output_count"] == 2
    assert out["total_preparation_duration_s"] == pytest.approx(7.0)
    assert out["total_estimated_print_duration_s"] == pytest.approx(30.0)
    assert out["total_material_usage_g"] == pytest.approx(8.0)
    assert out["missing_duration_count"] == 1
    assert out["missing_material_count"] == 1
    assert out["per_engine"]["pairwise"]["cases"] == 2
    assert out["per_engine"]["hybrid"]["mean_prep_s"] == pytest.approx(1.75)
    assert out["comparable_case_coverage"]["comparable"] is True
    assert "SLICER_DURATION_MISSING" in codes(out["findings"])
    assert "SLICER_MATERIAL_MISSING" in codes(out["findings"])


def test_slicer_aggregation_flags_unequal_engine_populations_and_denominator_mismatch():
    rows = [
        {"case_id": "case-a", "engine": "pairwise", "estimated_print_duration_s": 1, "material_usage_g": 1},
        {"case_id": "case-b", "engine": "hybrid", "estimated_print_duration_s": 1, "material_usage_g": 1},
    ]
    out = reconstruct_slicer_aggregation(rows, expected_cases=2)
    assert out["logical_jobs"] == 2
    assert out["comparable_case_coverage"]["comparable"] is False
    assert "SLICER_COMPARABLE_COVERAGE_MISMATCH" in codes(out["findings"])

    mismatch = reconstruct_slicer_aggregation(rows[:1], expected_cases=2)
    assert "SLICER_CASE_DENOMINATOR_MISMATCH" in codes(mismatch["findings"])


def valid_budget_ledger():
    return [
        {"seq": 1, "event_type": "CANDIDATE_ELIGIBILITY_CHECKED", "candidate_id": "a", "eligible": True},
        {"seq": 2, "event_type": "CANDIDATE_ELIGIBILITY_CHECKED", "candidate_id": "b", "eligible": True},
        {"seq": 3, "event_type": "EVALUATION_COMPLETED", "candidate_id": "a", "realized_cost_s": 2.0, "objective_value": 5.0, "configuration_fingerprint": "cfg-a"},
        {"seq": 4, "event_type": "EVALUATION_COMPLETED", "candidate_id": "b", "realized_cost_s": 1.0, "objective_value": 3.0, "configuration_fingerprint": "cfg-b"},
        {"seq": 5, "event_type": "FINAL_SELECTION", "candidate_id": "b"},
        {"seq": 6, "event_type": "STOPPING_DECISION", "stopping_reason": "budget_exhausted"},
    ]


def test_optimizer_budget_reconstructs_evaluations_expense_best_and_eligible_selection():
    out = reconstruct_optimizer_budget(valid_budget_ledger(), budget_trials=2, budget_expense_s=3.0)
    assert out["actual_evaluations"] == 2
    assert out["unique_effective_configurations"] == 2
    assert out["cumulative_expense_s"] == pytest.approx(3.0)
    assert out["budget_overruns"] == []
    assert out["selected_candidate_id"] == "b"
    assert out["selected_candidate_eligible"] is True
    assert out["selected_was_evaluated"] is True
    assert out["best_observed_candidate_id"] == "b"
    assert out["best_observed_value"] == pytest.approx(3.0)
    assert out["stopping_reason"] == "budget_exhausted"
    assert out["matched_comparison_eligible"] is True
    assert not [f for f in out["findings"] if f.severity == "ERROR"]


def test_optimizer_budget_detects_trial_and_expense_overruns():
    out = reconstruct_optimizer_budget(valid_budget_ledger(), budget_trials=1, budget_expense_s=2.5)
    assert {row["dimension"] for row in out["budget_overruns"]} == {"trials", "expense_s"}
    assert "BUDGET_OVERRUN" in codes(out["findings"])
    assert out["matched_comparison_eligible"] is False

    allowed = reconstruct_optimizer_budget(valid_budget_ledger(), budget_trials=1, budget_expense_s=2.5, allow_overrun=True)
    assert allowed["budget_overruns"]
    assert allowed["matched_comparison_eligible"] is True


def test_optimizer_budget_detects_future_cost_leakage_in_stopping_decision():
    ledger = [
        {"seq": 1, "event_type": "CANDIDATE_ELIGIBILITY_CHECKED", "candidate_id": "a", "eligible": True},
        {"seq": 2, "event_type": "EVALUATION_COMPLETED", "candidate_id": "a", "realized_cost_s": 2.0, "objective_value": 4.0},
        {"seq": 3, "event_type": "STOPPING_DECISION", "selected_candidate": "b", "predicted_cost_s": 1.0, "realized_cost_s": 99.0, "decision_used_realized_cost": True, "stopping_reason": "expense_budget_would_be_exceeded"},
        {"seq": 4, "event_type": "FINAL_SELECTION", "candidate_id": "a"},
    ]
    out = reconstruct_optimizer_budget(ledger, budget_expense_s=3.0)
    assert out["future_cost_leakage_detected"] is True
    assert "FUTURE_COST_LEAKAGE" in codes(out["findings"])
    assert out["cumulative_expense_s"] == pytest.approx(2.0)  # cited future cost is not an incurred evaluation cost
    assert out["matched_comparison_eligible"] is False


def test_optimizer_budget_rejects_unevaluated_or_ineligible_selection_and_bad_ordering():
    ledger = valid_budget_ledger()
    ledger[4] = {"seq": 5, "event_type": "FINAL_SELECTION", "candidate_id": "never-evaluated"}
    out = reconstruct_optimizer_budget(ledger)
    assert out["selected_was_evaluated"] is False
    assert "SELECTED_CANDIDATE_NOT_EVALUATED" in codes(out["findings"])
    assert "selected_not_evaluated" in out["matched_comparison_ineligibility_reasons"]

    ineligible = valid_budget_ledger()
    ineligible[1]["eligible"] = False
    out2 = reconstruct_optimizer_budget(ineligible)
    assert out2["selected_candidate_eligible"] is False
    assert "SELECTED_CANDIDATE_INELIGIBLE" in codes(out2["findings"])

    bad_order = list(reversed(valid_budget_ledger()))
    out3 = reconstruct_optimizer_budget(bad_order)
    assert "LEDGER_SEQUENCE_NONMONOTONIC" in codes(out3["findings"])


def test_regret_decomposition_recomputes_canonical_minimize_identity():
    row = {
        "best_domain": 10.0,
        "best_generated": 13.0,
        "best_evaluated": 16.0,
        "selected": 19.0,
        "selected_candidate_id": "cand",
        "evaluated_candidate_ids": ["other", "cand"],
    }
    out = reconstruct_regret_decomposition([row])
    assert out["computational_validity"] == "VALID"
    rec = out["rows"][0]
    assert rec["generation_regret"] == pytest.approx(3.0)
    assert rec["scheduling_regret"] == pytest.approx(3.0)
    assert rec["selection_regret"] == pytest.approx(3.0)
    assert rec["total_regret"] == pytest.approx(9.0)
    assert rec["decomposition_identity_error"] == pytest.approx(0.0)
    assert out["mean_total_regret"] == pytest.approx(9.0)


def test_regret_decomposition_supports_maximize_with_reversed_nested_order():
    row = {
        "best_d": 20.0,
        "best_g": 18.0,
        "best_e": 15.0,
        "obj_selected": 12.0,
        "selected_candidate_id": "cand",
        "evaluated_candidate_ids": ["cand"],
    }
    out = reconstruct_regret_decomposition([row], sense="maximize")
    assert out["computational_validity"] == "VALID"
    assert out["rows"][0]["generation_regret"] == pytest.approx(2.0)
    assert out["rows"][0]["scheduling_regret"] == pytest.approx(3.0)
    assert out["rows"][0]["selection_regret"] == pytest.approx(3.0)
    assert out["rows"][0]["total_regret"] == pytest.approx(8.0)


def test_regret_decomposition_rejects_invalid_order_unevaluated_infeasible_and_global_claims():
    row = {
        "best_domain": 20.0,
        "best_generated": 10.0,  # impossible for a generated subset of the domain under minimization
        "best_evaluated": 15.0,
        "selected": 15.0,
        "selected_candidate_id": "missing",
        "evaluated_candidate_ids": ["actual"],
        "selected_feasible": False,
        "claims_global_optimum": True,
    }
    out = reconstruct_regret_decomposition([row])
    found = codes(out["findings"])
    assert "REGRET_NESTED_DOMAIN_ORDER_INVALID" in found
    assert "REGRET_NEGATIVE_INVALID" in found
    assert "REGRET_SELECTED_NOT_EVALUATED" in found
    assert "REGRET_SELECTED_INFEASIBLE" in found
    assert "GLOBAL_OPTIMUM_CLAIM_UNSUPPORTED" in found
    assert out["computational_validity"] == "INVALID"


def statistical_cases():
    return [
        {"regret": 1.0, "baseline": 0.5, "family": "family-a", "pairing_id": "p1", "input_id": "input-1"},
        {"regret": 2.0, "baseline": 0.5, "family": "family-a", "pairing_id": "p2", "input_id": "input-2"},
        {"regret": 3.0, "baseline": 0.5, "family": "family-b", "pairing_id": "p3", "input_id": "input-3"},
        {"regret": 4.0, "baseline": 0.5, "family": "family-b", "pairing_id": "p4", "input_id": "input-4"},
    ]


def test_statistics_reconstructs_distribution_paired_diffs_and_bootstrap_count():
    reported = {
        "count": 4,
        "mean": 2.5,
        "median": 2.5,
        "p90": 3.7,
        "p95": 3.85,
        "max": 4.0,
        "min": 1.0,
        "families_count": 2,
        "unique_pairing_ids": 4,
        "paired_mean": 2.0,
        "bootstrap_draws": 3,
        "bootstrap_distribution": [2.4, 2.5, 2.6],
    }
    out = reconstruct_statistics(statistical_cases(), reported, baseline_key="baseline")
    assert out["count"] == 4
    assert out["mean"] == pytest.approx(2.5)
    assert out["p90"] == pytest.approx(3.7)
    assert out["p95"] == pytest.approx(3.85)
    assert out["families_count"] == 2
    assert out["unique_pairing_ids"] == 4
    assert out["paired_summary"]["mean"] == pytest.approx(2.0)
    assert out["computational_validity"] == "VALID"
    assert out["experimental_validity"] == "VALID"
    assert not out["reported_metric_mismatches"]


def test_statistics_flags_reported_metric_mismatch_and_unverifiable_bootstrap_count():
    reported = {"count": 4, "mean": 2.49, "bootstrap_draws": 2000}
    out = reconstruct_statistics(statistical_cases(), reported)
    # 2.49 differs by 0.01, beyond the 1e-4 reconstruction tolerance.
    assert any(row["metric"] == "mean" for row in out["reported_metric_mismatches"])
    assert "RECONSTRUCTED_METRIC_MISMATCH" in codes(out["findings"])
    assert "BOOTSTRAP_COUNT_UNVERIFIABLE" in codes(out["findings"])
    assert out["computational_validity"] == "INVALID"


def test_statistics_separates_correct_arithmetic_from_collapsed_experimental_validity():
    collapsed = [
        {"regret": 1.0, "family": "family-a", "input_id": "same-input"},
        {"regret": 2.0, "family": "family-a", "input_id": "same-input"},
        {"regret": 3.0, "family": "family-a", "input_id": "same-input"},
    ]
    out = reconstruct_statistics(collapsed, {"count": 3, "mean": 2.0})
    assert out["mean"] == pytest.approx(2.0)
    assert out["computational_validity"] == "VALID"
    assert out["experimental_validity"] == "INVALID"
    assert "duplicate_input_population" in out["experimental_validity_reasons"]


def test_statistics_rejects_non_finite_values_and_empty_populations():
    bad = reconstruct_statistics([{"regret": float("nan"), "family": "a"}])
    assert bad["computational_validity"] == "INVALID"
    assert "STATISTICS_VALUE_INVALID" in codes(bad["findings"])

    empty = reconstruct_statistics([])
    assert empty["computational_validity"] == "INVALID"
    assert empty["experimental_validity"] == "INVALID"
    assert "STATISTICS_POPULATION_EMPTY" in codes(empty["findings"])



def test_optimizer_budget_validates_causal_availability_prediction_selection_evaluation_order():
    def lifecycle_rows(types):
        rows = []
        for seq, event_type in enumerate(types, 1):
            row = {"seq": seq, "event_type": event_type, "candidate_id": "c"}
            if event_type == "evaluation_completed":
                row.update({"realized_cost_s": 1.0, "objective_value": 2.0})
            rows.append(row)
        seq = len(rows) + 1
        rows.append({"seq": seq, "event_type": "CANDIDATE_ELIGIBILITY_CHECKED", "candidate_id": "c", "eligible": True})
        rows.append({"seq": seq + 1, "event_type": "FINAL_SELECTION", "candidate_id": "c"})
        return rows

    valid = reconstruct_optimizer_budget(lifecycle_rows([
        "available_before_decision", "predicted_cost_s", "selected_candidate", "evaluation_started", "evaluation_completed", "realized_cost_s"
    ]))
    assert "LEDGER_SEMANTIC_ORDER_INVALID" not in codes(valid["findings"])
    assert valid["matched_comparison_eligible"] is True

    invalid = reconstruct_optimizer_budget(lifecycle_rows([
        "available_before_decision", "predicted_cost_s", "evaluation_started", "selected_candidate", "evaluation_completed"
    ]))
    assert "LEDGER_SEMANTIC_ORDER_INVALID" in codes(invalid["findings"])
    assert invalid["matched_comparison_eligible"] is False
    assert "ledger_integrity_invalid" in invalid["matched_comparison_ineligibility_reasons"]


def test_regret_decomposition_compares_producer_reported_components_to_reconstruction():
    row = {
        "best_domain": 10.0,
        "best_generated": 13.0,
        "best_evaluated": 16.0,
        "selected": 19.0,
        "generation_regret": 3.0,
        "scheduling_regret": 3.0,
        "selection_regret": 3.0,
        "total_regret": 99.0,
        "selected_candidate_id": "cand",
        "evaluated_candidate_ids": ["cand"],
    }
    out = reconstruct_regret_decomposition([row])
    assert "REGRET_REPORTED_COMPONENT_MISMATCH" in codes(out["findings"])
    assert out["rows"][0]["reported_component_mismatches"]["total_regret"]["reported"] == 99.0
    assert out["rows"][0]["reported_component_mismatches"]["total_regret"]["reconstructed"] == pytest.approx(9.0)
    assert out["computational_validity"] == "INVALID"

def test_statistics_single_family_without_input_identity_is_limited_not_falsely_collapsed():
    out = reconstruct_statistics([
        {"regret": 1.0, "family": "family-a"},
        {"regret": 2.0, "family": "family-a"},
    ])
    assert out["experimental_validity"] == "LIMITED"
    assert "single_family" in out["experimental_validity_reasons"]
    assert "duplicate_input_population" not in out["experimental_validity_reasons"]
