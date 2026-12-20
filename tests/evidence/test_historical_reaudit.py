"""Permanent regression tests for the immutable Track 8C.1 historical reaudit."""

import hashlib
import json
from pathlib import Path

from benchmarks.track8c2.reaudit_track8c1 import REPO_ROOT, run_track8c1_reaudit


def test_track8c1_registry_is_immutable():
    from studio.evidence.registry_digest import HISTORICAL_CRLF_SHA256, inspect_registry_file

    baseline = json.loads((REPO_ROOT / "reports" / "track8c2_baseline_reproduction.json").read_text(encoding="utf-8"))
    report = inspect_registry_file(REPO_ROOT / "reports" / "track8c1_evidence_registry.jsonl")
    assert baseline["registry_sha256"] == HISTORICAL_CRLF_SHA256
    assert report["matches_declared_convention"], report
    assert report["canonical_crlf_sha256"] == HISTORICAL_CRLF_SHA256
    assert report["raw_sha256"] in {report["historical_crlf_sha256"], report["lf_checkout_sha256"]}


def test_historical_reaudit_is_deterministic_and_matches_committed_comparison():
    first = run_track8c1_reaudit(write=False)
    second = run_track8c1_reaudit(write=False)
    assert first["comparison"] == second["comparison"]
    persisted = json.loads((REPO_ROOT / "reports" / "track8c2_track8c1_gate_comparison.json").read_text(encoding="utf-8"))
    assert first["comparison"] == persisted
    assert len(first["comparison"]) == 26
    assert first["reaudit"]["corrected_status_counts"] == persisted_counts(persisted)


def persisted_counts(rows):
    counts = {}
    for row in rows:
        counts[row["corrected_verdict"]] = counts.get(row["corrected_verdict"], 0) + 1
    return dict(sorted(counts.items()))


def test_overstated_historical_gates_are_not_promoted_and_physical_print_stays_pending():
    result = run_track8c1_reaudit(write=False)
    rows = {row["gate_id"]: row for row in result["comparison"]}
    overstated = set("ACDIJKLMNOPQRSTUVWY")
    for gate_id in overstated:
        assert rows[gate_id]["corrected_verdict"] not in {"PASS", "PASS_WITH_LIMITATIONS"}
    assert rows["Z"]["corrected_verdict"] == "PENDING_REAL_PHYSICAL_PRINT"


def test_legitimate_historical_facts_are_preserved_honestly():
    result = run_track8c1_reaudit(write=False)
    rows = {row["gate_id"]: row for row in result["comparison"]}
    vision_evidence = "\n".join(rows["H"]["evidence_found"])
    assert "cold_inference_s=25.859" in vision_evidence
    assert "inference_s=8.154" in vision_evidence
    assert "cold_inference_s=18.448" in vision_evidence
    assert "inference_s=15.164" in vision_evidence
    assert "cold_inference_s=15.847" in vision_evidence
    assert "inference_s=4.077" in vision_evidence

    slicing_evidence = "\n".join(rows["R"]["evidence_found"])
    assert "cases_total=5" in slicing_evidence
    assert "cases_verified=5" in slicing_evidence

    metrics = result["metrics"]
    assert metrics["slicing"]["smoke_cases"] == 5
    assert metrics["slicing"]["unique_stl_count"] == 2
    assert metrics["slicing"]["verified_output_count"] == 5
    assert metrics["slicing"]["missing_duration_count"] == 5
    assert metrics["slicing"]["missing_material_count"] == 5
    assert metrics["slicing"]["expected_case_gap"] == 41
    assert metrics["handle_regression"]["alternatives_verified"] == 0
    assert metrics["handle_regression"]["population_reconstruction"]["reconciliation_clean"] is True
    assert metrics["optimizer"]["reported_instances"] == 6000
    assert metrics["optimizer"]["reported_families"] == 30
    assert metrics["optimizer"]["hybrid_prefix_shortcut_source_present"] is True
    assert metrics["optimizer"]["future_cost_leakage_source_detected"] is True
    assert metrics["optimizer"]["posthoc_protocol_write_detected"] is True
    assert metrics["historical_qualification"]["outstanding_historical_jobs_unexecuted"] == 43
    assert metrics["vision"]["single_frame_inference_only"] is True
    assert metrics["vision"]["calibrated_defect_detection_established"] is False


def test_generated_corrected_acceptance_document_covers_all_section_13_items():
    document = (REPO_ROOT / "docs" / "TRACK8C2_CORRECTED_ACCEPTANCE.md").read_text(encoding="utf-8")
    for index in range(1, 10):
        assert f"## 13.{index} " in document
    assert "| Z |" in document
    assert "PENDING_REAL_PHYSICAL_PRINT" in document
