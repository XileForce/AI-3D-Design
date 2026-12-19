"""Cross-field invariant mutation campaign for Track 8C.3.

The campaign combines production-contract integration cases with direct reusable-
invariant cases for categories that are general-purpose rather than tied to one
existing gate.  Every case first verifies its unmutated positive input, then
requires semantic rejection without an evaluator crash.
"""

from __future__ import annotations

import copy
import json
import math
import tempfile
from pathlib import Path
from typing import Any, Callable

import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from benchmarks.track8c2.positive_controls import receipt_for, valid_observations
from benchmarks.track8c3.baseline_audit import tree_fingerprint, utc_now, write_json
from studio.evidence.invariants import (
    INVARIANT_CATEGORIES,
    check_aggregate_reconstruction,
    check_campaign_population_consistency,
    check_cardinality_bound,
    check_chronological_order,
    check_parent_child_identity,
    check_subset_relation,
)
from studio.evidence.validators import evaluate_contract

BROWSER_STEPS = [
    "open", "ui_interact", "submit", "endpoint_executed", "persisted",
    "retry_verified", "history_retrieved", "observer_controls_verified",
]


def setobs(**values):
    def mutate(obs, receipt, base_dir):
        obs.update(copy.deepcopy(values))
    return mutate


def invariant_case(case_id: str, category: str, positive: Callable[[], tuple[bool, str]], mutated: Callable[[], tuple[bool, str]], description: str) -> dict[str, Any]:
    return {
        "case_id": case_id,
        "category": category,
        "kind": "direct_invariant",
        "positive": positive,
        "mutated": mutated,
        "description": description,
    }


def contract_case(case_id: str, category: str, gate: str, mutate: Callable[[dict[str, Any], dict[str, Any], Path], None], description: str) -> dict[str, Any]:
    return {
        "case_id": case_id,
        "category": category,
        "kind": "production_contract",
        "gate": gate,
        "mutate": mutate,
        "description": description,
    }


