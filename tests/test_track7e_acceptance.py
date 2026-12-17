"""Track 7E acceptance tests. Cloud evidence is not a production promotion."""

from __future__ import annotations

import json
from pathlib import Path

from benchmarks.track7e.harness import run_harness
from benchmarks.track7e.independent_audit import audit_track7d3, detect_corruption, handle_forensics
from benchmarks.track7e.synthetic import exact_optimum, run_synthetic_suite
from studio.optimizer.evidence_collector import classify_calibration_parameter, select_sliced_artifact
from studio.optimizer.flags import PRODUCTION_ENGINE, PROMOTION_STATUS, resolve_engine
from studio.optimizer.metrics import classify_retrospective_value, classify_unnecessary_search
from studio.optimizer.qualification import evaluate_qualification, promotion_decision


def _passing_qualification() -> dict:
    evidence = {
        "selected_configurations": [{"constraint_passed": True, "published": True, "verification_complete": True, "requirements_preserved": True}],
        "support_policy_checks": [{"policy": "automatic", "accepted": True, "geometry_requires_support": False, "geometry_rejected": False, "enable_support": "0", "support_extrusion_segments": 0}],
        "calibration_comparisons": [{"changed": False, "user_authorized": False}],
        "artifact_checks": [{"artifact_present": True, "checksum_matches": True, "settings_match": True}],
        "execution_provenance": [{"labeled_real": True, "execution_kind": "real_bambu_studio", "live_slicer": True}],
        "cache_reuse_checks": [{"compatible": True, "reused": True}],
        "slicer_launch_reconciliation": [{"process_launches": 1, "recorded_launches": 1}],
        "historical_influences": [],
        "quality_contract_checks": [{"compliant": True}],
        "print_dispatch_probe": {"blocked": True, "printer_contact": False},
        "replay_checks": [{"consistent": True}],
        "publication_transactions": [{"atomic": True, "rolled_back_on_failure": True}],
        "independent_audit_checks": [{"comparison_status": "AGREE"}],
        "population_membership": [{"class": "FRESH_RELEASE", "contaminated": False, "complete": True}],
    }
    return evaluate_qualification(evidence)


def _fresh_performance() -> dict:
    return {
        "population_class": "FRESH_RELEASE",
        "derived_from_records": True,
        "independent_audit_status": "AGREE",
        "hardcoded_fields": [],
        "median_prep_reduction_vs_automatic": 0.40,
        "aggregate_prep_reduction_vs_standard": 0.55,
        "retention_by_magnitude": 0.96,
        "retention_by_count": 0.90,
        "unnecessary_search_reduction_vs_automatic": 0.60,
        "heavy_overhead_vs_track6c": 0.10,
        "simple_baseline_overhead_s": 0.1,
        "simple_baseline_overhead_limit_s": 0.5,
        "net_benefit_vs_track6c_s": 10.0,
        "net_benefit_vs_automatic_s": 5.0,
        "history_influence_qualified": False,
    }


def test_independent_audit_reproduces_the_fresh_population_and_rejects_the_old_promotion():
    audit = audit_track7d3()
    totals = audit["reconstruction"]["engine_totals"]
    assert totals["track6c"]["preparation_s"] == 41.2102
    assert totals["hybrid_no_history"]["predicted_printing_s"] == 25113.0
    metrics = audit["reconstruction"]["independent_promotion_metrics"]
    assert metrics["retention_by_count"] == 0.5
    assert abs(metrics["retention_by_magnitude"] - 0.323467) < 1e-5
    assert abs(metrics["net_benefit_vs_track6c_s"] - 61.059) < 1e-3
    assert audit["disagreement_count"] == 6
    assert audit["hardcoded_heavy_overhead_detected"] is True
    assert audit["promotion_blocked"] is True


def test_corruption_cases_are_detected():
    payload = json.loads(Path("reports/track7d3_results.json").read_text(encoding="utf-8"))
    rows = [row for row in payload["fresh_runs"] if row.get("section") == "release"]
    for kind in ("duplicate_records", "wrong_engine", "missing_pair", "changed_print_time", "inconsistent_manifest"):
        found = detect_corruption(kind, rows)
        assert found["detected"] is True, kind


def test_held_out_numbers_cannot_promote_hybrid():
    qualification = _passing_qualification()
    assert qualification["mandatory_pass"] is True
    historical = dict(_fresh_performance())
    historical["population_class"] = "PREVIOUSLY_HELD_OUT"
    decision = promotion_decision(
        qualification=qualification,
        performance=historical,
        held_out={"constraint_violations": 0},
    )
    assert decision["production_decision"] == "track6c"
    hardcoded = dict(_fresh_performance())
    hardcoded["heavy_overhead_vs_track6c"] = -0.2255
    decision = promotion_decision(qualification=qualification, performance=hardcoded, held_out={"constraint_violations": 0})
    assert decision["production_decision"] == "track6c"


