"""Permanent regression tests for generalized cross-field evidence invariants."""

from __future__ import annotations

import copy

import pytest

from benchmarks.track8c2.positive_controls import receipt_for, valid_observations
from benchmarks.track8c3.reproduce_external_mutations import EXTERNAL_MUTATIONS
from studio.evidence.invariants import (
    INVARIANT_CATEGORIES,
    check_aggregate_reconstruction,
    check_budget_ledger_reconciliation,
    check_campaign_population_consistency,
    check_cardinality_bound,
    check_chronological_order,
    check_parent_child_identity,
    check_subset_relation,
)
from studio.evidence.validators import evaluate_contract


def evaluate_mutated(tmp_path, gate, mutate):
    values = valid_observations(tmp_path)
    contract, observations, artifacts = values[gate]
    positive = receipt_for(contract, observations, artifacts=artifacts)
    positive_eval = evaluate_contract(contract, [copy.deepcopy(positive)], base_dir=tmp_path)
    assert positive_eval.status == "PASS"

    mutated_observations = copy.deepcopy(observations)
    mutate(mutated_observations)
    mutated = receipt_for(contract, mutated_observations, artifacts=artifacts)
    return evaluate_contract(contract, [mutated], base_dir=tmp_path)


def test_invariant_category_registry_is_complete():
    assert INVARIANT_CATEGORIES == (
        "CARDINALITY_BOUND",
        "SUBSET_RELATION",
        "CHRONOLOGICAL_ORDER",
        "STATE_MACHINE_VALIDITY",
        "MANDATORY_EVENT_SEQUENCE",
        "DECLARED_ACTUAL_EQUALITY",
        "PARENT_CHILD_IDENTITY",
        "BUDGET_LEDGER_RECONCILIATION",
        "CAMPAIGN_POPULATION_CONSISTENCY",
        "AGGREGATE_RECONSTRUCTION",
    )


@pytest.mark.parametrize("spec", EXTERNAL_MUTATIONS, ids=lambda row: row["mutation_id"])
def test_external_b1_b6_mutations_are_rejected_by_production_contracts(tmp_path, spec):
    def mutate(observations):
        spec["apply"](observations)
        if spec["mutation_id"] == "B6":
            # The strengthened valid fixture adds a redundant max_budget_s field that
            # did not exist in the original external review fixture.
            observations["max_budget_s"] = 1.0

    evaluation = evaluate_mutated(tmp_path, spec["gate_id"], mutate)
    assert evaluation.status == "INVALID_EVIDENCE"
    assert any(finding.code.startswith("CROSS_FIELD_RULE_FAILED:") for finding in evaluation.findings)
    assert not any(finding.code == "INTERNAL_ERROR" for finding in evaluation.findings)


def test_cardinality_bound():
    assert check_cardinality_bound(2, 2, minimum=2) == (True, "")
    ok, message = check_cardinality_bound(200, 2, subset_label="distinct", total_label="frames")
    assert not ok
    assert "cannot exceed" in message


def test_subset_relation():
    assert check_subset_relation(["a", "b"], ["a", "b", "c"]) == (True, "")
    assert not check_subset_relation(["a", "z"], ["a", "b", "c"])[0]
    assert not check_subset_relation(["a", "a"], ["a", "b", "c"])[0]


def test_chronological_order():
    assert check_chronological_order(["2026-01-01T00:00:00Z", "2026-01-01T00:00:01Z"]) == (True, "")
    assert not check_chronological_order(["2026-01-01T00:00:01Z", "2026-01-01T00:00:00Z"])[0]
    assert not check_chronological_order(["2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"], strict=True)[0]


@pytest.mark.parametrize(
    "transitions",
    [
        ["completed", "started"],
        ["started", "completed"],
        ["started", "printing", "completed", "failed"],
        ["started", "printing", "completed", "printing"],
    ],
)
def test_state_machine_invalid_physical_lifetimes(tmp_path, transitions):
    evaluation = evaluate_mutated(tmp_path, "Z", lambda obs: obs.update(lifecycle_transitions=transitions))
    assert evaluation.status == "INVALID_EVIDENCE"
    assert any(finding.code == "CROSS_FIELD_RULE_FAILED:physical_lifecycle_terminal" for finding in evaluation.findings)