def build_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    # CARDINALITY_BOUND: five independent population/cardinality attacks.
    cases += [
        contract_case("cardinality_unique_inputs_exceed_instances", "CARDINALITY_BOUND", "P", setobs(instances=6000, unique_manufacturing_inputs=12000), "unique manufacturing inputs exceed the confirmation instance population"),
        contract_case("cardinality_geometry_sets_exceed_instances", "CARDINALITY_BOUND", "P", setobs(unique_geometry_feature_sets=6001), "unique geometry feature sets exceed the confirmation instance population"),
        contract_case("cardinality_problem_fingerprints_exceed_instances", "CARDINALITY_BOUND", "P", setobs(unique_problem_fingerprints=6001), "unique problem fingerprints exceed the confirmation instance population"),
        contract_case("cardinality_distinct_frames_exceed_evaluated", "CARDINALITY_BOUND", "H6", setobs(frames_evaluated=2, distinct_frame_count=200), "distinct vision frames exceed evaluated frame population"),
        contract_case("cardinality_instance_rows_exceed_instances", "CARDINALITY_BOUND", "P", setobs(per_instance_records=[{"manufacturing_input_id": f"input-{i}"} for i in range(6001)]), "per-instance row count exceeds the declared instance population"),
    ]

    # SUBSET_RELATION: direct reusable invariant coverage.
    subset_positive = lambda: check_subset_relation(["a", "b"], ["a", "b", "c"])
    cases += [
        invariant_case("subset_member_outside_domain", "SUBSET_RELATION", subset_positive, lambda: check_subset_relation(["a", "z"], ["a", "b", "c"]), "member outside the declared domain"),
        invariant_case("subset_empty_members", "SUBSET_RELATION", subset_positive, lambda: check_subset_relation([], ["a", "b", "c"]), "required non-empty member collection is empty"),
        invariant_case("subset_duplicate_members", "SUBSET_RELATION", subset_positive, lambda: check_subset_relation(["a", "a"], ["a", "b", "c"]), "duplicate child/member identities are rejected"),
        invariant_case("subset_members_not_collection", "SUBSET_RELATION", subset_positive, lambda: check_subset_relation("a", ["a", "b", "c"]), "member input is a string rather than a typed collection"),
        invariant_case("subset_domain_not_collection", "SUBSET_RELATION", subset_positive, lambda: check_subset_relation(["a"], "abc"), "domain input is a string rather than a typed collection"),
    ]

    # CHRONOLOGICAL_ORDER: vision, lifecycle, ledger, strict equality, and malformed timestamps.
    cases += [
        contract_case("chronology_frame_timestamps_reversed", "CHRONOLOGICAL_ORDER", "H6", setobs(frame_timestamps_utc=["2026-01-01T00:00:02Z", "2026-01-01T00:00:01Z"]), "vision frame timestamps are reversed"),
        contract_case("chronology_frame_timestamp_malformed", "CHRONOLOGICAL_ORDER", "H6", setobs(frame_timestamps_utc=["2026-01-01T00:00:01Z", "not-a-time"]), "a vision frame timestamp is malformed"),
        contract_case("chronology_lifecycle_timestamps_reversed", "CHRONOLOGICAL_ORDER", "Z", setobs(lifecycle_transitions=[
            {"event": "started", "timestamp_utc": "2026-01-01T00:00:03Z", "occurrence_id": "physical-occ-1"},
            {"event": "printing", "timestamp_utc": "2026-01-01T00:00:02Z", "occurrence_id": "physical-occ-1"},
            {"event": "completed", "timestamp_utc": "2026-01-01T00:00:01Z", "occurrence_id": "physical-occ-1"},
        ]), "physical lifecycle timestamp order contradicts transition order"),
        contract_case("chronology_ledger_timestamps_reversed", "CHRONOLOGICAL_ORDER", "N", setobs(cost_ledger=[
            {"cost_s": 2.0, "cumulative_spent_s": 2.0, "timestamp_utc": "2026-01-01T00:00:02Z"},
            {"cost_s": 3.0, "cumulative_spent_s": 5.0, "timestamp_utc": "2026-01-01T00:00:01Z"},
        ]), "cost ledger rows have reversed timestamps"),
        invariant_case("chronology_strict_equal_timestamps", "CHRONOLOGICAL_ORDER", lambda: check_chronological_order(["2026-01-01T00:00:00Z", "2026-01-01T00:00:01Z"], strict=True), lambda: check_chronological_order(["2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"], strict=True), "strict ordering rejects equal adjacent timestamps"),
    ]

    # STATE_MACHINE_VALIDITY: physical lifecycle ordering and occurrence attacks.
    cases += [
        contract_case("state_terminal_before_start", "STATE_MACHINE_VALIDITY", "Z", setobs(lifecycle_transitions=["completed", "started"]), "terminal physical lifecycle state precedes initiation"),
        contract_case("state_missing_active_state", "STATE_MACHINE_VALIDITY", "Z", setobs(lifecycle_transitions=["started", "completed"]), "start and terminal states lack active manufacturing evidence"),
        contract_case("state_multiple_terminal_events", "STATE_MACHINE_VALIDITY", "Z", setobs(lifecycle_transitions=["started", "printing", "completed", "failed"]), "contradictory multiple terminal states"),
        contract_case("state_transition_after_terminal", "STATE_MACHINE_VALIDITY", "Z", setobs(lifecycle_transitions=["started", "printing", "completed", "printing"]), "manufacturing activity after terminal completion"),
        contract_case("state_mid_print_cannot_full_lifecycle", "STATE_MACHINE_VALIDITY", "Z", setobs(observation_session_class="mid_print"), "mid-print session cannot satisfy full lifecycle acceptance"),
        contract_case("state_occurrence_mismatch", "STATE_MACHINE_VALIDITY", "Z", setobs(lifecycle_transitions=[
            {"event": "started", "timestamp_utc": "2026-01-01T00:00:00Z", "occurrence_id": "occ-a"},
            {"event": "printing", "timestamp_utc": "2026-01-01T00:00:01Z", "occurrence_id": "occ-a"},
            {"event": "completed", "timestamp_utc": "2026-01-01T00:00:02Z", "occurrence_id": "occ-b"},
        ]), "lifecycle transitions mix two occurrence identities"),
    ]

    # MANDATORY_EVENT_SEQUENCE: missing, reordered, unknown, and duplicate browser steps.
    def steps(value):
        return setobs(steps_completed=value)
    cases += [
        contract_case("sequence_browser_only_open", "MANDATORY_EVENT_SEQUENCE", "J", steps(["open"]), "browser workflow stops after open"),
        contract_case("sequence_browser_missing_endpoint", "MANDATORY_EVENT_SEQUENCE", "J", steps([step for step in BROWSER_STEPS if step != "endpoint_executed"]), "browser workflow omits endpoint execution"),
        contract_case("sequence_browser_out_of_order", "MANDATORY_EVENT_SEQUENCE", "J", steps(["open", "submit", "ui_interact", "endpoint_executed", "persisted", "retry_verified", "history_retrieved", "observer_controls_verified"]), "submit occurs before required UI interaction"),
        contract_case("sequence_browser_missing_observer_verification", "MANDATORY_EVENT_SEQUENCE", "J", steps([step for step in BROWSER_STEPS if step != "observer_controls_verified"]), "browser workflow omits final observer-control verification"),
        contract_case("sequence_browser_duplicate_required_step", "MANDATORY_EVENT_SEQUENCE", "J", steps(BROWSER_STEPS + ["submit"]), "mandatory browser step is repeated"),
    ]

    # DECLARED_ACTUAL_EQUALITY: disk byte and decoded image equality.
    def corrupt_frame(obs, receipt, base_dir):
        (base_dir / "frame.jpg").write_bytes(b"not-a-decodable-jpeg")
    cases += [
        contract_case("equality_frame_size_mismatch", "DECLARED_ACTUAL_EQUALITY", "E", setobs(size_bytes=9999999), "declared live-frame byte size does not match disk"),
        contract_case("equality_frame_width_mismatch", "DECLARED_ACTUAL_EQUALITY", "E", setobs(width=65), "declared live-frame width contradicts decoded image width"),
        contract_case("equality_frame_height_mismatch", "DECLARED_ACTUAL_EQUALITY", "E", setobs(height=49), "declared live-frame height contradicts decoded image height"),
        contract_case("equality_frame_not_decodable", "DECLARED_ACTUAL_EQUALITY", "E", corrupt_frame, "referenced JPEG bytes cannot be decoded"),
        contract_case("equality_persistent_byte_size_mismatch", "DECLARED_ACTUAL_EQUALITY", "E4", setobs(byte_size=4), "persistent frame byte size does not match disk"),
    ]

    # PARENT_CHILD_IDENTITY: direct reusable invariant coverage.
    parent_positive = lambda: check_parent_child_identity("occ-1", ["frame-1", "frame-2"], child_parent_id=["occ-1", "occ-1"])
    cases += [
        invariant_case("parent_empty_parent_id", "PARENT_CHILD_IDENTITY", parent_positive, lambda: check_parent_child_identity("", ["frame-1"], child_parent_id=[""]), "empty parent identity"),
        invariant_case("parent_duplicate_child_ids", "PARENT_CHILD_IDENTITY", parent_positive, lambda: check_parent_child_identity("occ-1", ["frame-1", "frame-1"], child_parent_id=["occ-1", "occ-1"]), "duplicate child frame identities"),
        invariant_case("parent_child_same_identity", "PARENT_CHILD_IDENTITY", parent_positive, lambda: check_parent_child_identity("occ-1", ["occ-1"], child_parent_id=["occ-1"]), "child reuses the parent identity"),
        invariant_case("parent_wrong_attribution", "PARENT_CHILD_IDENTITY", parent_positive, lambda: check_parent_child_identity("occ-1", ["frame-1"], child_parent_id=["occ-2"]), "child is attributed to a different parent occurrence"),
        invariant_case("parent_attribution_cardinality_mismatch", "PARENT_CHILD_IDENTITY", parent_positive, lambda: check_parent_child_identity("occ-1", ["frame-1", "frame-2"], child_parent_id=["occ-1"]), "child parent attribution count does not match child population"),
    ]

    # BUDGET_LEDGER_RECONCILIATION: overrun, policy, reconstruction, and row validity attacks.
    cases += [
        contract_case("budget_b6_overrun_unclassified_new_eval", "BUDGET_LEDGER_RECONCILIATION", "N", setobs(expense_budgets_s=[1.0], max_budget_s=1.0), "B6 overrun has a new evaluation after budget exhaustion and no classified overrun"),
        contract_case("budget_declared_overrun_mismatch", "BUDGET_LEDGER_RECONCILIATION", "N", setobs(expense_budgets_s=[1.0], max_budget_s=1.0, cost_ledger=[{"cost_s": 5.0, "cumulative_spent_s": 5.0}], overrun_classified=True, overrun_policy="finish_initiated_eval", overrun_s=0.5), "declared overrun amount does not reconstruct"),
        contract_case("budget_overrun_missing_policy", "BUDGET_LEDGER_RECONCILIATION", "N", setobs(expense_budgets_s=[1.0], max_budget_s=1.0, cost_ledger=[{"cost_s": 5.0, "cumulative_spent_s": 5.0}], overrun_classified=True, overrun_policy="", overrun_s=4.0), "classified overrun lacks an explicit policy"),
        contract_case("budget_new_eval_after_overrun_even_classified", "BUDGET_LEDGER_RECONCILIATION", "N", setobs(expense_budgets_s=[1.0], max_budget_s=1.0, overrun_classified=True, overrun_policy="first_eval_allowed", overrun_s=4.0), "even a correctly classified overrun cannot start another evaluation after exhaustion"),
        contract_case("budget_cumulative_mismatch", "BUDGET_LEDGER_RECONCILIATION", "N", setobs(cost_ledger=[{"cost_s": 2.0, "cumulative_spent_s": 2.0}, {"cost_s": 3.0, "cumulative_spent_s": 999.0}]), "ledger cumulative spend contradicts chronological rows"),
        contract_case("budget_negative_cost_row", "BUDGET_LEDGER_RECONCILIATION", "N", setobs(cost_ledger=[{"cost_s": -1.0, "cumulative_spent_s": -1.0}]), "cost ledger row has a negative cost"),
    ]

    # CAMPAIGN_POPULATION_CONSISTENCY: complete denominator reconciliation.
    campaign_positive = lambda: check_campaign_population_consistency(3, 3, status_counts={"SUCCEEDED": 2, "FAILED": 1}, unaccounted_count=0)
    cases += [
        invariant_case("campaign_observed_count_mismatch", "CAMPAIGN_POPULATION_CONSISTENCY", campaign_positive, lambda: check_campaign_population_consistency(3, 2, status_counts={"SUCCEEDED": 2, "FAILED": 1}, unaccounted_count=0), "observed campaign count does not match declared denominator"),
        invariant_case("campaign_unaccounted_execution", "CAMPAIGN_POPULATION_CONSISTENCY", campaign_positive, lambda: check_campaign_population_consistency(3, 3, status_counts={"SUCCEEDED": 2, "FAILED": 1}, unaccounted_count=1), "campaign contains an unaccounted execution"),
        invariant_case("campaign_status_sum_mismatch", "CAMPAIGN_POPULATION_CONSISTENCY", campaign_positive, lambda: check_campaign_population_consistency(3, 3, status_counts={"SUCCEEDED": 2}, unaccounted_count=0), "status counts do not reconstruct the denominator"),
        invariant_case("campaign_negative_status_count", "CAMPAIGN_POPULATION_CONSISTENCY", campaign_positive, lambda: check_campaign_population_consistency(3, 3, status_counts={"SUCCEEDED": 4, "FAILED": -1}, unaccounted_count=0), "status population contains a negative count"),
        invariant_case("campaign_status_counts_empty", "CAMPAIGN_POPULATION_CONSISTENCY", campaign_positive, lambda: check_campaign_population_consistency(3, 3, status_counts={}, unaccounted_count=0), "status accounting is empty"),
    ]

    # AGGREGATE_RECONSTRUCTION: raw-value mean reconstruction.
    aggregate_positive = lambda: check_aggregate_reconstruction(2.0, [1.0, 2.0, 3.0])
    cases += [
        invariant_case("aggregate_wrong_declared_mean", "AGGREGATE_RECONSTRUCTION", aggregate_positive, lambda: check_aggregate_reconstruction(2.1, [1.0, 2.0, 3.0]), "declared mean differs from raw values"),
        invariant_case("aggregate_empty_raw_values", "AGGREGATE_RECONSTRUCTION", aggregate_positive, lambda: check_aggregate_reconstruction(2.0, []), "raw population is empty"),
        invariant_case("aggregate_nan_raw_value", "AGGREGATE_RECONSTRUCTION", aggregate_positive, lambda: check_aggregate_reconstruction(2.0, [1.0, math.nan, 3.0]), "raw values contain NaN"),
        invariant_case("aggregate_string_raw_value", "AGGREGATE_RECONSTRUCTION", aggregate_positive, lambda: check_aggregate_reconstruction(2.0, [1.0, "2", 3.0]), "raw values contain a string measurement"),
        invariant_case("aggregate_nan_declared_mean", "AGGREGATE_RECONSTRUCTION", aggregate_positive, lambda: check_aggregate_reconstruction(math.nan, [1.0, 2.0, 3.0]), "declared aggregate is NaN"),
    ]

    return cases


