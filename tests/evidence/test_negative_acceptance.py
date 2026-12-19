"""Permanent negative-acceptance regression suite for Track 8C.2."""

from benchmarks.track8c2.deterministic_mutations import run_mutations
from benchmarks.track8c2.positive_controls import run_positive_controls


def test_positive_controls_all_pass(tmp_path):
    result = run_positive_controls(tmp_path / "positive_controls.json")
    assert result["control_count"] >= 44
    assert result["passed_count"] == result["control_count"]
    assert result["all_passed"] is True


def test_deterministic_mutations_all_detected_without_crashes(tmp_path):
    result = run_mutations(tmp_path / "mutations.json", tmp_path / "mutations.jsonl")
    assert result["total_cases"] >= 150
    assert result["detected_cases"] == result["total_cases"]
    assert result["detection_rate"] == 1.0
    assert result["all_detected"] is True
    assert result["unexpected_exceptions"] == 0
    assert result["controls_passed"] == result["total_cases"]
    assert result["semantic_changes_verified"] == result["total_cases"]
    assert result["reviewer_baseline_total"] == 6
    assert result["reviewer_baseline_detected"] == 6
    minimums = {
        "type_range_semantic": 20,
        "contradictory_observations": 15,
        "missing_or_incompatible_evidence": 15,
        "provenance_and_campaign": 15,
        "duplicate_and_population": 15,
        "observer_and_queue": 15,
        "vision_and_physical": 10,
        "optimizer_execution": 15,
        "manufacturing_and_slicing": 15,
        "safety_and_routing": 10,
        "reporting_and_aggregation": 5,
    }
    for category, minimum in minimums.items():
        assert result["categories"][category]["total"] >= minimum
        assert result["categories"][category]["detected"] == result["categories"][category]["total"]