def test_mid_print_session_cannot_satisfy_full_physical_lifecycle(tmp_path):
    evaluation = evaluate_mutated(tmp_path, "Z", lambda obs: obs.update(observation_session_class="mid_print"))
    assert evaluation.status == "INVALID_EVIDENCE"
    assert "mid_print" in evaluation.findings[0].message


def test_mandatory_browser_event_sequence(tmp_path):
    evaluation = evaluate_mutated(tmp_path, "J", lambda obs: obs.update(steps_completed=["open"]))
    assert evaluation.status == "INVALID_EVIDENCE"
    assert any(finding.code == "CROSS_FIELD_RULE_FAILED:mandatory_browser_event_sequence" for finding in evaluation.findings)



def test_browser_sequence_allows_additional_instrumentation_without_step_substitution(tmp_path):
    canonical_with_extra = [
        "open", "ui_interact", "submit", "endpoint_executed", "persisted",
        "retry_verified", "history_retrieved", "observer_controls_verified", "diagnostic_screenshot",
    ]
    evaluation = evaluate_mutated(tmp_path, "J", lambda obs: obs.update(steps_completed=canonical_with_extra))
    assert evaluation.status == "PASS"


def test_declared_actual_image_equality(tmp_path):
    size_eval = evaluate_mutated(tmp_path, "E", lambda obs: obs.update(size_bytes=9999999))
    width_eval = evaluate_mutated(tmp_path, "E", lambda obs: obs.update(width=65))
    assert size_eval.status == width_eval.status == "INVALID_EVIDENCE"
    assert any("actual disk size" in finding.message for finding in size_eval.findings)
    assert any("decoded dimensions" in finding.message for finding in width_eval.findings)


def test_declared_actual_persistent_byte_equality(tmp_path):
    evaluation = evaluate_mutated(tmp_path, "E4", lambda obs: obs.update(byte_size=999))
    assert evaluation.status == "INVALID_EVIDENCE"
    assert any(finding.code == "CROSS_FIELD_RULE_FAILED:persistent_declared_actual_equality" for finding in evaluation.findings)


def test_parent_child_identity():
    assert check_parent_child_identity("occ-1", ["frame-1"], child_parent_id=["occ-1"]) == (True, "")
    assert not check_parent_child_identity("occ-1", ["occ-1"], child_parent_id=["occ-1"])[0]
    assert not check_parent_child_identity("occ-1", ["frame-1"], child_parent_id=["occ-2"])[0]


def test_budget_ledger_reconciliation_rejects_unclassified_overrun_and_new_evaluation():
    ok, message = check_budget_ledger_reconciliation({
        "expense_budgets_s": [1.0],
        "cost_ledger": [
            {"cost_s": 2.0, "cumulative_spent_s": 2.0},
            {"cost_s": 3.0, "cumulative_spent_s": 5.0},
        ],
    })
    assert not ok
    assert "started after cumulative spend" in message
    assert "not explicitly classified" in message


def test_budget_ledger_reconciliation_accepts_correctly_classified_single_crossing():
    ok, message = check_budget_ledger_reconciliation({
        "expense_budgets_s": [1.0],
        "cost_ledger": [{"cost_s": 5.0, "cumulative_spent_s": 5.0}],
        "overrun_classified": True,
        "overrun_policy": "finish_initiated_eval",
        "overrun_s": 4.0,
    })
    assert ok, message


def test_campaign_population_consistency():
    assert check_campaign_population_consistency(3, 3, status_counts={"SUCCEEDED": 2, "FAILED": 1}, unaccounted_count=0) == (True, "")
    assert not check_campaign_population_consistency(3, 2, status_counts={"SUCCEEDED": 2, "FAILED": 1}, unaccounted_count=0)[0]
    assert not check_campaign_population_consistency(3, 3, status_counts={"SUCCEEDED": 2}, unaccounted_count=0)[0]


def test_aggregate_reconstruction():
    assert check_aggregate_reconstruction(2.0, [1.0, 2.0, 3.0]) == (True, "")
    assert not check_aggregate_reconstruction(2.1, [1.0, 2.0, 3.0])[0]
    assert not check_aggregate_reconstruction(2.0, [])[0]