def run_contract_case(spec: dict[str, Any], base_dir: Path) -> dict[str, Any]:
    observations = valid_observations(base_dir)
    contract, positive_obs, artifacts = observations[spec["gate"]]
    positive_receipt = receipt_for(contract, positive_obs, artifacts=artifacts)
    positive_eval = evaluate_contract(contract, [copy.deepcopy(positive_receipt)], base_dir=base_dir)

    mutated_obs = copy.deepcopy(positive_obs)
    mutated_receipt = copy.deepcopy(positive_receipt)
    spec["mutate"](mutated_obs, mutated_receipt, base_dir)
    mutated_receipt["observations"] = mutated_obs
    mutated_eval = evaluate_contract(contract, [mutated_receipt], base_dir=base_dir)
    finding_codes = [finding.code for finding in mutated_eval.findings]
    internal_errors = [finding.code for finding in mutated_eval.findings if finding.code == "INTERNAL_ERROR"]
    detected = positive_eval.status == "PASS" and mutated_eval.status != "PASS" and not internal_errors
    return {
        "case_id": spec["case_id"],
        "category": spec["category"],
        "kind": spec["kind"],
        "gate_id": contract.gate_id,
        "capability": contract.capability,
        "description": spec["description"],
        "positive_control_passes": positive_eval.status == "PASS",
        "positive_status": positive_eval.status,
        "mutated_status": mutated_eval.status,
        "semantic_rejection": mutated_eval.status != "PASS",
        "crash_free": not internal_errors,
        "detected": detected,
        "finding_codes": finding_codes,
        "rejection_reason": "; ".join(finding.message for finding in mutated_eval.findings),
    }