def test_each_new_gate_blocks_promotion_on_its_own():
    base = {
        "selected_configurations": [{"constraint_passed": True, "published": True, "verification_complete": True, "requirements_preserved": True}],
        "support_policy_checks": [{"policy": "automatic", "accepted": True, "geometry_requires_support": False, "geometry_rejected": False, "enable_support": "0", "support_extrusion_segments": 0}],
        "calibration_comparisons": [{"changed": False, "user_authorized": False}],
        "artifact_checks": [{"artifact_present": True, "checksum_matches": True, "settings_match": True}],
        "execution_provenance": [{"labeled_real": True, "execution_kind": "real_bambu_studio", "live_slicer": True}],
        "cache_reuse_checks": [{"compatible": True, "reused": True}],
        "slicer_launch_reconciliation": [{"process_launches": 1, "recorded_launches": 1}],
        "historical_influences": [],
        "quality_contract_checks": [{"compliant": True}],
        "print_dispatch_probe": {"blocked": True, "printer_contact": False},
        "replay_checks": [{"consistent": True}],
        "publication_transactions": [{"atomic": True, "rolled_back_on_failure": True}],
        "independent_audit_checks": [{"comparison_status": "AGREE"}],
        "population_membership": [{"class": "FRESH_RELEASE", "contaminated": False, "complete": True}],
    }
    for key, bad in (
        ("independent_audit_checks", [{"comparison_status": "DISAGREE"}]),
        ("population_membership", [{"class": "FRESH_RELEASE", "contaminated": True, "complete": True}]),
    ):
        evidence = json.loads(json.dumps(base))
        evidence[key] = bad
        result = evaluate_qualification(evidence)
        assert result["mandatory_pass"] is False


def test_missing_routing_is_not_automatically_waste_and_outcomes_ignore_metadata():
    plain = {"verified": True, "actual_slicer_launches": 4, "cold_wall_clock_s": 9.0, "prediction_seconds": 100.0, "routing": {}}
    labeled = dict(plain)
    labeled["routing"] = {"selected_strategy": "TARGETED_SEARCH", "expected_net_benefit_s": 20.0}
    assert classify_unnecessary_search(plain)["decision_justification"] == "UNKNOWN"
    baseline = {"prediction_seconds": 140.0}
    assert classify_retrospective_value(plain, baseline) == classify_retrospective_value(labeled, baseline)
    assert classify_retrospective_value(plain, baseline) == "MEANINGFUL_ELIGIBLE_IMPROVEMENT"


def test_missing_calibration_value_is_unknown_and_multiple_artifacts_need_identity(tmp_path: Path):
    assert classify_calibration_parameter("0.95", None) == "UNKNOWN"
    assert classify_calibration_parameter("0.95", "0.95") == "VERIFIED_MATCH"
    (tmp_path / "a_sliced.3mf").write_bytes(b"a")
    (tmp_path / "b_sliced.3mf").write_bytes(b"b")
    assert select_sliced_artifact(tmp_path)["status"] == "UNKNOWN"


def test_contoured_handle_miss_is_attributed_from_committed_rows():
    findings = {row["material"]: row for row in handle_forensics()["findings"]}
    assert findings["pla"]["attribution"] == "MISSED_PARAMETER_INTERACTION"
    assert findings["pla"]["apms_standard_s"] == 1662
    assert findings["pla"]["hybrid_s"] == 1858
    assert findings["petg"]["apms_standard_s"] == 1803
    assert findings["petg"]["hybrid_s"] == 1927


def test_synthetic_regret_cannot_be_negative():
    suite = run_synthetic_suite()
    assert suite["negative_regret_violations"] == []
    optimum = exact_optimum("dominated_pair", 0)
    assert optimum is not None
    assert optimum > 0


def test_production_default_is_track6c_and_mock_harness_does_not_qualify(tmp_path: Path):
    assert PRODUCTION_ENGINE == "track6c"
    assert PROMOTION_STATUS == "PENDING_TRACK7E1_WORKSTATION_REQUALIFICATION"
    assert resolve_engine("hybrid") == "hybrid"
    report = run_harness(tmp_path / "mock.json", "smoke", slicer=lambda name: {"verified": name != "unsupported_island"})
    assert report["status"] == "MOCK_VERIFIED"
    assert report["production_qualified"] is False
    assert report["mock_executor_used"] is True
    blocked = run_harness(tmp_path / "blocked.json", "full")
    assert blocked["status"] == "BLOCKED_DEPENDENCY"
    assert blocked["exit_code"] == 2