def run_invariant_case(spec: dict[str, Any]) -> dict[str, Any]:
    crash_free = True
    positive_error = mutated_error = None
    try:
        positive_ok, positive_message = spec["positive"]()
    except Exception as exc:
        positive_ok, positive_message, positive_error = False, str(exc), repr(exc)
    try:
        mutated_ok, mutated_message = spec["mutated"]()
    except Exception as exc:
        mutated_ok, mutated_message, mutated_error = False, str(exc), repr(exc)
        crash_free = False
    detected = bool(positive_ok and not mutated_ok and crash_free)
    return {
        "case_id": spec["case_id"],
        "category": spec["category"],
        "kind": spec["kind"],
        "description": spec["description"],
        "positive_control_passes": bool(positive_ok),
        "positive_message": positive_message,
        "mutated_accepted": bool(mutated_ok),
        "semantic_rejection": not mutated_ok,
        "crash_free": crash_free,
        "detected": detected,
        "rejection_reason": mutated_message,
        "positive_exception": positive_error,
        "mutated_exception": mutated_error,
    }


def run_cross_field_mutations() -> dict[str, Any]:
    started = utc_now()
    cases = build_cases()
    rows: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="track8c3-cross-field-") as tmp:
        base_dir = Path(tmp)
        for spec in cases:
            if spec["kind"] == "production_contract":
                rows.append(run_contract_case(spec, base_dir))
            else:
                rows.append(run_invariant_case(spec))

    categories = {category: {"total": 0, "detected": 0} for category in INVARIANT_CATEGORIES}
    for row in rows:
        categories[row["category"]]["total"] += 1
        categories[row["category"]]["detected"] += int(row["detected"])
    detected_count = sum(1 for row in rows if row["detected"])
    result = {
        "schema": "ai3d.track8c3.cross_field_mutations.v1",
        "generated_at_utc": started,
        "campaign_id": "track8c3",
        "case_count": len(rows),
        "detected_count": detected_count,
        "detection_rate": detected_count / len(rows) if rows else 0.0,
        "all_detected": detected_count == len(rows),
        "crash_free_count": sum(1 for row in rows if row["crash_free"]),
        "positive_control_pass_count": sum(1 for row in rows if row["positive_control_passes"]),
        "invariant_categories": {
            category: {
                **counts,
                "detection_rate": counts["detected"] / counts["total"] if counts["total"] else 0.0,
            }
            for category, counts in categories.items()
        },
        "missing_categories": [category for category, counts in categories.items() if counts["total"] == 0],
        "cases": rows,
        "verifier_source_fingerprint": tree_fingerprint("studio/evidence")["sha256"],
    }
    write_json("track8c3_cross_field_mutations.json", result)
    return result


def main() -> int:
    result = run_cross_field_mutations()
    print(json.dumps({
        "case_count": result["case_count"],
        "detected_count": result["detected_count"],
        "detection_rate": result["detection_rate"],
        "all_detected": result["all_detected"],
        "crash_free_count": result["crash_free_count"],
        "positive_control_pass_count": result["positive_control_pass_count"],
        "invariant_categories": result["invariant_categories"],
        "failed_cases": [row["case_id"] for row in result["cases"] if not row["detected"]],
    }, indent=2, sort_keys=True))
    return 0 if result["all_detected"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
